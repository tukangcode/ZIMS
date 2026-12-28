"""
hub/server.py — ZIM Maker Kit v2.0 Unified Control Hub (default http://127.0.0.1:8780).
Manages Lilith, Luna, and Terra from one sleek bilingual desktop/VPS hub, plus:
  - 1-Click Sneakernet USB / SD Card Builder & Smart Sync (FAT32 auto-split + Portable Read-Only Reader)
  - Native libzim + SHA-256 Archive Integrity Verifier
  - Offline LAN QR Code & Classroom Guest HTTP Mode Launcher
"""
import argparse
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from zims_ui import render_ui


try:
    from . import sneakernet as SN
except ImportError:
    import sneakernet as SN

APP_NAME = 'ZIM Maker Kit Hub'
APP_VERSION = '2.5.0'
DEFAULT_HOST = os.environ.get('ZMK_HUB_HOST', '127.0.0.1')
DEFAULT_PORT = int(os.environ.get('ZMK_HUB_PORT', '8780'))

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    BUNDLE_DIR = getattr(sys, '_MEIPASS', BASE_DIR)
    DATA_ROOT = os.path.join(BASE_DIR, 'data')
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    BUNDLE_DIR = BASE_DIR
    DATA_ROOT = os.environ.get("ZIMS_DATA_DIR") or BASE_DIR


def _resolve_ui():
    for cand in (
        os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ui.html'),
        os.path.join(BUNDLE_DIR, 'hub', 'ui.html'),
        os.path.join(BASE_DIR, 'hub', 'ui.html'),
    ):
        if os.path.isfile(cand):
            return cand
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ui.html')


UI_PATH = _resolve_ui()

SERVICES = {
    'lilith': {'name': 'Lilith Studio',            'port': int(os.environ.get('ZMK_LILITH_PORT', '8788')), 'proto': 'http', 'proc': None},
    'luna':   {'name': 'Luna Studio',              'port': int(os.environ.get('ZMK_LUNA_PORT', '8789')),   'proto': 'http', 'proc': None},
    'terra':  {'name': 'Kiwix Server (Official)',  'port': int(os.environ.get('ZMK_TERRA_PORT', '8443')),  'proto': os.environ.get('ZMK_TERRA_PROTO', 'http'), 'proc': None, 'guest_port': 0, 'lite_port': int(os.environ.get('ZMK_TERRA_LITE_PORT', '8444')), 'lite': False},
}
SVC_LOCK = threading.RLock()
SERVER_REF = {'httpd': None}

SN_JOB = {'state': 'idle', 'phase': '', 'pct': 0.0, 'detail': '', 'log': [], 'result': None, 'error': None}
SN_LOCK = threading.RLock()
SN_STOP = threading.Event()


def _zim_roots():
    if getattr(sys, 'frozen', False):
        top_lib = os.path.join(os.path.dirname(BASE_DIR), 'ZIM_Library')
        return [
            ('ZIM_Library', top_lib),
            ('Lilith', os.path.join(DATA_ROOT, 'lilith', 'out')),
            ('Luna',   os.path.join(DATA_ROOT, 'luna', 'out')),
            ('Terra',  os.path.join(DATA_ROOT, 'terra', 'library')),
        ]
    return [
        ('ZIM_Library', os.path.join(DATA_ROOT, 'ZIM_Library')),
        ('Lilith', os.path.join(DATA_ROOT, 'lilith', 'out')),
        ('Luna',   os.path.join(DATA_ROOT, 'luna', 'out')),
        ('Terra',  os.path.join(DATA_ROOT, 'terra', 'library')),
    ]


def _port_open(port, host='127.0.0.1'):
    addrs = [host]
    if host != '0.0.0.0':
        addrs.append('0.0.0.0')
    for bind_h in addrs:
        with socket.socket() as probe:
            try:
                # Match POSIX HTTPServer so TIME_WAIT does not look like a live listener.
                if os.name == 'posix':
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                elif hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind((bind_h, int(port)))
            except OSError:
                return True
    return False


def _listening(svc):
    """Only advertise a listener belonging to the service or its children."""
    import psutil
    if not _alive(svc):
        return False
    try:
        parent = psutil.Process(svc['proc'].pid)
        for process in [parent, *parent.children(recursive=True)]:
            for c in process.net_connections(kind='tcp'):
                if c.status == psutil.CONN_LISTEN and c.laddr.port == svc['port']:
                    return True
    except psutil.AccessDenied:
        return _port_open(svc['port'])
    except psutil.NoSuchProcess:
        pass
    return False


def _service_cmd(svc_id, extra_args=None):
    extra = list(extra_args or [])
    if getattr(sys, 'frozen', False):
        return [sys.executable, svc_id, '--no-browser', *extra]
    entry = os.path.join(BASE_DIR, 'zmk_main.py')
    return [sys.executable, entry, svc_id, '--no-browser', *extra]


def _alive(svc):
    return svc['proc'] is not None and svc['proc'].poll() is None


def start_service(svc_id, guest_http_port=0, share=False, lite=False, low_memory=None):
    if not isinstance(svc_id, str) or svc_id not in SERVICES:
        return {'ok': False, 'error': 'Unknown service'}
    with SVC_LOCK:
        svc = SERVICES[svc_id]
        port = svc['port']
        url = f"{svc['proto']}://127.0.0.1:{port}/"
        if _alive(svc):
            if _listening(svc):
                return {'ok': True, 'already_running': True, 'url': url}
            return {'ok': False, 'error': 'Service still starting. Check the log before restarting.'}
        if _port_open(port):
            return {'ok': False, 'error': f'Port {port} is in use by another process.'}
        if guest_http_port:
            return {'ok': False, 'error': 'Use the Kiwix LAN checkbox for a single shared reader port.'}
        svc['lan'] = svc_id == 'terra' and share is True
        svc['lite'] = svc_id == 'terra' and lite is True
        if svc['lite']:
            lp = int(svc.get('lite_port') or 8444)
            if _port_open(lp):
                svc['lite'] = False
                return {'ok': False, 'error': f'Terra Lite port {lp} is in use by another process.'}
        host = '0.0.0.0' if svc['lan'] else '127.0.0.1'
        extra = ['--host', host, '--port', str(port)]
        if svc_id == 'terra':
            extra.append('--https' if svc['proto'] == 'https' else '--http')
            if svc['lite']:
                extra.extend(['--lite-port', str(int(svc.get('lite_port') or 8444))])
        log_path = os.path.join(DATA_ROOT, 'logs', svc_id + '.log')
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            env = dict(os.environ, ZMK_MANAGED='1', PYTHONIOENCODING='utf-8')
            if isinstance(low_memory, bool):
                env['ZIMS_LOW_MEMORY'] = '1' if low_memory else '0'
            svc['low_memory'] = env.get('ZIMS_LOW_MEMORY') == '1'
            with open(log_path, 'wb') as log:
                proc = subprocess.Popen(_service_cmd(svc_id, extra), cwd=BASE_DIR,
                    stdout=log, stderr=subprocess.STDOUT, env=env,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            svc['proc'] = proc
        except OSError as exc:
            return {'ok': False, 'error': str(exc)}
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        if _listening(svc) and svc["proc"] is proc:
            return {'ok': True, 'url': url}
        time.sleep(.15)
    with SVC_LOCK:
        if svc.get('proc') is proc:
            stop_service(svc_id)
    return {'ok': False, 'error': f'{svc_id} failed to start. See {log_path}'}


def stop_service(svc_id):
    if not isinstance(svc_id, str) or svc_id not in SERVICES:
        return {'ok': False, 'error': 'Unknown service'}
    with SVC_LOCK:
        svc = SERVICES[svc_id]
        proc = svc.get('proc')
        if not _alive(svc):
            return {'ok': True, 'released': 0, 'message': 'No managed service running.'}
        # Windows does not deliver SIGTERM. Only stop the tracked process tree.
        import psutil
        try:
            children = psutil.Process(proc.pid).children(recursive=True)
        except psutil.Error:
            children = []
        if svc_id != 'terra' and _listening(svc):
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{svc['port']}/api/shutdown",
                    data=b'{}', headers={'Content-Type': 'application/json','X-ZMK-Requested-With':'1'})
                with urllib.request.urlopen(req, timeout=1):
                    pass
                proc.wait(timeout=1.5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        for child in children:
            try:
                if child.is_running():
                    child.terminate()
            except psutil.Error:
                pass
        psutil.wait_procs(children, timeout=1)
        svc['proc'] = None
        if svc_id == 'terra':
            svc['lite'] = False
        return {'ok': True, 'released': 1, 'message': f'Stopped {svc_id}.'}


def stop_all_services():
    for sid in SERVICES:
        stop_service(sid)


def _graceful_terra_unlock():
    return stop_service('terra')


def _get_lan_ip():
    try:
        from terra import config as tc
        return tc.get_lan_ip()
    except Exception:
        return '127.0.0.1'


def _make_qr_svg(text):
    try:
        from terra import qr_svg as QR
        return QR.make_qr_svg(text)
    except Exception:
        return b'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="120"></svg>'


def _hub_status():
    lan_ip = _get_lan_ip()
    svcs = {}
    with SVC_LOCK:
        for sid, s in SERVICES.items():
            running = _listening(s)
            svcs[sid] = {
                'id': sid,
                'name': s['name'],
                'port': s['port'],
                'proto': s['proto'],
                'running': running,
                'low_memory': running and bool(s.get('low_memory')),
                'url': f'{s["proto"]}://127.0.0.1:{s["port"]}/',
                'lan_url': f'{s["proto"]}://{lan_ip}:{s["port"]}/' if sid == 'terra' and running and s.get('lan') else '',
                'guest_port': s.get('guest_port', 0) if running else 0,
                'guest_url': (f'http://{lan_ip}:{s["guest_port"]}/' if (running and s.get('guest_port')) else ''),
                'lite': bool(sid == 'terra' and running and s.get('lite')),
                'lite_port': s.get('lite_port', 8444) if sid == 'terra' else 0,
                'lite_url': (f'http://127.0.0.1:{s["lite_port"]}/' if (sid == 'terra' and running and s.get('lite')) else ''),
                'lite_lan_url': (f'http://{lan_ip}:{s["lite_port"]}/' if (sid == 'terra' and running and s.get('lite') and s.get('lan')) else ''),
            }
    try:
        disk_free = shutil.disk_usage(DATA_ROOT if not getattr(sys, "frozen", False) else BASE_DIR).free
    except Exception:
        disk_free = 0
    zims = SN.discover_all_zims(_zim_roots())
    primary_zim_dir = _zim_roots()[0][1]
    os.makedirs(primary_zim_dir, exist_ok=True)
    return {
        'app': APP_NAME,
        'version': APP_VERSION,
        'lan_ip': lan_ip,
        'disk_free': disk_free,
        'default_low_memory': os.environ.get('ZIMS_LOW_MEMORY') == '1',
        'frozen': bool(getattr(sys, 'frozen', False)),
        'primary_zim_dir': os.path.abspath(primary_zim_dir),
        'zim_count': len(zims),
        'total_zim_bytes': sum(z['size'] for z in zims),
        'services': svcs,
    }


def _check_csrf(handler):
    sfs = (handler.headers.get('Sec-Fetch-Site') or '').strip().lower()
    if sfs == 'cross-site':
        return False
    origin = (handler.headers.get('Origin') or '').strip()
    host = (handler.headers.get('Host') or '').strip().lower()
    if origin == 'null':
        return False
    if origin:
        if urllib.parse.urlparse(origin).netloc.lower() != host:
            return False
    ct = (handler.headers.get('Content-Type') or '').lower()
    xreq = (handler.headers.get('X-ZMK-Requested-With') or '').strip()
    return bool(xreq == '1' or ct.startswith('application/json'))


def _sn_log(msg):
    ts = time.strftime('%H:%M:%S')
    with SN_LOCK:
        SN_JOB['log'].append(f'[{ts}] {msg}')
        if len(SN_JOB['log']) > 300:
            SN_JOB['log'] = SN_JOB['log'][-300:]


def _sn_prog(phase, pct, detail=''):
    with SN_LOCK:
        SN_JOB['phase'] = phase
        SN_JOB['pct'] = float(pct)
        SN_JOB['detail'] = str(detail)


def _run_sneakernet_job(payload):
    try:
        res = SN.build_sneakernet_bundle(
            target_dir=payload.get('target_dir', ''),
            zim_paths=payload.get('zim_paths') or [],
            bundle_title=(payload.get('bundle_title') or 'Offline Sneakernet Library').strip(),
            include_portable_reader=bool(payload.get('include_portable_reader', True)),
            auto_split_fat32=bool(payload.get('auto_split_fat32', True)),
            sync_skip_existing=bool(payload.get('sync_skip_existing', True)),
            log=_sn_log, progress_cb=_sn_prog, stop_event=SN_STOP,
        )
        with SN_LOCK:
            SN_JOB.update(state='done', phase='done', pct=100.0, detail='Complete', result=res)
    except Exception as e:
        _sn_log(f'[ERR] {e}')
        with SN_LOCK:
            SN_JOB.update(state='error', error=str(e))


class HubHandler(BaseHTTPRequestHandler):
    def parse_request(self):
        if not super().parse_request():
            return False
        host = self.headers.get('Host','').lower()
        port = self.server.server_port
        if host not in (f'127.0.0.1:{port}',f'localhost:{port}'):
            self.send_error(403)
            return False
        return True

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(b)
        except OSError:
            pass

    def _body(self):
        n = int(self.headers.get('Content-Length', 0))
        if not 0 <= n <= 1048576:
            raise ValueError('Invalid request size')
        return json.loads(self.rfile.read(n).decode('utf-8', errors='replace')) if n > 0 else {}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        if path in ('/', '/family.png'):
            asset, mime = {
                '/': (UI_PATH, 'text/html; charset=utf-8'),
                '/family.png': (os.path.join(BASE_DIR,'hub','family.png'), 'image/png'),
            }[path]
            with open(asset,'rb') as f:
                b = f.read()
            if path == '/':
                b = render_ui(b)
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(b)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b)
        elif path == '/api/hub/health' and os.name == 'nt':
            # A short sample works across ThreadingHTTPServer request threads.
            import psutil
            with SVC_LOCK:
                running = {key: _listening(svc) for key, svc in SERVICES.items()}
            self._json(dict(pid=os.getpid(), services=running,
                            cpu=psutil.cpu_percent(interval=0.15),
                            memory=psutil.virtual_memory().percent,
                            free=round(shutil.disk_usage(DATA_ROOT if not getattr(sys, "frozen", False) else BASE_DIR).free / (1024 ** 3), 1)))
        elif path == '/api/hub/status':
            self._json(_hub_status())
        elif path == '/api/hub/zims':
            self._json({'zims': SN.discover_all_zims(_zim_roots())})
        elif path == '/api/hub/drives':
            self._json({'drives': SN.list_target_drives(), 'reader_available': os.path.isfile(os.path.join(BASE_DIR,'bin','kiwix-serve.exe'))})
        elif path == '/api/hub/sneakernet/job':
            with SN_LOCK:
                self._json(dict(SN_JOB))
        elif path == '/api/hub/qr.svg':
            qs = urllib.parse.parse_qs(u.query)
            txt = (qs.get('text') or [''])[0].strip() or f'https://{_get_lan_ip()}:8443/'
            svg = _make_qr_svg(txt[:106])
            self.send_response(200)
            self.send_header('Content-Type', 'image/svg+xml; charset=utf-8')
            self.send_header('Content-Length', str(len(svg)))
            self.end_headers()
            self.wfile.write(svg)
        else:
            self.send_error(404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if not _check_csrf(self):
            self._json({'ok': False, 'error': 'Forbidden (CSRF policy)'}, 403)
            return
        try:
            body = self._body()
            if not isinstance(body,dict):
                raise ValueError('Expected JSON object')
        except Exception as e:
            self._json({'ok': False, 'error': str(e)}, 400)
            return

        if path == '/api/hub/service/start':
            self._json(start_service(
                body.get('id', ''), guest_http_port=body.get('guest_http_port', 0),
                share=body.get('share'), lite=bool(body.get('lite')), low_memory=body.get('low_memory'),
            ))
        elif path == '/api/hub/service/stop':
            self._json(stop_service(body.get('id', '')))
        elif path == '/api/hub/terra/unlock':
            self._json(_graceful_terra_unlock())
        elif path == '/api/hub/open-zim-folder':
            target = os.path.abspath(_zim_roots()[0][1])
            os.makedirs(target, exist_ok=True)
            opened = False
            try:
                if os.name == 'nt':
                    os.startfile(target)
                    opened = True
                elif sys.platform == 'darwin':
                    subprocess.Popen(['open', target])
                    opened = True
                elif shutil.which('xdg-open') and (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
                    subprocess.Popen(['xdg-open', target])
                    opened = True
            except Exception:
                opened = False
            self._json({'ok': True, 'opened_native': opened, 'path': target})
        elif path == '/api/hub/verify':
            paths = body.get('paths') or []
            if not paths:
                paths = [z['path'] for z in SN.discover_all_zims(_zim_roots())]
            results = [SN.verify_zim(p, compute_sha256=bool(body.get('sha256', True))) for p in paths]
            self._json({'ok': True, 'results': results})
        elif path == '/api/hub/sneakernet/build':
            with SN_LOCK:
                if SN_JOB['state'] == 'running':
                    self._json({'ok': False, 'error': 'Sneakernet build already running'}, 409)
                    return
                SN_STOP.clear()
                SN_JOB.update(state='running', phase='starting', pct=0.0, detail='Preparing…', log=[], result=None, error=None)
            threading.Thread(target=_run_sneakernet_job, args=(body,), daemon=True).start()
            self._json({'ok': True, 'started': True})
        elif path == '/api/hub/sneakernet/cancel':
            SN_STOP.set()
            self._json({'ok': True})
        elif path == '/api/hub/shutdown':
            SN_STOP.set()
            if body.get('stop_services', True):
                stop_all_services()
            self._json({'ok': True})
            threading.Timer(0.25, lambda: SERVER_REF['httpd'].shutdown() if SERVER_REF['httpd'] else None).start()
        else:
            self.send_error(404)


def _find_free_port(host, preferred):
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    return preferred


def _launch_ui(url):
    try:
        if webbrowser.open(url):
            return
        if os.environ.get('WSL_DISTRO_NAME') and shutil.which('explorer.exe'):
            subprocess.Popen(['explorer.exe', url])
            return
    except (OSError, webbrowser.Error):
        pass
    print('Open the Hub in a browser: ' + url, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description='ZIM Maker Kit v2.0 — Unified Control Hub & Sneakernet Studio')
    ap.add_argument('--host', default=DEFAULT_HOST)
    ap.add_argument('--port', type=int, default=DEFAULT_PORT)
    ap.add_argument('--no-browser', action='store_true')
    args = ap.parse_args(argv)

    if args.host not in ('localhost', '127.0.0.1'):
        ap.error('The control hub is local only. Use Terra to share books.')
    port = _find_free_port(args.host, args.port)
    httpd = ThreadingHTTPServer((args.host, port), HubHandler)
    SERVER_REF['httpd'] = httpd

    url = f'http://127.0.0.1:{port}/'
    if sys.stdout is not None:
        print(f'{APP_NAME} v{APP_VERSION} running on {url}', flush=True)

    has_gui = (os.name == 'nt' or sys.platform == 'darwin' or bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')))
    if not args.no_browser and has_gui:
        threading.Timer(0.5, _launch_ui, args=(url,)).start()

    if sys.platform.startswith('linux') and threading.current_thread() is threading.main_thread():
        import signal
        signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=httpd.shutdown, daemon=True).start())
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_all_services()
        httpd.server_close()


if __name__ == '__main__':
    main()

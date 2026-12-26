"""
terra/server.py — Official Kiwix Server Launcher & Auto-Library Watcher (Pure kiwix-serve).

No custom ZIM web viewer page!
Serves all offline ZIM archives (.zim and FAT32-split .zimaa) directly through the
official Kiwix `kiwix-serve` + `kiwix-manage` tools (GPLv3):
  - Automatically discovers ZIMs in ZIM_Library/, data/terra/library/, lilith/out/, luna/out/
    (and up to 2 subfolder levels + any custom --dir / terra_config.json folders).
  - 100% portable when the kit folder is moved or copied to any folder/drive:
    library.xml is freshly generated from the current folder on every startup.
  - Live folder watcher polls every 3 seconds and updates library.xml atomically;
    official `kiwix-serve --monitorLibrary` hot-reloads new/removed ZIMs automatically.
  - Default mode runs official `kiwix-serve` directly over HTTP (zero proxy overhead,
    zero self-signed TLS warnings on phones/LAN, and ready for Cloudflare Tunnel / Nginx).
  - Optional `--https` mode wraps official `kiwix-serve` behind a transparent TLS proxy
    (still serving 100% official `kiwix-serve` UI and routes).
"""
import argparse
import hashlib
import html as html_mod
import http.client
import os
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from . import config as C
    from .tls_cert import ensure_cert
except ImportError:
    import config as C
    from tls_cert import ensure_cert

APP_NAME = 'Terra (Official Kiwix-Serve)'
APP_VERSION = '2.4.0'
LIBRARY_XML_PATH = os.path.join(C.ROOT, 'library.xml')
_SCAN_SKIP_DIRS = {'workspace', '.venv', 'certs', '_internal', 'bin', '__pycache__', '.git'}
STREAM_CHUNK = 262144


def _popen_flags():
    return {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0)} if os.name == 'nt' else {}


def _iter_zim_files_in_dir(root_dir, max_depth=2):
    """Scan root_dir (up to max_depth subfolders) for .zim and FAT32 split .zimaa files."""
    if not root_dir or not os.path.isdir(root_dir):
        return
    stack = [(os.path.abspath(root_dir), 0)]
    while stack:
        cur, depth = stack.pop(0)
        try:
            entries = sorted(os.scandir(cur), key=lambda e: e.name.lower())
        except OSError:
            continue
        for ent in entries:
            try:
                if ent.is_file(follow_symlinks=True):
                    low = ent.name.lower()
                    if low.endswith('.zim') or low.endswith('.zimaa'):
                        yield os.path.abspath(ent.path)
                elif ent.is_dir(follow_symlinks=False) and depth < max_depth:
                    if ent.name.lower() not in _SCAN_SKIP_DIRS and not ent.name.startswith('.'):
                        stack.append((ent.path, depth + 1))
            except OSError:
                continue


def discover_zim_files(extra_dirs=None, *, only_dir=None):
    """Limit scoped sessions to one directory, otherwise use the Hub catalog."""
    if only_dir is not None:
        root = os.path.realpath(only_dir)
        found = []
        for path in _iter_zim_files_in_dir(root):
            try:
                if os.path.commonpath([root, os.path.realpath(path)]) == root:
                    found.append(path)
            except ValueError:
                continue  # A Windows link targets a different volume.
        return found
    cfg = C.load_config()
    folders = list(cfg.get('folders') or [])
    for d in (extra_dirs or []):
        ap = os.path.abspath(d)
        if ap not in folders:
            folders.append(ap)

    found = []
    seen = set()
    for folder in folders:
        for fp in _iter_zim_files_in_dir(folder, max_depth=2):
            nc = os.path.normcase(fp)
            if nc not in seen and os.path.isfile(fp):
                seen.add(nc)
                found.append(fp)

    for fp in (cfg.get('files') or []):
        ap = os.path.abspath(fp)
        low = ap.lower()
        nc = os.path.normcase(ap)
        if nc not in seen and (low.endswith('.zim') or low.endswith('.zimaa')) and os.path.isfile(ap):
            seen.add(nc)
            found.append(ap)

    found.sort(key=lambda p: (os.path.basename(p).lower(), p.lower()))
    return found


def compute_zim_fingerprint(zim_paths):
    items = []
    for fp in zim_paths:
        try:
            st = os.stat(fp)
            items.append((os.path.normcase(fp), st.st_size, int(st.st_mtime)))
        except OSError:
            continue
    return tuple(items)


def _write_fallback_library_xml(tmp_xml, zim_paths):
    """Pure-Python fallback XML writer if kiwix-manage binary is unavailable."""
    lines = ['<library version="20110515">']
    for fp in zim_paths:
        try:
            sz_kb = max(1, os.path.getsize(fp) // 1024)
        except OSError:
            continue
        bid = hashlib.sha256(fp.encode('utf-8', errors='replace')).hexdigest()[:32]
        title = os.path.splitext(os.path.basename(fp))[0]
        lines.append(
            f'  <book id="{bid}" path="{html_mod.escape(fp, quote=True)}" '
            f'title="{html_mod.escape(title, quote=True)}" size="{sz_kb}"></book>'
        )
    lines.append('</library>\n')
    with open(tmp_xml, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines))


def build_library_xml(library_xml_path, zim_paths):
    """
    Atomically build an official Kiwix library.xml using `kiwix-manage` (or clean XML fallback).
    Safe to call while `kiwix-serve --monitorLibrary` is running!
    """
    os.makedirs(os.path.dirname(os.path.abspath(library_xml_path)), exist_ok=True)
    tmp_xml = library_xml_path + '.tmp'
    try:
        if os.path.exists(tmp_xml):
            os.remove(tmp_xml)
    except OSError:
        pass

    if not zim_paths:
        with open(tmp_xml, 'w', encoding='utf-8') as fh:
            fh.write('<library version="20110515"></library>\n')
        os.replace(tmp_xml, library_xml_path)
        return 0

    km = C.find_kiwix_manage()
    built_ok = False
    if km:
        try:
            # Add in batches of 20 to avoid Windows command-line length limits
            for i in range(0, len(zim_paths), 20):
                batch = zim_paths[i:i + 20]
                res = subprocess.run(
                    [km, tmp_xml, 'add', *batch],
                    capture_output=True, text=True, timeout=120, **_popen_flags()
                )
                if res.returncode != 0:
                    # Try individual files so 1 broken/partial ZIM never blocks valid ZIMs
                    for zp in batch:
                        subprocess.run(
                            [km, tmp_xml, 'add', zp],
                            capture_output=True, text=True, timeout=30, **_popen_flags()
                        )
            built_ok = os.path.isfile(tmp_xml) and os.path.getsize(tmp_xml) > 10
        except Exception:
            built_ok = False

    if not built_ok:
        _write_fallback_library_xml(tmp_xml, zim_paths)

    os.replace(tmp_xml, library_xml_path)
    return len(zim_paths)


def _kiwix_address_arg(host):
    h = (host or '').strip()
    if h in ('', '0.0.0.0', '*'):
        return 'ipv4'
    if h == '::':
        return 'all'
    return h


def _find_free_port(host, preferred):
    bind_h = '0.0.0.0' if host in ('', '0.0.0.0', '*', 'ipv4', 'all') else host
    for port in range(preferred, preferred + 25):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((bind_h, port))
                return port
            except OSError:
                continue
    return preferred


def _free_local_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def _make_transparent_proxy_handler(upstream_port):
    """Pure 100% transparent HTTP reverse proxy to official kiwix-serve (used ONLY when --https is requested)."""
    class TransparentKiwixProxy(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a):
            pass

        def _forward(self, method):
            conn = None
            try:
                req_headers = {}
                for k, v in self.headers.items():
                    kl = k.lower()
                    if kl in ('host', 'connection', 'keep-alive', 'proxy-connection', 'transfer-encoding'):
                        continue
                    req_headers[k] = v
                req_headers['Host'] = f'127.0.0.1:{upstream_port}'
                req_headers['Connection'] = 'close'

                body = None
                cl = self.headers.get('Content-Length')
                if cl and int(cl) > 0:
                    body = self.rfile.read(int(cl))

                conn = http.client.HTTPConnection('127.0.0.1', upstream_port, timeout=30)
                conn.request(method, self.path, body=body, headers=req_headers)
                resp = conn.getresponse()

                self.send_response(resp.status, resp.reason)
                hop_by_hop = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
                              'te', 'trailers', 'transfer-encoding', 'upgrade'}
                has_cl = False
                for hk, hv in resp.getheaders():
                    hkl = hk.lower()
                    if hkl in hop_by_hop:
                        continue
                    if hkl == 'content-length':
                        has_cl = True
                    self.send_header(hk, hv)
                if not has_cl:
                    self.send_header('Connection', 'close')
                self.end_headers()

                if method != 'HEAD':
                    while True:
                        chunk = resp.read(STREAM_CHUNK)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, ssl.SSLError, OSError):
                pass
            except Exception as e:
                try:
                    self.send_error(502, f'kiwix-serve proxy error: {e}')
                except Exception:
                    pass
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass

        def do_GET(self):
            self._forward('GET')

        def do_HEAD(self):
            self._forward('HEAD')

        def do_POST(self):
            self._forward('POST')

    return TransparentKiwixProxy


class _TLSProxyServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler_cls, ssl_context):
        super().__init__(addr, handler_cls)
        self.ssl_context = ssl_context

    def get_request(self):
        sock, addr = super().get_request()
        return self.ssl_context.wrap_socket(sock, server_side=True), addr


def _wait_tcp(host, port, proc, timeout=8.0):
    check_h = '127.0.0.1' if host in ('', '0.0.0.0', '*', 'ipv4', 'all', '::') else host
    deadline = time.time() + timeout
    psutil_mod = None
    try:
        import psutil as psutil_mod
    except ImportError:
        psutil_mod = None
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        if psutil_mod is not None:
            try:
                conns = psutil_mod.Process(proc.pid).net_connections(kind='tcp')
                if any(c.laddr.port == int(port) and c.status == 'LISTEN' for c in conns):
                    return True
                time.sleep(0.15)
                continue
            except psutil_mod.AccessDenied:
                psutil_mod = None  # Fall back to TCP connect probe
            except psutil_mod.Error:
                return False
        try:
            with socket.create_connection((check_h, int(port)), timeout=0.3):
                return proc.poll() is None
        except OSError:
            time.sleep(0.15)
    return False


def main(argv=None, *, library_dir=None, termux_reader=None):
    cfg = C.load_config()
    ap = argparse.ArgumentParser(description='Official Kiwix-Serve Offline ZIM Server (Auto-Library Watcher)')
    ap.add_argument('--host', default=os.environ.get('TERRA_HOST', cfg['host']))
    ap.add_argument('--port', type=int, default=int(os.environ.get('TERRA_PORT', cfg['port'])))
    ap.add_argument('--http', action='store_true', help='Serve plain HTTP directly from official kiwix-serve (default)')
    ap.add_argument('--https', action='store_true', help='Optional transparent HTTPS TLS wrapper around official kiwix-serve')
    ap.add_argument('--lite', action='store_true', help='Run Terra Lite (Zero-JS / Low-RAM Web UI) standalone on --port')
    ap.add_argument('--lite-port', type=int, default=0, help='Also run Terra Lite (Zero-JS / Low-RAM Web UI) alongside official kiwix-serve on this port')
    ap.add_argument('--http-guest-port', type=int, default=0, help='Deprecated compatibility flag (ignored in direct HTTP mode)')
    ap.add_argument('--readonly', action='store_true', help='Compatibility flag (kiwix-serve is natively read-only)')
    ap.add_argument('--no-browser', action='store_true')
    ap.add_argument('--threads', type=int, default=4, help='kiwix-serve worker threads (default: 4)')
    ap.add_argument('--dir', action='append', default=[], help='Additional ZIM folder to watch & serve')
    ap.add_argument('--init-auth', nargs=2, metavar=('USER', 'PASSWORD'),
                    help='Store optional admin credentials in terra_config.json and exit')
    args = ap.parse_args(argv)

    if args.init_auth:
        ap.error('Direct kiwix-serve has no admin login. Do not expose it to the public internet.')

    extra_dirs = list(args.dir or [])

    if args.lite:
        try:
            from .lite_server import TerraLiteServer
        except ImportError:
            from lite_server import TerraLiteServer
        port = args.port if os.environ.get('ZMK_MANAGED') else _find_free_port(args.host, args.port)
        lan_ips = C.get_lan_ips()
        lan_ip = lan_ips[0] if lan_ips else '127.0.0.1'
        lite_srv = TerraLiteServer(host=args.host, port=port, extra_dirs=extra_dirs, only_dir=library_dir)
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, lambda *_a: threading.Thread(target=lite_srv.stop, daemon=True).start())
            except Exception:
                pass
        lite_srv.registry.refresh(force=True)
        local_url = f'http://127.0.0.1:{port}/'
        lan_url = f'http://{lan_ip}:{port}/'
        if sys.stdout is not None:
            print('================================================================', flush=True)
            print(f'  Terra Lite (Non-JS) — {len(lite_srv.registry.list_records())} ZIM(s) loaded', flush=True)
            print(f'  Local URL : {local_url}', flush=True)
            if args.host not in ('localhost', '127.0.0.1'):
                print(f'  LAN URL   : {lan_url}', flush=True)
            print('================================================================', flush=True)
        has_gui = (
            os.name == 'nt'
            or sys.platform == 'darwin'
            or bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))
        )
        if not args.no_browser and has_gui:
            threading.Timer(0.6, lambda: webbrowser.open(local_url)).start()
        lite_srv.start(blocking=True)
        return

    ks_bin = termux_reader or C.find_kiwix_serve()
    if not ks_bin:
        print(
            f'[ERROR] Official kiwix-serve binary not found in {C.BIN_DIR} or PATH!\n'
            f'Please place kiwix-serve(.exe) in {C.BIN_DIR} or install kiwix-tools.',
            file=sys.stderr, flush=True,
        )
        sys.exit(1)

    use_https = bool(args.https) and (not args.http)

    zims = discover_zim_files(extra_dirs=extra_dirs, only_dir=library_dir)
    # Termux uses libkiwix directly, with a fixed list of selected archives.
    if termux_reader:
        if not zims:
            ap.error('No .zim or .zimaa files here. Add an archive before starting the reader.')
    else:
        build_library_xml(LIBRARY_XML_PATH, zims)
    last_fp = compute_zim_fingerprint(zims)

    port = args.port if os.environ.get('ZMK_MANAGED') else _find_free_port(args.host, args.port)
    lan_ips = C.get_lan_ips()
    lan_ip = lan_ips[0] if lan_ips else '127.0.0.1'

    if use_https:
        kiwix_addr = '127.0.0.1'
        kiwix_port = _free_local_port()
    else:
        kiwix_addr = _kiwix_address_arg(args.host)
        kiwix_port = port

    threads = max(1, min(16, int(args.threads or 4)))
    if termux_reader:
        cmd = [ks_bin, kiwix_addr, str(kiwix_port), str(threads), *zims]
    else:
        cmd = [
            ks_bin,
            f'--address={kiwix_addr}',
            f'--port={kiwix_port}',
            '--skipInvalid',
            f'--threads={threads}',
            f'--attachToProcess={os.getpid()}',
            '--library', LIBRARY_XML_PATH, '--monitorLibrary',
        ]

    proc = subprocess.Popen(cmd, **_popen_flags())
    if not _wait_tcp(kiwix_addr, kiwix_port, proc, timeout=10.0):
        print(f'[ERROR] Kiwix server failed to start (exit={proc.poll()})', file=sys.stderr, flush=True)
        if proc.poll() is None:
            proc.terminate()
        sys.exit(1)

    stop_event = threading.Event()
    tls_httpd = None
    lite_srv = None

    def _shutdown_handler(*_a):
        stop_event.set()
        if lite_srv is not None:
            threading.Thread(target=lite_srv.stop, daemon=True).start()
        if tls_httpd is not None:
            threading.Thread(target=tls_httpd.shutdown, daemon=True).start()
        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _shutdown_handler)
        except Exception:
            pass

    # 2. Live folder watcher: automatically syncs library.xml whenever ZIMs are added/removed/moved
    def _watch_loop():
        nonlocal last_fp
        while not stop_event.wait(3.0):
            if proc.poll() is not None:
                stop_event.set()
                break
            try:
                cur_zims = discover_zim_files(extra_dirs=extra_dirs, only_dir=library_dir)
                cur_fp = compute_zim_fingerprint(cur_zims)
                if cur_fp != last_fp:
                    cnt = build_library_xml(LIBRARY_XML_PATH, cur_zims)
                    last_fp = cur_fp
                    if lite_srv is not None:
                        lite_srv.registry.refresh(force=True)
                    if sys.stdout is not None:
                        print(f'[Kiwix] Library updated automatically -> {cnt} ZIM(s)', flush=True)
            except Exception as e:
                if sys.stderr is not None:
                    print(f'[Kiwix] Watch error: {e}', file=sys.stderr, flush=True)

    if not termux_reader:
        threading.Thread(target=_watch_loop, daemon=True).start()

    proto = 'https' if use_https else 'http'
    local_url = f'{proto}://127.0.0.1:{port}/'
    lan_url = f'{proto}://{lan_ip}:{port}/'

    lite_port_req = int(args.lite_port or 0)
    lite_bound_port = 0
    if lite_port_req > 0:
        try:
            from .lite_server import TerraLiteServer
        except ImportError:
            from lite_server import TerraLiteServer
        lite_srv = TerraLiteServer(
            host=args.host,
            port=lite_port_req,
            extra_dirs=extra_dirs,
            only_dir=library_dir,
            kiwix_port=port,
            kiwix_proto=proto,
        )
        lite_bound_port = lite_srv.start(blocking=False)

    if use_https:
        cert_path, key_path, _ = ensure_cert(C.CERTS_DIR, lan_ip=lan_ip, lan_ips=lan_ips)
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
        tls_httpd = _TLSProxyServer((args.host, port), _make_transparent_proxy_handler(kiwix_port), ssl_ctx)

    if sys.stdout is not None:
        print(f'================================================================', flush=True)
        print(f'  Kiwix Server — {len(zims)} ZIM(s) loaded', flush=True)
        print(f'  Local URL : {local_url}', flush=True)
        if args.host not in ('localhost','127.0.0.1'):
            print(f'  LAN URL   : {lan_url}', flush=True)
            print(f'  OPDS Feed : {lan_url}catalog/v2/entries', flush=True)
        if lite_bound_port:
            print(f'  Lite NonJS: http://127.0.0.1:{lite_bound_port}/', flush=True)
            if args.host not in ('localhost', '127.0.0.1'):
                print(f'  Lite LAN  : http://{lan_ip}:{lite_bound_port}/', flush=True)
        if termux_reader:
            print('  Restart the server after changing the archive list.', flush=True)
        else:
            print(f'  Drop ZIMs : {library_dir or C.PRIMARY_ZIM_DIR}', flush=True)
            print(f'  Library   : {LIBRARY_XML_PATH}', flush=True)
        print(f'================================================================', flush=True)

    has_gui = (
        os.name == 'nt'
        or sys.platform == 'darwin'
        or bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))
    )
    if not args.no_browser and has_gui:
        threading.Timer(0.6, lambda: webbrowser.open(local_url)).start()

    try:
        if tls_httpd is not None:
            tls_httpd.serve_forever()
        else:
            while not stop_event.is_set():
                if proc.poll() is not None:
                    break
                time.sleep(0.4)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        if lite_srv is not None:
            try:
                lite_srv.stop()
            except Exception:
                pass
        if tls_httpd is not None:
            try:
                tls_httpd.server_close()
            except Exception:
                pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


if __name__ == '__main__':
    try:
        main()
    except Exception:
        if getattr(sys, 'frozen', False):
            import traceback
            with open(os.path.join(C.ROOT, 'terra_error.log'), 'a', encoding='utf-8') as fh:
                traceback.print_exc(file=fh)
        raise

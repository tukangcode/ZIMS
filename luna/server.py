"""
server.py — Luna Web & Knowledge Archive Studio (Windows + Linux, default port 8789).

Run (dev):          python server.py
Run (Windows exe):  Luna.exe
Run (Linux VPS):    python3 server.py --host 0.0.0.0 --port 8789 --no-browser
Set VPS Login:      python3 server.py --init-auth admin YourStrongPassword
"""
import argparse
import base64
import gc
import hmac
import http.cookies
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from zims_ui import render_ui


if getattr(sys, 'frozen', False) and hasattr(os, 'add_dll_directory'):
    _meipass = getattr(sys, '_MEIPASS', None)
    if _meipass and os.path.isdir(_meipass):
        os.add_dll_directory(_meipass)

from core import config as C
from core.ai_engine import ai_enrich_movies, ai_test_connection
from core.captcha_resolvers import test_captcha_provider
from core.zim_builder import MIMES, JobCancelled
from engines.m1_html_stitcher.stitcher import run_stitcher
from engines.m2_warc_mirror.warc_mirror import build_from_warc, build_full_site_mirror, build_polite_mirror
from engines.m2_warc_mirror.estimator import estimate_site
from engines.m3_mediawiki.mediawiki import build_from_wiki_api, build_from_xml_dump, list_wiki_pages, probe_wiki
from engines.m4_elearning.elearning import build_from_course_source, build_from_docs_url
from engines.m5_documents.documents import build_documents_library
from engines.m6_movies.movies import build_movie_library, scan_movies_source

APP_NAME = 'Luna'
APP_VERSION = '2.5.0'
DEFAULT_HOST = os.environ.get('LUNA_HOST', '127.0.0.1')
DEFAULT_PORT = int(os.environ.get('LUNA_PORT', '8789'))

# ---------------- Auth & Sessions ----------------
SESSION_COOKIE = 'luna_session'
AUTH_LOCK = threading.Lock()
SESSIONS = {}
LOGIN_FAILS = {}
MAX_LOGIN_FAILS = 8
LOCKOUT_SEC = 300


def _auth_required():
    a = C.load_config()['auth']
    return bool(a.get('enabled') and a.get('password_hash') and a.get('password_salt'))


def _extract_tok(headers):
    raw = headers.get('Cookie') or ''
    if not raw:
        return None
    try:
        ck = http.cookies.SimpleCookie()
        ck.load(raw)
        return ck[SESSION_COOKIE].value if SESSION_COOKIE in ck else None
    except Exception:
        return None


def _is_authed(handler):
    if not _auth_required():
        return True
    tok = _extract_tok(handler.headers)
    if not tok:
        return False
    now = time.time()
    with AUTH_LOCK:
        s = SESSIONS.get(tok)
        if not s or s['expires'] < now:
            SESSIONS.pop(tok, None)
            return False
        return True


def _create_session(user, hours=24):
    tok = secrets.token_urlsafe(32)
    ttl = max(3600, int(hours) * 3600)
    now = time.time()
    with AUTH_LOCK:
        for k in [k for k, v in SESSIONS.items() if v['expires'] < now]:
            SESSIONS.pop(k, None)
        SESSIONS[tok] = {'user': user, 'expires': now + ttl}
    return tok, ttl


def _check_rate(ip):
    now = time.time()
    with AUTH_LOCK:
        hits = [t for t in LOGIN_FAILS.get(ip, []) if now - t < LOCKOUT_SEC]
        LOGIN_FAILS[ip] = hits
        if len(hits) >= MAX_LOGIN_FAILS:
            return False, max(1, int(LOCKOUT_SEC - (now - hits[0])))
    return True, 0


LOGIN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Luna — Sign In</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;
       background:radial-gradient(900px 500px at 20% 0%,#151b33 0%,transparent 60%),#0b0d14;
       color:#eef2fa;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
  .card{width:380px;max-width:100%;background:#141826;border:1px solid #29324b;border-radius:16px;padding:28px 26px;box-shadow:0 20px 50px rgba(0,0,0,.55)}
  .top{display:flex;align-items:center;gap:12px;margin-bottom:20px}
  .logo{width:42px;height:42px;border-radius:12px;background:linear-gradient(135deg,#7c6cf6,#4ecdc4);display:grid;place-items:center;font-size:22px;color:#0b0d14;font-weight:800}
  h1{margin:0;font-size:19px} .sub{font-size:12px;color:#8e9ab5}
  label{display:block;font-size:12px;font-weight:600;color:#8e9ab5;margin:12px 0 5px}
  input[type=text],input[type=password]{width:100%;background:#0b0d14;color:#eef2fa;border:1px solid #29324b;border-radius:9px;padding:10px 12px;font:inherit;outline:none}
  input:focus{border-color:#7c6cf6}
  .rem{display:flex;align-items:center;gap:7px;margin:14px 0 18px;font-size:12.5px;color:#b8c2da;cursor:pointer}
  button{width:100%;padding:11px;border:0;border-radius:9px;cursor:pointer;font:700 14px inherit;background:linear-gradient(135deg,#7c6cf6,#4ecdc4);color:#0b0d14}
  .err{margin-top:12px;padding:9px 11px;border-radius:8px;font-size:12.5px;background:rgba(239,83,80,.15);border:1px solid rgba(239,83,80,.5);color:#ff8a80;display:none}
</style></head><body>
<form class="card" id="f">
  <div class="top"><div class="logo">☾</div><div><h1>Luna Archive Studio</h1><div class="sub">Sign in to access Web → Offline ZIM</div></div></div>
  <label for="u">Username</label><input id="u" type="text" required autofocus placeholder="admin">
  <label for="p">Password</label><input id="p" type="password" required placeholder="••••••••">
  <label class="rem"><input id="rem" type="checkbox" checked> Remember me (7 days)</label>
  <button id="btn" type="submit">Sign In</button>
  <div class="err" id="err"></div>
</form>
<script>
const f=document.getElementById('f'),err=document.getElementById('err'),btn=document.getElementById('btn');
f.onsubmit=async e=>{
  e.preventDefault();err.style.display='none';btn.disabled=true;
  try{
    const r=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-ZMK-Requested-With':'1'},
      body:JSON.stringify({username:u.value.trim(),password:p.value,remember:rem.checked})});
    const d=await r.json();
    if(!r.ok||!d.ok) throw new Error(d.error||'Login failed');
    location.href='/';
  }catch(ex){err.textContent=ex.message;err.style.display='block';btn.disabled=false;}
};
</script></body></html>"""


# ---------------- Job & Archive Preview State ----------------
def _fresh_job():
    return {
        'state': 'idle', 'phase': '', 'pct': 0.0, 'detail': '',
        'started_at': None, 'elapsed': 0.0, 'log': [], 'result': None, 'error': None, 'challenge': None,
    }


JOB = _fresh_job()
JOB_LOCK = threading.Lock()
STOP_EVENT = threading.Event()
RESUME_EVENT = threading.Event()
ESTIMATE_LOCK = threading.Lock()
ESTIMATE_JOB = {}
SERVER_REF = {'httpd': None}
ARCHIVE_CACHE = {}
ARCHIVE_LOCK = threading.Lock()


def _close_archive(zim_path):
    ap = os.path.abspath(zim_path)
    with ARCHIVE_LOCK:
        if ap in ARCHIVE_CACHE:
            del ARCHIVE_CACHE[ap]
            gc.collect()


def _close_all_archives():
    with ARCHIVE_LOCK:
        n = len(ARCHIVE_CACHE)
        ARCHIVE_CACHE.clear()
    gc.collect()
    gc.collect()
    return n


_ZIM_SERVER_EXACT = {'kiwix-serve', 'kiwix-serve.exe', 'kiwix-desktop', 'kiwix-desktop.exe', 'terra', 'terra.exe'}


def _graceful_release_terra():
    """Politely ask local Terra server to release file handles without killing it."""
    import ssl
    import urllib.request
    ctx = ssl._create_unverified_context()
    for url in ('https://127.0.0.1:8443/api/terra/unload', 'http://127.0.0.1:8443/api/terra/unload'):
        try:
            req = urllib.request.Request(
                url, data=b'{}',
                headers={'Content-Type': 'application/json', 'X-ZMK-Requested-With': '1'},
                method='POST',
            )
            with urllib.request.urlopen(req, timeout=1.5, context=ctx if url.startswith('https') else None) as r:
                if r.status == 200:
                    return True
        except Exception:
            continue
    return False


def _is_zim_server_proc(name):
    low = (name or '').strip().lower()
    return low in _ZIM_SERVER_EXACT


def _iter_processes():
    try:
        import psutil
        out = []
        for p in psutil.process_iter(['pid', 'name']):
            try:
                info = p.info
                out.append((int(info['pid']), str(info.get('name') or ''), p))
            except Exception:
                continue
        return out
    except Exception:
        out = []
        if os.name == 'nt':
            try:
                res = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=5)
                for line in res.stdout.splitlines():
                    parts = [c.strip().strip('"') for c in line.split('","')]
                    if len(parts) >= 2 and parts[1].isdigit():
                        out.append((int(parts[1]), parts[0], None))
            except Exception:
                pass
        return out


def _detect_zim_servers():
    with ARCHIVE_LOCK:
        locks = sorted(os.path.basename(k) for k in ARCHIVE_CACHE.keys())
    me = os.getpid()
    external = []
    for pid, name, _ in _iter_processes():
        if pid == me:
            continue
        if _is_zim_server_proc(name):
            external.append({'pid': pid, 'name': name})
    return {'active': bool(external or locks), 'external': external, 'preview_locks': locks}


def _kill_zim_servers():
    released = _close_all_archives()
    return {'ok': True, 'released_previews': released,
            'terra_graceful_released': False, 'killed': [], 'errors': [],
            'status': _detect_zim_servers()}


def _get_archive(zim_path):
    import libzim.reader as R
    ap = os.path.abspath(zim_path)
    mt = os.path.getmtime(ap)
    with ARCHIVE_LOCK:
        cached = ARCHIVE_CACHE.get(ap)
        if cached and cached[0] == mt:
            return cached[1]
        if cached:
            del ARCHIVE_CACHE[ap]
            gc.collect()
        arch = R.Archive(ap)
        ARCHIVE_CACHE[ap] = (mt, arch)
        return arch


def _log(msg):
    ts = time.strftime('%H:%M:%S')
    with JOB_LOCK:
        JOB['log'].append(f'[{ts}] {msg}')
        if len(JOB['log']) > 600:
            JOB['log'] = JOB['log'][-600:]


def _prog(phase, pct, detail=''):
    with JOB_LOCK:
        JOB['phase'] = phase
        JOB['pct'] = float(pct)
        JOB['detail'] = str(detail)
        if JOB['started_at']:
            JOB['elapsed'] = round(time.time() - JOB['started_at'], 1)


def _pause_for_challenge(event):
    """Keep the current crawl and queue alive until explicit retry or cancellation."""
    # Display host/path only. Never expose query credentials in the new pause event.
    u = urllib.parse.urlsplit(event.get('url', ''))
    target = (u.hostname or '') + u.path
    challenge = {'id': secrets.token_urlsafe(12), 'target': target[:2048],
                 'status': event.get('status'), 'action': 'session_required'}
    with JOB_LOCK:
        if STOP_EVENT.is_set():
            raise JobCancelled('Cancelled')
        phase, detail = JOB['phase'], JOB['detail']
        RESUME_EVENT.clear()
        JOB.update(state='paused', phase='challenge', detail='Waiting for operator to resolve site access',
                   challenge=challenge)
    _log('[WARN] Crawl paused for site access. Resolve access with the site operator, then retry or cancel.')
    try:
        while not RESUME_EVENT.wait(0.2):
            if STOP_EVENT.is_set():
                raise JobCancelled('Cancelled')
        if STOP_EVENT.is_set():
            raise JobCancelled('Cancelled')
        _log('Operator requested one retry of the paused request.')
        return True
    finally:
        with JOB_LOCK:
            JOB.update(state='running', phase=phase, detail=detail, challenge=None)
            RESUME_EVENT.clear()


def _resume_challenge(challenge_id):
    with JOB_LOCK:
        current = JOB.get('challenge') or {}
        if (JOB['state'] != 'paused' or not challenge_id or current.get('id') != challenge_id
                or STOP_EVENT.is_set() or RESUME_EVENT.is_set()):
            return False
        RESUME_EVENT.set()
        return True


def _is_temp_upload(path):
    """Only /api/upload files directly inside the upload directory are disposable."""
    if not isinstance(path, str) or not path:
        return False
    root = os.path.normcase(os.path.abspath(os.path.join(C.WORKSPACES, '_uploads')))
    parent, name = os.path.split(os.path.abspath(path))
    return os.path.normcase(parent) == root and name.startswith('luna_up_')


def _start_bg(fn, *args, cleanup_paths=None, **kwargs):
    _close_all_archives()
    with JOB_LOCK:
        if JOB['state'] in ('running', 'paused'):
            return False
        JOB.clear()
        JOB.update(_fresh_job())
        JOB.update(state='running', phase='starting', started_at=time.time())
        STOP_EVENT.clear()
        RESUME_EVENT.clear()

    def _worker():
        try:
            res = fn(*args, **kwargs)
            if res and res.get('path'):
                _close_archive(res['path'])
            _log(f'[OK] DONE -> {res["filename"]} ({res["size"] / 1048576:.2f} MiB, {res["items"]} items)')
            with JOB_LOCK:
                JOB.update(state='done', phase='done', pct=100.0, detail='Complete',
                           elapsed=round(time.time() - (JOB['started_at'] or time.time()), 1),
                           result=res)
        except JobCancelled:
            _log('[WARN] Job cancelled by user.')
            with JOB_LOCK:
                JOB.update(state='cancelled', phase='', error='Cancelled by user')
        except Exception as e:
            _log(f'[ERR] {e}')
            with JOB_LOCK:
                JOB.update(state='error', error=str(e))
        finally:
            for cp in (cleanup_paths or []):
                try:
                    if os.path.isfile(cp):
                        os.remove(cp)
                except OSError:
                    pass

    threading.Thread(target=_worker, daemon=True).start()
    return True


def _list_zims():
    out = []
    for f in sorted(os.listdir(C.OUT_DIR)):
        if not f.lower().endswith('.zim'):
            continue
        p = os.path.join(C.OUT_DIR, f)
        if os.path.isfile(p):
            st = os.stat(p)
            out.append({'filename': f, 'path': p, 'size': st.st_size, 'mtime': int(st.st_mtime)})
    out.sort(key=lambda x: x['mtime'], reverse=True)
    return out


def _serve_zim(handler, rest):
    parts = rest.lstrip('/').split('/', 1)
    fname = os.path.basename(urllib.parse.unquote(parts[0])) if parts else ''
    rel = urllib.parse.unquote(parts[1]) if len(parts) > 1 and parts[1] else ''
    zp = os.path.join(C.OUT_DIR, fname)
    if not fname.lower().endswith('.zim') or not os.path.isfile(zp):
        handler.send_error(404, 'ZIM not found')
        return
    try:
        arch = _get_archive(zp)
        if not rel:
            entry = arch.main_entry if getattr(arch, 'has_main_entry', False) else arch.get_entry_by_path('index.html')
        else:
            entry = arch.get_entry_by_path(rel)
    except Exception:
        handler.send_error(404, 'Not found in ZIM: ' + rel)
        return
    hops = 0
    while entry is not None and getattr(entry, 'is_redirect', False) and hops < 6:
        entry = entry.get_redirect_entry()
        hops += 1
    if entry is None or getattr(entry, 'is_redirect', False):
        handler.send_error(404, 'Not found in ZIM: ' + rel)
        return
    if not rel and entry.path and '/' in entry.path:
        handler.send_response(302)
        handler.send_header('Location', f'/preview/{urllib.parse.quote(fname)}/{urllib.parse.quote(entry.path, safe="/")}')
        handler.end_headers()
        return
    item = entry.get_item()
    mv = memoryview(item.content)
    total = len(mv)
    mime = item.mimetype or MIMES.get(os.path.splitext(rel)[1].lower(), 'application/octet-stream')
    start, end, status = 0, max(0, total - 1), 200
    rng = handler.headers.get('Range')
    if rng and rng.startswith('bytes=') and total > 0:
        try:
            s, _, e = rng[6:].partition('-')
            start = int(s) if s else 0
            end = min(int(e) if e else total - 1, total - 1)
            if 0 <= start <= end < total:
                status = 206
        except Exception:
            start, end, status = 0, total - 1, 200
    slice_len = (end - start + 1) if total > 0 else 0
    handler.send_response(status)
    handler.send_header('Content-Type', mime)
    handler.send_header('Accept-Ranges', 'bytes')
    handler.send_header('Content-Length', str(slice_len))
    if status == 206:
        handler.send_header('Content-Range', f'bytes {start}-{end}/{total}')
    handler.end_headers()
    try:
        pos = start
        lim = end + 1
        while pos < lim:
            nxt = min(pos + 262144, lim)
            handler.wfile.write(mv[pos:nxt])
            pos = nxt
    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
        pass


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _ip(self):
        peer = (self.client_address[0] or '').strip()
        if peer in ('127.0.0.1', '::1', '::ffff:127.0.0.1'):
            fwd = (self.headers.get('X-Forwarded-For') or '').split(',')[0].strip()
            if fwd:
                return fwd
        return peer

    def _check_csrf(self):
        sfs = (self.headers.get('Sec-Fetch-Site') or '').strip().lower()
        if sfs == 'cross-site':
            return False
        origin = (self.headers.get('Origin') or '').strip()
        host = (self.headers.get('Host') or '').strip().lower()
        if origin == 'null':
            return False
        if origin:
            ou = urllib.parse.urlparse(origin)
            if ou.netloc.lower() != host:
                return False
        ct = (self.headers.get('Content-Type') or '').lower()
        xreq = (self.headers.get('X-ZMK-Requested-With') or '').strip()
        return bool(xreq == '1' or ct.startswith('application/json'))

    def _cookie_hdr(self, tok, ttl):
        is_https = (self.headers.get('X-Forwarded-Proto') or '').lower() == 'https'
        sec = '; Secure' if is_https else ''
        return f'{SESSION_COOKIE}={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age={ttl}{sec}'

    def _json(self, obj, code=200, extra=None):
        b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get('Content-Length', 0))
        return json.loads(self.rfile.read(n).decode('utf-8', errors='replace')) if n > 0 else {}

    def _guard(self, is_api=False):
        if _is_authed(self):
            return True
        if is_api:
            self._json({'error': 'Authentication required', 'login_url': '/login'}, 401)
        else:
            self.send_response(302)
            self.send_header('Location', '/login')
            self.end_headers()
        return False

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path

        if path == '/login':
            if not _auth_required() or _is_authed(self):
                self.send_response(302)
                self.send_header('Location', '/')
                self.end_headers()
                return
            b = LOGIN_HTML.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return

        if path == '/api/auth/status':
            a = C.load_config()['auth']
            self._json({'enabled': _auth_required(), 'authenticated': _is_authed(self),
                        'username': a.get('username') or 'admin', 'has_password': bool(a.get('password_hash'))})
            return

        if not self._guard(is_api=path.startswith('/api/')):
            return

        if path == '/':
            ui = os.path.join(C.UI_DIR, 'index.html')
            with open(ui, 'rb') as page:
                b = render_ui(page.read())
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(b)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b)

        elif path == '/api/info':
            libzim_ok = False
            try:
                import libzim  # noqa
                libzim_ok = True
            except Exception:
                pass
            try:
                disk_free = shutil.disk_usage(C.OUT_DIR).free
            except Exception:
                disk_free = 0
            self._json({
                'app': APP_NAME, 'version': APP_VERSION, 'platform': sys.platform,
                'frozen': bool(getattr(sys, 'frozen', False)),
                'disk_free': disk_free, 'out_dir': C.OUT_DIR,
                'auth_enabled': _auth_required(), 'libzim': libzim_ok,
            })

        elif path == '/api/config':
            self._json(C.safe_config_dict())

        elif path == '/api/job':
            with JOB_LOCK:
                if JOB['state'] in ('running', 'paused') and JOB['started_at']:
                    JOB['elapsed'] = round(time.time() - JOB['started_at'], 1)
                self._json(dict(JOB))

        elif path == '/api/zims':
            self._json({'zims': _list_zims(), 'out_dir': C.OUT_DIR})

        elif path == '/api/system/serving':
            self._json(_detect_zim_servers())

        elif path.startswith('/api/download/'):
            fname = os.path.basename(urllib.parse.unquote(path[len('/api/download/'):]))
            fp = os.path.join(C.OUT_DIR, fname)
            if not fname.lower().endswith('.zim') or not os.path.isfile(fp):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Disposition', f'attachment; filename="{fname}"')
            self.send_header('Content-Length', str(os.path.getsize(fp)))
            self.end_headers()
            with open(fp, 'rb') as fh:
                shutil.copyfileobj(fh, self.wfile)

        elif path.startswith('/preview/'):
            rest = path[len('/preview/'):]
            if rest and '/' not in rest and rest.lower().endswith('.zim'):
                self.send_response(302)
                self.send_header('Location', f'/preview/{rest}/')
                self.end_headers()
                return
            _serve_zim(self, rest)

        elif path == '/open':
            opened = _open_folder(C.OUT_DIR)
            self._json({
                'ok': True,
                'opened_native': opened,
                'headless': not opened,
                'path': os.path.abspath(C.OUT_DIR),
                'files': _list_folder_entries(C.OUT_DIR),
            })

        else:
            self.send_error(404)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        if not self._check_csrf():
            self._json({'error': 'Forbidden (CSRF / cross-origin policy)'}, 403)
            return
        # Streaming binary upload endpoint (avoids Base64 JSON RAM explosion on large files)
        if path == '/api/upload':
            if not self._guard(is_api=True):
                return
            try:
                qs = urllib.parse.parse_qs(u.query)
                orig_name = os.path.basename((qs.get('filename') or ['upload.bin'])[0])
                safe_ext = '.warc.gz' if orig_name.lower().endswith('.warc.gz') else (
                    '.xml.bz2' if orig_name.lower().endswith('.xml.bz2') else (
                        '.xml.gz' if orig_name.lower().endswith('.xml.gz') else (os.path.splitext(orig_name)[1].lower() or '.bin')
                    )
                )
                n = int(self.headers.get('Content-Length', 0))
                if n <= 0 or n > 16 * 1024 * 1024 * 1024:
                    self._json({'error': 'Invalid upload size'}, 400)
                    return
                up_dir = os.path.join(C.WORKSPACES, '_uploads')
                os.makedirs(up_dir, exist_ok=True)
                fd, tmp = tempfile.mkstemp(prefix='luna_up_', suffix=safe_ext, dir=up_dir)
                rem = n
                with os.fdopen(fd, 'wb') as fh:
                    while rem > 0:
                        chunk = self.rfile.read(min(262144, rem))
                        if not chunk:
                            break
                        fh.write(chunk)
                        rem -= len(chunk)
                self._json({'ok': True, 'path': tmp, 'filename': orig_name, 'size': os.path.getsize(tmp)})
            except Exception as e:
                self._json({'error': f'Upload failed: {e}'}, 500)
            return
        try:
            body = self._body()
        except Exception as e:
            self._json({'error': f'Invalid JSON: {e}'}, 400)
            return

        if path == '/api/auth/login':
            ip = self._ip()
            ok_rate, wait_s = _check_rate(ip)
            if not ok_rate:
                self._json({'ok': False, 'error': f'Too many attempts. Retry in {wait_s}s.'}, 429)
                return
            a = C.load_config()['auth']
            if not _auth_required():
                self._json({'ok': True})
                return
            u_ok = hmac.compare_digest(str(body.get('username') or '').strip(), str(a.get('username') or 'admin'))
            p_ok = C.verify_password(str(body.get('password') or ''), a.get('password_hash'), a.get('password_salt'))
            if not (u_ok and p_ok):
                with AUTH_LOCK:
                    LOGIN_FAILS.setdefault(ip, []).append(time.time())
                self._json({'ok': False, 'error': 'Invalid username or password.'}, 401)
                return
            with AUTH_LOCK:
                LOGIN_FAILS.pop(ip, None)
            hours = 168 if body.get('remember') else int(a.get('session_hours') or 24)
            tok, ttl = _create_session(a.get('username') or 'admin', hours=hours)
            self._json({'ok': True}, extra={'Set-Cookie': self._cookie_hdr(tok, ttl)})
            return

        if path == '/api/auth/logout':
            tok = _extract_tok(self.headers)
            with AUTH_LOCK:
                SESSIONS.pop(tok, None)
            self._json({'ok': True}, extra={'Set-Cookie': self._cookie_hdr('', 0)})
            return

        if not self._guard(is_api=True):
            return

        if path == '/api/config':
            try:
                if isinstance(body.get('auth'), dict) and body['auth'].get('enabled'):
                    if not body['auth'].get('password') and not C.load_config()['auth'].get('password_hash'):
                        self._json({'error': 'Set a password before enabling Login protection.'}, 400)
                        return
                saved = C.save_config(body)
                extra = None
                if isinstance(body.get('auth'), dict) and saved['auth'].get('enabled'):
                    tok, ttl = _create_session(saved['auth'].get('username') or 'admin', int(saved['auth'].get('session_hours') or 24))
                    extra = {'Set-Cookie': self._cookie_hdr(tok, ttl)}
                out = C.safe_config_dict(saved)
                out['ok'] = True
                self._json(out, extra=extra)
            except Exception as e:
                self._json({'error': str(e)}, 400)

        elif path == '/api/ai/test':
            try:
                self._json(ai_test_connection(body.get('ai')))
            except Exception as e:
                self._json({'ok': False, 'error': str(e)}, 400)

        elif path == '/api/captcha/test':
            try:
                cap = body.get('captcha') if isinstance(body.get('captcha'), dict) else body
                key = (cap.get('api_key') or '').strip()
                if key == '__KEEP__':
                    key = C.load_config()['captcha'].get('api_key', '')
                self._json(test_captcha_provider(
                    provider=cap.get('provider'), api_key=key,
                    base_url=cap.get('base_url', '')))
            except Exception as e:
                self._json({'ok': False, 'error': str(e)}, 400)

        elif path == '/api/fs/browse':
            res = _browse_fs(body.get('path', ''), kind=body.get('kind', 'all'))
            self._json(res, 200 if res.get('ok') else 400)

        elif path == '/api/m1/stitch':
            files = body.get('files') or []
            cleanups = [
                f['path'] for f in files
                if isinstance(f, dict) and _is_temp_upload(f.get('path'))
            ]
            started = _start_bg(
                run_stitcher,
                body.get('slug', ''), body.get('title', 'Stitched Archive'),
                body.get('folder_path', ''), files,
                bool(body.get('reader_mode', True)), bool(body.get('auto_link', True)),
                bool(body.get('use_ai', False)), body.get('ai'),
                body.get('language', 'eng'), body.get('description', ''),
                bool(body.get('ftindex', True)), _log, _prog, STOP_EVENT,
                cleanup_workspace=bool(body.get('cleanup_workspace', True)),
                cleanup_paths=cleanups,
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/m2/warc':
            warc_path = (body.get('warc_path') or '').strip()
            cleanups = []
            if _is_temp_upload(warc_path):
                cleanups.append(warc_path)
            if not warc_path and body.get('file_b64'):
                ext = os.path.splitext(body.get('filename') or 'archive.warc.gz')[1] or '.warc'
                if (body.get('filename') or '').lower().endswith('.warc.gz'):
                    ext = '.warc.gz'
                fd, tmp = tempfile.mkstemp(prefix='luna_warc_', suffix=ext)
                with os.fdopen(fd, 'wb') as fh:
                    fh.write(base64.b64decode(body['file_b64']))
                warc_path = tmp
                cleanups.append(tmp)
            started = _start_bg(
                build_from_warc, warc_path,
                body.get('slug', ''), body.get('title', 'Web Archive'),
                body.get('language', 'eng'), body.get('description', ''),
                bool(body.get('ftindex', True)), bool(body.get('delete_warc_cache', True)),
                bool(body.get('clean_content', False)), bool(body.get('use_ai', False)), body.get('ai'),
                _log, _prog, STOP_EVENT,
                cleanup_paths=cleanups,
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/m2/estimate':
            stop=threading.Event()
            token=str(body.get('request_id') or '')[:80]
            with ESTIMATE_LOCK:
                if ESTIMATE_JOB:
                    self._json({'error':'An estimate is already running'},409)
                    return
                ESTIMATE_JOB.update(token=token,stop=stop)
            try:
                self._json(estimate_site(body.get('url',''),full=bool(body.get('full')),
                    include_subdomains=bool(body.get('include_subdomains')),prefix_filter=body.get('prefix_filter',''),
                    lock_to_start_path=bool(body.get('lock_to_start_path',True)),exclude_patterns=body.get('exclude_patterns',''),
                    limit=body.get('limit',24),stop_event=stop))
            except JobCancelled:
                self._json({'cancelled':True})
            except Exception as e:
                self._json({'error':str(e)},400)
            finally:
                with ESTIMATE_LOCK:ESTIMATE_JOB.clear()

        elif path == '/api/m2/estimate/cancel':
            with ESTIMATE_LOCK:
                if ESTIMATE_JOB and ESTIMATE_JOB['token']==body.get('request_id'):
                    ESTIMATE_JOB['stop'].set()
            self._json({'ok':True})

        elif path == '/api/m2/mirror':
            started = _start_bg(
                build_polite_mirror, body.get('url', ''),
                body.get('slug', ''), body.get('title', ''),
                int(body.get('max_pages') or 40), int(body['max_depth'] if body.get('max_depth') is not None else 2),
                body.get('prefix_filter', ''), bool(body.get('lock_to_start_path', True)),
                bool(body.get('clean_content', False)), bool(body.get('use_ai', False)), body.get('ai'),
                body.get('language', 'eng'), body.get('description', ''),
                bool(body.get('ftindex', True)), bool(body.get('delete_warc_cache', True)),
                _log, _prog, STOP_EVENT, challenge_handler=_pause_for_challenge,
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/m2/fullsite':
            started = _start_bg(
                build_full_site_mirror, body.get('url', ''),
                body.get('slug', ''), body.get('title', ''),
                int(body.get('max_pages') or 300), int(body['max_depth'] if body.get('max_depth') is not None else 6),
                int(body.get('max_size_mb') if body.get('max_size_mb') is not None else 500),
                bool(body.get('include_subdomains', False)), bool(body.get('use_sitemap', True)),
                bool(body.get('include_pdfs', True)), body.get('exclude_patterns', ''),
                str(body.get('start_page_mode') or 'homepage'),
                bool(body.get('clean_content', False)), bool(body.get('use_ai', False)), body.get('ai'),
                body.get('language', 'eng'), body.get('description', ''),
                bool(body.get('ftindex', True)), bool(body.get('delete_warc_cache', True)),
                _log, _prog, STOP_EVENT, challenge_handler=_pause_for_challenge,
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/m3/probe':
            try:
                self._json(probe_wiki(body.get('url', '')))
            except Exception as e:
                self._json({'error': str(e)}, 400)

        elif path == '/api/m3/list':
            try:
                pages = list_wiki_pages(body.get('api_url', ''), body.get('category', ''), int(body.get('limit') or 100))
                self._json({'pages': pages, 'count': len(pages)})
            except Exception as e:
                self._json({'error': str(e)}, 400)

        elif path == '/api/m3/xml':
            xml_path = (body.get('xml_path') or '').strip()
            cleanups = []
            if _is_temp_upload(xml_path):
                cleanups.append(xml_path)
            if not xml_path and body.get('file_b64'):
                fn = (body.get('filename') or 'dump.xml').lower()
                suf = '.xml.bz2' if fn.endswith('.bz2') else ('.xml.gz' if fn.endswith('.gz') else '.xml')
                fd, tmp = tempfile.mkstemp(prefix='luna_mw_', suffix=suf)
                with os.fdopen(fd, 'wb') as fh:
                    fh.write(base64.b64decode(body['file_b64']))
                xml_path = tmp
                cleanups.append(tmp)
            started = _start_bg(
                build_from_xml_dump, xml_path,
                body.get('slug', ''), body.get('title', 'MediaWiki Archive'),
                int(body.get('max_pages') or 500), body.get('language', 'eng'),
                body.get('description', ''), bool(body.get('ftindex', True)),
                _log, _prog, STOP_EVENT,
                cleanup_workspace=bool(body.get('cleanup_workspace', True)),
                cleanup_paths=cleanups,
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/m3/api-build':
            started = _start_bg(
                build_from_wiki_api, body.get('api_url', ''), body.get('titles') or [],
                body.get('slug', ''), body.get('title', 'MediaWiki Archive'),
                bool(body.get('include_images', True)), body.get('language', 'eng'),
                body.get('description', ''), bool(body.get('ftindex', True)),
                _log, _prog, STOP_EVENT,
                cleanup_workspace=bool(body.get('cleanup_workspace', True)),
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/m4/course':
            src_path = (body.get('source_path') or '').strip()
            cleanups = []
            if _is_temp_upload(src_path):
                cleanups.append(src_path)
            if not src_path and body.get('file_b64'):
                ext = '.imscc' if (body.get('filename') or '').lower().endswith('.imscc') else '.zip'
                fd, tmp = tempfile.mkstemp(prefix='luna_lms_', suffix=ext)
                with os.fdopen(fd, 'wb') as fh:
                    fh.write(base64.b64decode(body['file_b64']))
                src_path = tmp
                cleanups.append(tmp)
            started = _start_bg(
                build_from_course_source, src_path,
                body.get('slug', ''), body.get('title', 'Offline Course'),
                bool(body.get('use_ai', False)), body.get('ai'),
                body.get('language', 'eng'), body.get('description', ''),
                bool(body.get('ftindex', True)), _log, _prog, STOP_EVENT,
                cleanup_workspace=bool(body.get('cleanup_workspace', True)),
                cleanup_paths=cleanups,
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/m4/docs':
            started = _start_bg(
                build_from_docs_url, body.get('url', ''),
                body.get('slug', ''), body.get('title', ''),
                int(body.get('max_pages') or 40), bool(body.get('use_ai', False)), body.get('ai'),
                body.get('language', 'eng'), body.get('description', ''),
                bool(body.get('ftindex', True)), _log, _prog, STOP_EVENT, challenge_handler=_pause_for_challenge,
                cleanup_workspace=bool(body.get('cleanup_workspace', True)),
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/m5/documents':
            files = body.get('files') or []
            cleanups = [
                f['path'] for f in files
                if isinstance(f, dict) and _is_temp_upload(f.get('path'))
            ]
            started = _start_bg(
                build_documents_library,
                body.get('slug', ''), body.get('title', 'Offline Document Library'),
                body.get('folder_path', ''), files,
                bool(body.get('use_ai', False)), body.get('ai'),
                body.get('language', 'eng'), body.get('description', ''),
                bool(body.get('ftindex', True)), _log, _prog, STOP_EVENT,
                body.get('ui_theme', 'kindle'), bool(body.get('thumbnails', True)),
                cleanup_workspace=bool(body.get('cleanup_workspace', True)),
                cleanup_paths=cleanups,
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/m6/scan':
            try:
                self._json(scan_movies_source(body.get('folder_path', ''), body.get('files') or []))
            except Exception as e:
                self._json({'ok': False, 'error': str(e)}, 400)

        elif path == '/api/m6/ai-metadata':
            try:
                movies = body.get('movies') or []
                if not movies:
                    self._json({'ok': False, 'error': 'Scan or add movies first before running AI metadata.'}, 400)
                    return
                res = ai_enrich_movies(movies, ai_cfg=body.get('ai'))
                res['ok'] = True
                self._json(res)
            except Exception as e:
                self._json({'ok': False, 'error': str(e)}, 400)

        elif path == '/api/m6/movies':
            files = body.get('files') or []
            movies_spec = body.get('movies') or []
            cleanups = []
            for f in files:
                if isinstance(f, dict) and _is_temp_upload(f.get('path')):
                    cleanups.append(f['path'])
            for m in movies_spec:
                if not isinstance(m, dict):
                    continue
                for k in ('path', 'poster_path'):
                    p = m.get(k)
                    if _is_temp_upload(p):
                        cleanups.append(p)
                for s in (m.get('subtitles') or []):
                    sp = s.get('path') if isinstance(s, dict) else ''
                    if _is_temp_upload(sp):
                        cleanups.append(sp)
            started = _start_bg(
                build_movie_library,
                body.get('slug', ''), body.get('title', 'Offline Movie Library'),
                body.get('folder_path', ''), files, movies_spec,
                bool(body.get('use_ai', False)), body.get('ai'),
                body.get('language', 'eng'), body.get('description', ''),
                bool(body.get('ftindex', True)), _log, _prog, STOP_EVENT,
                body.get('ui_theme', 'cinema'),
                str(body.get('video_mode') or 'smart_copy'),
                str(body.get('quality') or '720p'),
                bool(body.get('extract_embedded_subs', True)),
                cleanup_workspace=bool(body.get('cleanup_workspace', True)),
                cleanup_paths=list(dict.fromkeys(cleanups)),
            )
            self._json({'started': True} if started else {'error': 'A job is already running'}, 200 if started else 409)

        elif path == '/api/job/resume':
            ok = _resume_challenge(body.get('challenge_id'))
            self._json({'ok': True} if ok else {'error': 'No matching paused job'}, 200 if ok else 409)

        elif path == '/api/cancel':
            STOP_EVENT.set()
            self._json({'cancelling': True})

        elif path == '/api/job/clear-log':
            with JOB_LOCK:
                JOB['log'] = []
            self._json({'ok': True})

        elif path == '/api/system/kill-servers':
            self._json(_kill_zim_servers())

        elif path == '/api/shutdown':
            self._json({'ok': True})
            STOP_EVENT.set()
            with ESTIMATE_LOCK:
                if ESTIMATE_JOB:ESTIMATE_JOB['stop'].set()
            threading.Timer(0.3, lambda: SERVER_REF['httpd'].shutdown() if SERVER_REF['httpd'] else None).start()

        else:
            self.send_error(404)

    def do_DELETE(self):
        if not self._check_csrf():
            self._json({'error': 'Forbidden (CSRF / cross-origin policy)'}, 403)
            return
        if not self._guard(is_api=True):
            return
        u = urllib.parse.urlparse(self.path)
        if u.path.startswith('/api/zims/'):
            fname = os.path.basename(urllib.parse.unquote(u.path[len('/api/zims/'):]))
            fp = os.path.join(C.OUT_DIR, fname)
            if not fname.lower().endswith('.zim') or not os.path.isfile(fp):
                self._json({'error': 'Not found'}, 404)
                return
            try:
                _close_archive(fp)
                try:
                    os.remove(fp)
                except OSError as e:
                    if isinstance(e, PermissionError) or getattr(e, 'winerror', None) == 32:
                        _close_all_archives()
                        time.sleep(0.2)
                        os.remove(fp)
                    else:
                        raise
                self._json({'ok': True})
            except OSError as e:
                if isinstance(e, PermissionError) or getattr(e, 'winerror', None) == 32:
                    self._json({
                        'ok': False,
                        'error': 'File is locked by a running ZIM server (WinError 32). Release previews, then close the reader in the Hub.'
                    }, 409)
                else:
                    self._json({'ok': False, 'error': str(e)}, 500)
            except Exception as e:
                self._json({'ok': False, 'error': str(e)}, 500)
        else:
            self.send_error(404)


def _open_folder(p):
    """Open folder in native OS file manager if a GUI session exists. Returns True if opened natively."""
    try:
        if os.name == 'nt':
            os.startfile(p)
            return True
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', p])
            return True
        elif shutil.which('xdg-open') and (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            subprocess.Popen(['xdg-open', p])
            return True
    except Exception:
        pass
    return False


def _list_folder_entries(folder_path):
    entries = []
    try:
        for name in sorted(os.listdir(folder_path), key=lambda x: x.lower()):
            fp = os.path.join(folder_path, name)
            try:
                st = os.stat(fp)
                is_dir = os.path.isdir(fp)
                entries.append({
                    'name': name,
                    'is_dir': is_dir,
                    'size': 0 if is_dir else st.st_size,
                    'mtime': st.st_mtime,
                    'is_zim': (not is_dir) and name.lower().endswith('.zim'),
                })
            except OSError:
                continue
    except OSError:
        pass
    return entries


_BROWSE_EXTS = {
    'all': None,
    'html': {'.html', '.htm', '.md', '.markdown', '.txt'},
    'warc': {'.warc', '.gz', '.wacz', '.zip'},
    'xml': {'.xml', '.bz2', '.gz'},
    'course': {'.zip', '.imscc', '.html', '.htm', '.md', '.markdown', '.txt', '.pdf', '.mp4', '.webm'},
    'docs': {'.pdf', '.epub', '.cbz', '.zip', '.md', '.markdown', '.txt'},
    'movies': {'.mp4', '.m4v', '.mkv', '.webm', '.mov', '.avi', '.ts', '.ogv', '.srt', '.vtt', '.ass', '.ssa', '.jpg', '.jpeg', '.png', '.webp'},
    'videos': {'.mp4', '.m4v', '.mkv', '.webm', '.mov', '.avi', '.ts', '.ogv'},
    'subtitles': {'.vtt', '.srt', '.ass', '.ssa'},
    'images': {'.jpg', '.jpeg', '.png', '.webp'},
}


def _browse_fs(target_path, kind='all'):
    """Safe cross-platform directory & file browser for picking local folders/files directly without upload."""
    raw = (target_path or '').strip()
    if raw and os.path.isfile(os.path.expanduser(raw)):
        raw = os.path.dirname(os.path.abspath(os.path.expanduser(raw)))
    if not raw:
        if os.name == 'nt':
            import string
            drives = [f'{c}:\\' for c in string.ascii_uppercase if os.path.isdir(f'{c}:\\')]
            return {
                'ok': True, 'path': '', 'parent': '', 'is_root': True,
                'dirs': [{'name': d, 'path': d} for d in drives],
                'files': [], 'match_count': 0,
            }
        raw = os.path.expanduser('~') or '/'
    cur = os.path.abspath(os.path.expanduser(raw))
    if not os.path.isdir(cur):
        return {'ok': False, 'error': f'Folder not found: {cur}'}
    parent = os.path.dirname(cur)
    if parent == cur:
        parent = '' if os.name == 'nt' else '/'
    exts = _BROWSE_EXTS.get(str(kind or 'all').strip().lower())
    dirs = []
    files = []
    try:
        for entry in sorted(os.scandir(cur), key=lambda e: e.name.lower()):
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.startswith('.') and entry.name not in ('.', '..'):
                        continue
                    dirs.append({'name': entry.name, 'path': entry.path})
                elif entry.is_file(follow_symlinks=False):
                    if entry.name.startswith('.'):
                        continue
                    ext = os.path.splitext(entry.name)[1].lower()
                    if exts is None or ext in exts:
                        st = entry.stat(follow_symlinks=False)
                        files.append({
                            'name': entry.name,
                            'path': entry.path,
                            'size': st.st_size,
                            'ext': ext,
                        })
            except OSError:
                continue
    except PermissionError:
        return {'ok': False, 'error': f'Permission denied: {cur}'}
    except OSError as e:
        return {'ok': False, 'error': str(e)}
    return {
        'ok': True, 'path': cur, 'parent': parent, 'is_root': False,
        'dirs': dirs, 'files': files, 'match_count': len(files),
    }


def _find_free_port(host, preferred):
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    return preferred


def main(argv=None):
    ap = argparse.ArgumentParser(description='Luna — Web & Knowledge Archive Studio')
    ap.add_argument('--host', default=DEFAULT_HOST)
    ap.add_argument('--port', type=int, default=DEFAULT_PORT)
    ap.add_argument('--open', action='store_true')
    ap.add_argument('--no-browser', action='store_true')
    ap.add_argument('--init-auth', nargs=2, metavar=('USER', 'PASSWORD'))
    args = ap.parse_args(argv)

    if args.init_auth:
        C.set_auth_credentials(args.init_auth[0], args.init_auth[1], enabled=True)
        print(f'Luna secure login enabled for "{args.init_auth[0]}".')
        return

    if os.environ.get('LUNA_USER') and os.environ.get('LUNA_PASS'):
        C.set_auth_credentials(os.environ['LUNA_USER'], os.environ['LUNA_PASS'], enabled=True)

    port = args.port if os.environ.get('ZMK_MANAGED') else _find_free_port(args.host, args.port)
    httpd = ThreadingHTTPServer((args.host, port), H)
    SERVER_REF['httpd'] = httpd
    disp = '127.0.0.1' if args.host in ('0.0.0.0', '') else args.host
    url = f'http://{disp}:{port}/'
    if sys.stdout is not None:
        print(f'{APP_NAME} v{APP_VERSION} running on http://{args.host}:{port}/  (open {url})', flush=True)

    has_gui = (os.name == 'nt' or sys.platform == 'darwin' or bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')))
    if (getattr(sys, 'frozen', False) or args.open) and not args.no_browser and has_gui:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        if getattr(sys, 'frozen', False):
            import traceback
            with open(os.path.join(C.ROOT, 'luna_error.log'), 'a', encoding='utf-8') as fh:
                traceback.print_exc(file=fh)
        raise

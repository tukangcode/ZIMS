"""
pipeline.py — Lilith YouTube -> Offline ZIM engine (Windows + Linux cross-platform).

Features:
  - Frozen-safe & OS-safe path resolution (Windows dev, Windows Lilith.exe, Linux VPS/desktop)
  - Ready-click 360p / 480p / 720p presets + Ultra-Fast Smart Remux (stream copy) + Fast Re-encode
  - 3 selectable offline ZIM UI templates: YouTube Style, Old Classic, Minimalist Archive
  - Built-in AI Categorization (Gemini, OpenAI, OpenRouter, Groq, Ollama, Custom) using stdlib only
  - Flexible URL/video import from JSON, CSV, TSV, or plain-text lists
  - Live download (%) & encode (%) progress callbacks + clean cancellation
  - Workspace cleanup option for small SSDs (e.g., 30 GB Linux VPS)
"""
import csv
import datetime
import glob
import hashlib
import hmac
import io
import json
import os
import random
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

try:
    from .plugins import multisite
except ImportError:  # standalone lilith/server.py
    from plugins import multisite

# ---------------- Path Resolution (Windows + Linux, Dev + Unified Frozen) ----------------
_ENV_ROOT = (os.environ.get('LILITH_DATA_DIR') or '').strip()
if _ENV_ROOT:
    ROOT = os.path.abspath(_ENV_ROOT)
    ASSET_ROOT = os.path.dirname(os.path.abspath(__file__))
elif getattr(sys, 'frozen', False):
    _EXE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    if os.path.isdir(os.path.join(_EXE_DIR, 'data', 'lilith')) or os.path.basename(sys.executable).lower().startswith('zimmakerkit'):
        ROOT = os.path.join(_EXE_DIR, 'data', 'lilith')
    else:
        ROOT = _EXE_DIR
    ASSET_ROOT = os.path.join(getattr(sys, '_MEIPASS', _EXE_DIR), 'lilith')
    if not os.path.isdir(ASSET_ROOT):
        ASSET_ROOT = _EXE_DIR
else:
    ROOT = os.path.dirname(os.path.abspath(__file__))
    ASSET_ROOT = ROOT

_SHARED_BIN = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), 'bin') if getattr(sys, 'frozen', False) else os.path.join(os.path.dirname(ASSET_ROOT), 'bin')
BIN = _SHARED_BIN if (_SHARED_BIN and os.path.isdir(_SHARED_BIN)) else os.path.join(ROOT, 'bin')
TEMPLATE = os.path.join(ROOT, 'template') if os.path.isdir(os.path.join(ROOT, 'template')) else os.path.join(ASSET_ROOT, 'template')
WORKSPACES = os.path.join(ROOT, 'workspace')
OUT_DIR = os.path.join(ROOT, 'out')
CONFIG_PATH = os.path.join(ROOT, 'lilith_config.json')
os.makedirs(WORKSPACES, exist_ok=True)
os.makedirs(OUT_DIR, exist_ok=True)

IS_WIN = (os.name == 'nt')


def _find(name):
    exe_name = name + '.exe' if IS_WIN else name
    p = os.path.join(BIN, exe_name)
    if os.path.exists(p):
        return p
    found = shutil.which(name) or shutil.which(exe_name)
    return found or exe_name


YTDLP = _find('yt-dlp')
FFMPEG = _find('ffmpeg')


def _ytdlp_ffmpeg_args():
    """Only pass --ffmpeg-location if bundled inside ./bin; otherwise let yt-dlp find system ffmpeg."""
    exe_name = 'ffmpeg.exe' if IS_WIN else 'ffmpeg'
    if os.path.exists(os.path.join(BIN, exe_name)):
        return ['--ffmpeg-location', BIN]
    return []


APP_VERSION = '2.5.0'

# Ready-click quality presets (default: fast veryfast preset + clean bitrate balance)
PRESETS = {
    'audio': {
        'crf': '30', 'preset': 'veryfast', 'maxh': 0, 'fps': 0, 'audio': '64k',
        'audio_only': True,
        'label': 'Audio Only — Podcast / Lecture',
        'desc': 'Ultra-compact offline audio archive (M4A/AAC ~0.5 MB/min, ideal for Sneakernet)',
    },
    '360p': {
        'crf': '30', 'preset': 'veryfast', 'maxh': 360, 'fps': 30, 'audio': '64k',
        'label': '360p — Smallest & Fastest',
        'desc': 'Tiny files, ideal for low storage or slow CPUs (~2–3 MB/min)',
    },
    '480p': {
        'crf': '28', 'preset': 'veryfast', 'maxh': 480, 'fps': 30, 'audio': '96k',
        'label': '480p — Balanced Offline',
        'desc': 'Sharp on phones/tablets, compact archive (~4–6 MB/min)',
    },
    '720p': {
        'crf': '26', 'preset': 'veryfast', 'maxh': 720, 'fps': 30, 'audio': '128k',
        'label': '720p — Crisp HD (Default)',
        'desc': 'Clear HD playback for desktop & mobile (~8–12 MB/min)',
    },
}

TEMPLATES = {
    'youtube': {
        'id': 'youtube',
        'name': 'YouTube Style',
        'desc': 'Modern dark tube grid, sticky search & chips, Watch page with metadata card & Up Next sidebar.',
    },
    'classic': {
        'id': 'classic',
        'name': 'Old Classic',
        'desc': 'Retro 2008–2012 light-mode video archive with bordered cards, classic search & About box.',
    },
    'minimal': {
        'id': 'minimal',
        'name': 'Minimalist Archive',
        'desc': 'Distraction-free dark editorial catalog with clean typography, search, chips & details.',
    },
}

DEF_CRF, DEF_PRESET, DEF_MAXH, DEF_FPS, DEF_AUDIO = '26', 'veryfast', 720, 30, '128k'

MIMES = {
    '.html': 'text/html; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.mp4': 'video/mp4',
    '.m4a': 'audio/mp4',
    '.mp3': 'audio/mpeg',
    '.webm': 'video/webm',
    '.vtt': 'text/vtt; charset=utf-8',
    '.webp': 'image/webp',
    '.txt': 'text/plain; charset=utf-8',
    '.svg': 'image/svg+xml',
}


class BuildCancelled(Exception):
    """Raised when the user cancels an active job."""


def _popen_flags():
    if IS_WIN:
        return {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)}
    return {}


def _run(cmd, **kw):
    opts = _popen_flags()
    opts.update(kw)
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', **opts)


def _run_cancellable(cmd, stop_event=None, line_cb=None):
    """Run subprocess streaming merged stdout/stderr lines; kills cleanly if stop_event is set."""
    if stop_event and stop_event.is_set():
        raise BuildCancelled('Build cancelled by user')

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
        bufsize=1,
        **_popen_flags(),
    )

    killed_by_cancel = threading.Event()

    def _watchdog():
        while proc.poll() is None:
            if stop_event and stop_event.is_set():
                killed_by_cancel.set()
                # Windows standalone yt-dlp may keep the pipe open in a child.
                if os.name == 'nt':
                    import psutil
                    try:
                        children = psutil.Process(proc.pid).children(recursive=True)
                    except psutil.Error:
                        children = []
                    for child in reversed(children):
                        try:
                            child.terminate()
                        except psutil.Error:
                            pass
                try:
                    proc.terminate()
                except OSError:
                    pass
                time.sleep(0.4)
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                return
            time.sleep(0.15)

    wd = None
    if stop_event is not None:
        wd = threading.Thread(target=_watchdog, daemon=True)
        wd.start()

    tail = []
    try:
        if proc.stdout is not None:
            for raw_line in proc.stdout:
                line = raw_line.rstrip('\r\n')
                if line:
                    tail.append(line)
                    if len(tail) > 40:
                        tail = tail[-40:]
                    if line_cb:
                        line_cb(line)
        proc.wait()
    finally:
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:
                pass
        if wd is not None:
            wd.join(timeout=1.0)

    if killed_by_cancel.is_set() or (stop_event and stop_event.is_set()):
        raise BuildCancelled('Build cancelled by user')

    return proc.returncode, '\n'.join(tail)


def slugify(s):
    s = re.sub(r'[^a-z0-9]+', '_', (s or '').lower()).strip('_')
    return s[:60] or 'archive'


# ---------------- Persistent Config (AI + Proxy Pool + Auth) ----------------
DEFAULT_CONFIG = {
    'ai': {
        'provider': 'gemini',
        'api_key': '',
        'base_url': '',
        'model': 'gemini-2.5-flash',
        'mode': 'discover',       # discover | existing | hybrid
        'custom_prompt': '',
        'batch_size': 35,
    },
    'proxy': {
        'enabled': False,
        'mode': 'round_robin',    # single | round_robin | random | sticky_failover
        'pool': [],               # list of normalized proxy URLs
        'retries_per_video': 2,
        'apply_to_listing': True,
    },
    'auth': {
        'enabled': False,
        'username': 'admin',
        'password_hash': '',
        'password_salt': '',
        'session_hours': 24,
    },
    'cookies': {
        'mode': 'none',           # none | file | browser
        'file_path': '',          # path to Netscape cookies.txt
        'browser': '',            # chrome | edge | firefox | brave
    },
    'sound': {
        'enabled': True,
        'on_done': True,
        'on_error': True,
        'on_video_fail': True,
        'volume': 0.8,
        'custom_done': '',
        'custom_done_name': '',
        'custom_error': '',
        'custom_error_name': '',
    },
}

AI_PROVIDER_DEFAULTS = {
    'gemini':     {'base_url': 'https://generativelanguage.googleapis.com/v1beta', 'model': 'gemini-2.5-flash', 'needs_key': True},
    'openai':     {'base_url': 'https://api.openai.com/v1',                        'model': 'gpt-4o-mini',      'needs_key': True},
    'openrouter': {'base_url': 'https://openrouter.ai/api/v1',                     'model': 'google/gemini-2.5-flash', 'needs_key': True},
    'groq':       {'base_url': 'https://api.groq.com/openai/v1',                   'model': 'llama-3.3-70b-versatile', 'needs_key': True},
    'deepseek':   {'base_url': 'https://api.deepseek.com/v1',                      'model': 'deepseek-chat',    'needs_key': True},
    'ollama':     {'base_url': 'http://127.0.0.1:11434/v1',                        'model': 'llama3.2',         'needs_key': False},
    'custom':     {'base_url': '',                                                 'model': '',                 'needs_key': False},
}


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding='utf-8') as fh:
                saved = json.load(fh)
            for section in ('ai', 'proxy', 'auth', 'cookies', 'sound'):
                if isinstance(saved.get(section), dict):
                    cfg[section].update(saved[section])
        except Exception:
            pass
    return cfg


def save_config(new_cfg):
    cfg = load_config()
    if isinstance(new_cfg.get('ai'), dict):
        ai_in = dict(new_cfg['ai'])
        if ai_in.get('api_key') == '__KEEP__':
            ai_in['api_key'] = cfg['ai'].get('api_key', '')
        cfg['ai'].update(ai_in)
    if isinstance(new_cfg.get('proxy'), dict):
        pr_in = dict(new_cfg['proxy'])
        if 'pool' in pr_in:
            if isinstance(pr_in['pool'], str):
                pr_in['pool'] = parse_proxy_list(pr_in['pool'])
            elif isinstance(pr_in['pool'], list):
                pr_in['pool'] = parse_proxy_list('\n'.join(str(x) for x in pr_in['pool']))
        if 'retries_per_video' in pr_in:
            pr_in['retries_per_video'] = max(1, min(10, int(pr_in['retries_per_video'] or 2)))
        cfg['proxy'].update(pr_in)
    if isinstance(new_cfg.get('auth'), dict):
        au_in = dict(new_cfg['auth'])
        new_pw = au_in.pop('password', None)
        if new_pw:
            h_hex, s_hex = hash_password(str(new_pw))
            au_in['password_hash'] = h_hex
            au_in['password_salt'] = s_hex
        if 'username' in au_in:
            au_in['username'] = str(au_in['username'] or 'admin').strip() or 'admin'
        if 'session_hours' in au_in:
            au_in['session_hours'] = max(1, min(720, int(au_in['session_hours'] or 24)))
        cfg['auth'].update(au_in)
    if isinstance(new_cfg.get('cookies'), dict):
        ck_in = dict(new_cfg['cookies'])
        mode = str(ck_in.get('mode') or cfg['cookies'].get('mode') or 'none').lower()
        if mode not in ('none', 'file', 'browser'):
            mode = 'none'
        ck_in['mode'] = mode
        if 'browser' in ck_in:
            br = str(ck_in['browser'] or '').strip().lower()
            ck_in['browser'] = br if br in ('', 'chrome', 'edge', 'firefox', 'brave', 'chromium', 'opera') else ''
        if 'file_path' in ck_in and ck_in['file_path']:
            fp_raw = str(ck_in['file_path']).strip()
            try:
                ap = os.path.abspath(os.path.join(ROOT, fp_raw)) if not os.path.isabs(fp_raw) else os.path.abspath(fp_raw)
                if os.path.normcase(os.path.commonpath([os.path.abspath(ROOT), ap])) == os.path.normcase(os.path.abspath(ROOT)):
                    ck_in['file_path'] = os.path.relpath(ap, ROOT).replace('\\', '/')
            except ValueError:
                pass
        cfg['cookies'].update(ck_in)
    if isinstance(new_cfg.get('sound'), dict):
        sn_in = dict(new_cfg['sound'])
        for bkey in ('enabled', 'on_done', 'on_error', 'on_video_fail'):
            if bkey in sn_in:
                sn_in[bkey] = bool(sn_in[bkey])
        if 'volume' in sn_in:
            try:
                vol = float(sn_in['volume'])
                if vol != vol:  # NaN
                    vol = 0.8
            except (TypeError, ValueError):
                vol = 0.8
            sn_in['volume'] = round(max(0.0, min(1.0, vol)), 2)
        for skey in ('custom_done', 'custom_error'):
            if skey in sn_in:
                sn_in[skey] = os.path.basename(str(sn_in[skey] or '').strip())
        for nkey in ('custom_done_name', 'custom_error_name'):
            if nkey in sn_in:
                sn_in[nkey] = str(sn_in[nkey] or '').strip()[:120]
        cfg['sound'].update(sn_in)
    with open(CONFIG_PATH, 'w', encoding='utf-8') as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    try:
        if not IS_WIN:
            os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass
    return cfg


# ---------------- Custom Sound Alarm Storage ----------------
SOUND_MIMES = {
    '.mp3': 'audio/mpeg',
    '.wav': 'audio/wav',
    '.ogg': 'audio/ogg',
    '.m4a': 'audio/mp4',
    '.webm': 'audio/webm',
    '.flac': 'audio/flac',
    '.aac': 'audio/aac',
}
MAX_SOUND_BYTES = 5 * 1024 * 1024  # 5 MiB


def _sounds_dir():
    return os.path.join(ROOT, 'sounds')


def get_custom_sound_path(kind):
    if kind not in ('done', 'error'):
        return None
    cfg = load_config()
    fname = os.path.basename(str((cfg.get('sound') or {}).get('custom_' + kind) or '').strip())
    if not fname:
        return None
    sdir = os.path.abspath(_sounds_dir())
    cand = os.path.abspath(os.path.join(sdir, fname))
    try:
        if os.path.normcase(os.path.commonpath([sdir, cand])) != os.path.normcase(sdir):
            return None
    except ValueError:
        return None
    if os.path.isfile(cand) and os.path.splitext(cand)[1].lower() in SOUND_MIMES:
        return cand
    return None


def save_custom_sound(kind, original_name, raw_bytes):
    if kind not in ('done', 'error'):
        raise ValueError('Invalid sound alarm kind (use "done" or "error")')
    if not raw_bytes:
        raise ValueError('Uploaded audio file is empty')
    if len(raw_bytes) > MAX_SOUND_BYTES:
        raise ValueError(f'Audio file is too large (max {MAX_SOUND_BYTES // (1024 * 1024)} MiB)')
    orig = os.path.basename(str(original_name or '').strip())
    ext = os.path.splitext(orig)[1].lower()
    if ext not in SOUND_MIMES:
        raise ValueError('Unsupported audio format. Use MP3, WAV, OGG, M4A, WEBM, FLAC, or AAC.')
    sdir = _sounds_dir()
    os.makedirs(sdir, exist_ok=True)
    # Remove any previous custom file for this kind
    for old in glob.glob(os.path.join(sdir, f'alarm_{kind}.*')):
        try:
            os.remove(old)
        except OSError:
            pass
    stored = f'alarm_{kind}{ext}'
    dst = os.path.join(sdir, stored)
    with open(dst, 'wb') as fh:
        fh.write(raw_bytes)
    return save_config({
        'sound': {
            'custom_' + kind: stored,
            'custom_' + kind + '_name': orig[:120],
        }
    })


def delete_custom_sound(kind):
    if kind not in ('done', 'error'):
        raise ValueError('Invalid sound alarm kind (use "done" or "error")')
    sdir = _sounds_dir()
    for old in glob.glob(os.path.join(sdir, f'alarm_{kind}.*')):
        try:
            os.remove(old)
        except OSError:
            pass
    return save_config({
        'sound': {
            'custom_' + kind: '',
            'custom_' + kind + '_name': '',
        }
    })


# ---------------- Secure Password Hashing (PBKDF2-HMAC-SHA256) ----------------
def hash_password(password, salt_hex=None):
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 260000)
    return dk.hex(), salt.hex()


def verify_password(password, stored_hash, stored_salt):
    if not password or not stored_hash or not stored_salt:
        return False
    try:
        calc, _ = hash_password(password, stored_salt)
        return hmac.compare_digest(calc, stored_hash)
    except Exception:
        return False


def set_auth_credentials(username, password, enabled=True, session_hours=24):
    return save_config({
        'auth': {
            'enabled': bool(enabled),
            'username': (username or 'admin').strip(),
            'password': password,
            'session_hours': session_hours,
        }
    })


# ---------------- Proxy & Proxy Pool Engine ----------------
def normalize_proxy_url(raw):
    """
    Normalize common proxy formats into a valid yt-dlp proxy URL:
      - http://user:pass@host:port, https://..., socks5://..., socks5h://...
      - ip:port                       -> http://ip:port
      - ip:port:user:pass             -> http://user:pass@ip:port
      - user:pass@ip:port             -> http://user:pass@ip:port
    """
    s = (raw or '').strip()
    if not s or s.startswith('#'):
        return None
    if '://' in s:
        u = urllib.parse.urlparse(s)
        scheme = u.scheme.lower()
        if scheme == 'socks':
            scheme = 'socks5'  # bare "socks://" alias
            s = s.replace('socks://', 'socks5://', 1)
        if scheme in ('http', 'https', 'socks4', 'socks4a', 'socks5', 'socks5h') and u.hostname and u.port:
            return s
        return None
    if '@' in s:
        cand = 'http://' + s
        u = urllib.parse.urlparse(cand)
        return cand if (u.hostname and u.port) else None
    parts = s.split(':')
    if len(parts) == 2 and parts[1].isdigit():
        return f'http://{parts[0]}:{parts[1]}'
    if len(parts) == 4 and parts[1].isdigit():
        host, port, user, pwd = parts
        return f'http://{urllib.parse.quote(user, safe="")}:{urllib.parse.quote(pwd, safe="")}@{host}:{port}'
    return None


def mask_proxy_url(proxy_url):
    """Hide proxy password before logging."""
    if not proxy_url:
        return ''
    try:
        u = urllib.parse.urlparse(proxy_url)
        if u.password:
            user = u.username or ''
            host = u.hostname or ''
            port = f':{u.port}' if u.port else ''
            return f'{u.scheme}://{user}:***@{host}{port}'
        return proxy_url
    except Exception:
        return proxy_url


def parse_proxy_list(text):
    out, seen = [], set()
    for line in (text or '').replace(',', '\n').splitlines():
        norm = normalize_proxy_url(line)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


class ProxyPool:
    """Thread-safe rotating proxy pool with failover cooldowns."""
    def __init__(self, proxy_cfg=None):
        cfg = dict(load_config()['proxy'])
        if isinstance(proxy_cfg, dict):
            cfg.update(proxy_cfg)
        self.enabled = bool(cfg.get('enabled', False))
        self.mode = (cfg.get('mode') or 'round_robin').lower()
        raw_pool = cfg.get('pool') or []
        if isinstance(raw_pool, str):
            self.pool = parse_proxy_list(raw_pool)
        else:
            self.pool = [p for p in (normalize_proxy_url(x) for x in raw_pool) if p]
        self.retries = max(1, min(10, int(cfg.get('retries_per_video') or 2)))
        self.apply_to_listing = bool(cfg.get('apply_to_listing', True))
        self._lock = threading.Lock()
        self._idx = 0
        self._cooldown = {}  # proxy_url -> unix_ts until healthy again

    def active(self):
        return self.enabled and len(self.pool) > 0

    def next_proxy(self, exclude=None):
        if not self.active():
            return None
        exclude = set(exclude or [])
        now = time.time()
        with self._lock:
            cands = [p for p in self.pool if p not in exclude and self._cooldown.get(p, 0) <= now]
            if not cands:
                cands = [p for p in self.pool if p not in exclude] or list(self.pool)
            if self.mode == 'single':
                return cands[0]
            if self.mode == 'random':
                return random.choice(cands)
            if self.mode == 'sticky_failover':
                return cands[0]
            # round_robin
            pick = cands[self._idx % len(cands)]
            self._idx += 1
            return pick

    def mark_failed(self, proxy_url, cooldown_sec=60):
        if not proxy_url:
            return
        with self._lock:
            self._cooldown[proxy_url] = time.time() + cooldown_sec


def _recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return bytes(buf)


def _socks_handshake(sock, scheme, host, port, timeout, username=None, password=None):
    """Minimal SOCKS4/SOCKS5 handshake probe. Returns the negotiated protocol name.

    Used by test_proxy_pool to verify a proxy really speaks SOCKS (not just
    accepts TCP connections). Supports RFC 1928 method negotiation and RFC 1929
    username/password authentication when credentials are present in the URL.
    """
    sock.settimeout(timeout)
    if scheme.startswith('socks4'):
        try:
            ip = socket.inet_aton(host)
        except OSError:
            ip = socket.inet_aton('127.0.0.1')  # socks4a: proxy resolves the name
        user_bytes = (username or '').encode('utf-8', errors='replace')
        sock.sendall(bytes([0x04, 0x01]) + port.to_bytes(2, 'big') + ip + user_bytes + b'\x00')
        resp = _recv_exact(sock, 8)
        if len(resp) >= 2 and resp[0] == 0x00 and resp[1] in (0x5A, 0x5B):
            return 'socks4'
        code = f'0x{resp[1]:02x}' if len(resp) >= 2 else 'empty reply'
        raise ValueError(f'SOCKS4 handshake rejected ({code})')

    has_auth = username is not None
    offered = [0x00, 0x02] if has_auth else [0x00]
    sock.sendall(bytes([0x05, len(offered), *offered]))
    resp = _recv_exact(sock, 2)
    if len(resp) < 2:
        raise ValueError('SOCKS5 empty reply')
    if resp[0] != 0x05:
        raise ValueError(f'Not a SOCKS5 proxy (version byte 0x{resp[0]:02x})')
    method = resp[1]
    if method == 0xFF:
        raise ValueError('SOCKS5: no acceptable authentication methods')
    if method not in offered:
        raise ValueError(f'SOCKS5: unsupported auth method 0x{method:02x}')
    if method == 0x02:
        u_bytes = (username or '').encode('utf-8')
        p_bytes = (password or '').encode('utf-8')
        if len(u_bytes) > 255 or len(p_bytes) > 255:
            raise ValueError('SOCKS5: username or password exceeds 255 bytes')
        sock.sendall(bytes([0x01, len(u_bytes)]) + u_bytes + bytes([len(p_bytes)]) + p_bytes)
        auth_resp = _recv_exact(sock, 2)
        if len(auth_resp) < 2 or auth_resp[0] != 0x01 or auth_resp[1] != 0x00:
            code = f'0x{auth_resp[1]:02x}' if len(auth_resp) >= 2 else 'empty reply'
            raise ValueError(f'SOCKS5 authentication failed ({code})')
    return 'socks5'


def test_proxy_pool(proxy_urls, timeout=6):
    """Concurrently test TCP reachability + latency for a list of proxies.

    SOCKS entries (socks4/4a/5/5h) additionally complete a minimal protocol
    handshake so a plain TCP listener on the port does not pass as a proxy.
    """
    if isinstance(proxy_urls, str):
        proxies = parse_proxy_list(proxy_urls)
    else:
        proxies = [p for p in (normalize_proxy_url(x) for x in (proxy_urls or [])) if p]

    def _check(p):
        u = urllib.parse.urlparse(p)
        t0 = time.time()
        scheme = (u.scheme or 'http').lower()
        username = urllib.parse.unquote(u.username) if u.username is not None else None
        password = urllib.parse.unquote(u.password) if u.password is not None else None
        try:
            with socket.create_connection((u.hostname, int(u.port)), timeout=timeout) as s:
                proto = 'http'
                if scheme.startswith('socks'):
                    proto = _socks_handshake(s, scheme, u.hostname, int(u.port), timeout,
                                             username=username, password=password)
                ms = int((time.time() - t0) * 1000)
                return {'proxy': mask_proxy_url(p), 'ok': True, 'ms': ms,
                        'protocol': proto, 'error': ''}
        except Exception as e:
            return {'proxy': mask_proxy_url(p), 'ok': False, 'ms': None,
                    'protocol': scheme, 'error': str(e)[:120]}

    results = []
    with ThreadPoolExecutor(max_workers=min(10, max(1, len(proxies)))) as ex:
        futs = [ex.submit(_check, p) for p in proxies]
        for f in futs:
            results.append(f.result())
    ok_cnt = sum(1 for r in results if r['ok'])
    return {'results': results, 'ok': ok_cnt, 'total': len(results)}


# ---------------- AI Categorization Engine (Stdlib Only) ----------------
def _extract_json_block(text):
    """Robustly parse a JSON object out of an LLM response (handles ```json fences)."""
    s = (text or '').strip()
    if s.startswith('```'):
        s = re.sub(r'^```[a-zA-Z]*\s*', '', s)
        s = re.sub(r'\s*```$', '', s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        m = re.search(r'\{[\s\S]*\}', s)
        if m:
            return json.loads(m.group(0))
        raise


def _ai_call(ai_cfg, system_prompt, user_prompt, timeout=90):
    provider = (ai_cfg.get('provider') or 'gemini').lower()
    pdef = AI_PROVIDER_DEFAULTS.get(provider, AI_PROVIDER_DEFAULTS['custom'])
    api_key = (ai_cfg.get('api_key') or '').strip()
    base_url = (ai_cfg.get('base_url') or pdef['base_url']).rstrip('/')
    model = (ai_cfg.get('model') or pdef['model']).strip()

    if not model:
        raise ValueError('AI model name is required in AI Settings.')
    if pdef['needs_key'] and not api_key:
        raise ValueError(f'API key is required for provider "{provider}". Configure it in AI Settings.')

    if provider == 'gemini':
        url = f'{base_url}/models/{urllib.parse.quote(model)}:generateContent?key={urllib.parse.quote(api_key)}'
        body = {
            'systemInstruction': {'parts': [{'text': system_prompt}]},
            'contents': [{'role': 'user', 'parts': [{'text': user_prompt}]}],
            'generationConfig': {
                'temperature': 0.2,
                'responseMimeType': 'application/json',
            },
        }
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': 'Lilith-ZIM-Studio/2.1',
        }
        req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), headers=headers, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8', errors='replace')[:400]
            raise RuntimeError(f'Gemini API HTTP {e.code}: {err_body}')
        cands = data.get('candidates') or []
        if not cands:
            raise RuntimeError('Gemini returned no candidates.')
        parts = (cands[0].get('content') or {}).get('parts') or []
        text = ''.join(p.get('text', '') for p in parts)
        return _extract_json_block(text)

    # OpenAI-compatible (OpenAI, OpenRouter, Groq, DeepSeek, Ollama, Custom)
    if not base_url:
        raise ValueError('Base URL is required for custom OpenAI-compatible provider.')
    if base_url.endswith('/chat/completions'):
        url = base_url
    else:
        url = base_url + '/chat/completions'
    body = {
        'model': model,
        'temperature': 0.2,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_prompt},
        ],
    }
    if provider in ('openai', 'groq', 'deepseek', 'openrouter'):
        body['response_format'] = {'type': 'json_object'}
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'User-Agent': 'OpenAI/Python 1.50.0',
    }
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    if provider == 'openrouter':
        headers['HTTP-Referer'] = 'http://127.0.0.1:8788'
        headers['X-Title'] = 'Lilith ZIM Studio'

    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), headers=headers, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode('utf-8', errors='replace')[:400]
        raise RuntimeError(f'{provider} API HTTP {e.code}: {err_body}')
    choices = data.get('choices') or []
    if not choices:
        raise RuntimeError(f'{provider} returned no choices.')
    text = (choices[0].get('message') or {}).get('content') or ''
    return _extract_json_block(text)


def ai_test_connection(ai_cfg):
    merged = dict(load_config()['ai'])
    if ai_cfg:
        tmp = dict(ai_cfg)
        if tmp.get('api_key') == '__KEEP__':
            tmp['api_key'] = merged.get('api_key', '')
        merged.update(tmp)
    res = _ai_call(
        merged,
        'Return a JSON object with {"status":"ok","note":"connected"}.',
        'Ping test. Reply with JSON.',
        timeout=25,
    )
    return {'ok': True, 'model': merged.get('model'), 'provider': merged.get('provider'), 'reply': res}


def ai_categorize_videos(videos, existing_categories=None, ai_cfg=None, log=None):
    """
    Categorize videos using configured AI provider based on title, channel, description, and metadata.
    Returns {categories: [...], assignments: {vid: [cat1, ...]}, categorized_count: int}.
    """
    cfg = dict(load_config()['ai'])
    if ai_cfg:
        tmp = dict(ai_cfg)
        if tmp.get('api_key') == '__KEEP__':
            tmp['api_key'] = cfg.get('api_key', '')
        cfg.update(tmp)

    mode = (cfg.get('mode') or 'discover').lower()
    custom_prompt = (cfg.get('custom_prompt') or '').strip()
    batch_size = max(10, min(80, int(cfg.get('batch_size') or 35)))
    existing = [str(c).strip() for c in (existing_categories or []) if str(c).strip()]

    if mode == 'existing' and not existing:
        mode = 'discover'

    discovered_cats = list(existing)
    assignments = {}
    total_batches = (len(videos) + batch_size - 1) // batch_size

    for b_idx in range(total_batches):
        batch = videos[b_idx * batch_size: (b_idx + 1) * batch_size]
        if log:
            log(f'✨ AI categorizing batch {b_idx + 1}/{total_batches} ({len(batch)} videos)…')

        compact = []
        for v in batch:
            item = {'id': v['id'], 'title': (v.get('title') or v['id'])[:140]}
            if v.get('channel'):
                item['channel'] = str(v['channel'])[:60]
            if v.get('desc'):
                item['desc'] = str(v['desc']).replace('\n', ' ')[:240]
            if v.get('yt_tags'):
                item['yt_tags'] = list(v['yt_tags'])[:6]
            compact.append(item)

        if mode == 'existing':
            rule_txt = (
                f'Assign 1 to 2 categories strictly from this allowed list: {json.dumps(discovered_cats)}. '
                'Do NOT invent new categories.'
            )
        elif mode == 'hybrid' and discovered_cats:
            rule_txt = (
                f'Prefer these existing categories: {json.dumps(discovered_cats)}, '
                'but you may create short, clean new category names (1–3 words) if needed. '
                'Keep total categories concise (max 10).'
            )
        else:
            if discovered_cats and b_idx > 0:
                rule_txt = (
                    f'Reuse these categories already established in earlier batches: {json.dumps(discovered_cats)}. '
                    'Only add a new category if clearly needed. Keep category names short (1–3 words).'
                )
            else:
                rule_txt = (
                    'Create 4 to 8 concise, clear category names (1–3 words each, Title Case) that organize '
                    'this video collection well, and assign 1 to 2 categories per video.'
                )

        sys_prompt = (
            'You are an expert media archivist categorizing YouTube videos for an offline archive. '
            + rule_txt + ' '
            + (f'Additional user instructions: {custom_prompt} ' if custom_prompt else '')
            + 'Respond ONLY with valid JSON matching this exact schema: '
              '{"categories": ["Cat A", "Cat B"], "assignments": {"<video_id>": ["Cat A"]}}'
        )
        usr_prompt = 'Categorize these videos:\n' + json.dumps(compact, ensure_ascii=False)

        res = _ai_call(cfg, sys_prompt, usr_prompt)
        raw_assign = res.get('assignments') or {}
        raw_cats = res.get('categories') or []

        for c in raw_cats:
            c_clean = str(c).strip()
            if c_clean and not any(x.lower() == c_clean.lower() for x in discovered_cats):
                if mode != 'existing':
                    discovered_cats.append(c_clean)

        # Normalize casing against discovered_cats
        canon = {c.lower(): c for c in discovered_cats}
        for vid, tags in raw_assign.items():
            if not isinstance(tags, list):
                tags = [tags] if tags else []
            clean_tags = []
            for t in tags:
                ts = str(t).strip()
                if not ts:
                    continue
                if ts.lower() in canon:
                    val = canon[ts.lower()]
                elif mode != 'existing':
                    canon[ts.lower()] = ts
                    discovered_cats.append(ts)
                    val = ts
                else:
                    continue
                if val not in clean_tags:
                    clean_tags.append(val)
            if clean_tags:
                assignments[str(vid)] = clean_tags

    return {
        'categories': discovered_cats,
        'assignments': assignments,
        'categorized_count': len(assignments),
    }


def _ytdlp_cookie_args():
    ck = load_config().get('cookies') or {}
    mode = (ck.get('mode') or 'none').lower()
    if mode == 'file':
        fp = (ck.get('file_path') or '').strip()
        if fp and not os.path.isabs(fp):
            fp = os.path.abspath(os.path.join(ROOT, fp))
        if not fp or not os.path.isfile(fp):
            default_ck = os.path.join(ROOT, 'cookies.txt')
            if os.path.isfile(default_ck):
                fp = default_ck
        if fp and os.path.isfile(fp):
            return ['--cookies', fp]
    elif mode == 'browser':
        br = (ck.get('browser') or '').strip().lower()
        if br in ('chrome', 'edge', 'firefox', 'brave', 'chromium', 'opera'):
            return ['--cookies-from-browser', br]
    return []


def update_ytdlp():
    """Update bundled or installed yt-dlp to keep up with YouTube signature changes."""
    if os.path.isfile(YTDLP):
        r = _run([YTDLP, '-U'], timeout=120)
        ver_r = _run([YTDLP, '--version'], timeout=15)
        ver = (ver_r.stdout or '').strip().splitlines()[0] if ver_r.returncode == 0 and ver_r.stdout else ''
        msg = ((r.stdout or '') + '\n' + (r.stderr or '')).strip()[-400:]
        return {'ok': r.returncode == 0, 'version': ver, 'output': msg}
    return {'ok': False, 'error': f'yt-dlp binary not found at {YTDLP}'}


def get_ytdlp_version():
    try:
        r = _run([YTDLP, '--version'], timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[0]
    except Exception:
        pass
    return ''


def _graceful_release_terra():
    """Politely ask local Terra server to release .zim handles before overwrite (prevents WinError 32)."""
    import ssl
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


# ---------------- YouTube & Generic Video ID / URL Helpers ----------------
_YT_ID_RE = re.compile(r'^[A-Za-z0-9_-]{11}$')
_GENERIC_ID_RE = re.compile(r'^(?:g|loc)_[a-f0-9]{10}$')


def extract_video_id(raw):
    if not raw:
        return None
    s = str(raw).strip().strip('"\'<>')
    if not s:
        return None
    if _YT_ID_RE.match(s) or _GENERIC_ID_RE.match(s):
        return s
    # Parse the actual host/path instead of searching arbitrary query text.
    try:
        parsed = urllib.parse.urlsplit(s if '://' in s else '//' + s)
        host = parsed.hostname or ''
        if parsed.scheme not in ('', 'http', 'https') or parsed.username or parsed.password:
            return None
        candidate = ''
        if host in ('youtu.be', 'www.youtu.be'):
            candidate = parsed.path.strip('/')
        elif host == 'youtube.com' or host.endswith(('.youtube.com', '.youtube-nocookie.com')) or host == 'youtube-nocookie.com':
            if parsed.path == '/watch':
                candidate = urllib.parse.parse_qs(parsed.query).get('v', [''])[0]
            else:
                m = re.fullmatch(r'/(?:shorts|embed|live|v)/([^/]+)/?', parsed.path)
                candidate = m[1] if m else ''
        if _YT_ID_RE.fullmatch(candidate):
            return candidate
    except ValueError:
        return None
    return multisite.cache_id(s)


def _parse_tags_field(val):
    if not val:
        return []
    if isinstance(val, list):
        items = [str(x).strip() for x in val]
    else:
        s = str(val).strip()
        if not s:
            return []
        if '|' in s:
            items = [x.strip() for x in s.split('|')]
        elif ';' in s:
            items = [x.strip() for x in s.split(';')]
        else:
            items = [x.strip() for x in s.split(',')]
    out, seen = [], set()
    for it in items:
        if it and it.lower() not in seen:
            seen.add(it.lower())
            out.append(it)
    return out


def _parse_duration(val):
    if val is None or val == '':
        return None
    if isinstance(val, (int, float)):
        return max(0, int(round(val)))
    s = str(val).strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    try:
        return max(0, int(round(float(s))))
    except ValueError:
        pass
    parts = s.split(':')
    if 2 <= len(parts) <= 3 and all(p.strip().isdigit() for p in parts):
        nums = [int(p.strip()) for p in parts]
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    return None


def _normalize_video_entry(item):
    if isinstance(item, str):
        raw_s = item.strip().strip('"\'<>')
        vid = extract_video_id(raw_s)
        if not vid or _GENERIC_ID_RE.fullmatch(raw_s):
            return None
        url = multisite.http_url(raw_s) or f'https://www.youtube.com/watch?v={vid}'
        return {
            'id': vid, 'url': url,
            'title': '', 'duration': None, 'channel': '', 'desc': '', 'tags': [],
        }

    if isinstance(item, dict):
        low = {str(k).strip().lower(): v for k, v in item.items() if k is not None}
        vid = None
        orig_url = ''
        for key in ('url', 'link', 'video_url', 'videourl', 'href', 'youtube_url'):
            if multisite.http_url(low.get(key)):
                orig_url = str(low[key]).strip()
                break
        for key in ('id', 'video_id', 'videoid', 'yt_id', 'url', 'link', 'video_url', 'videourl', 'href', 'youtube_url'):
            if key in low and low[key]:
                vid = extract_video_id(low[key])
                if vid:
                    if not orig_url and multisite.http_url(low[key]):
                        orig_url = str(low[key]).strip()
                    break
        if not vid:
            for v in low.values():
                if isinstance(v, str):
                    vid = extract_video_id(v)
                    if vid:
                        if not orig_url and multisite.http_url(v):
                            orig_url = v.strip()
                        break
        if not vid:
            return None

        if orig_url and not low.get('local_path'):
            if not multisite.http_url(orig_url):
                return None
            # Keep legacy cache IDs for their exact original URL.
            legacy = 'g_' + hashlib.sha1(orig_url.encode('utf-8')).hexdigest()[:10]
            source_id = extract_video_id(orig_url)
            if source_id and vid != legacy:
                vid = source_id

        title = ''
        for key in ('title', 'name', 'video_title', 'label'):
            if low.get(key):
                title = str(low[key]).strip()
                break

        dur = None
        for key in ('duration', 'dur', 'length', 'seconds', 'duration_sec'):
            if key in low and low[key] not in (None, ''):
                dur = _parse_duration(low[key])
                if dur is not None:
                    break

        channel = ''
        for key in ('channel', 'uploader', 'author', 'creator'):
            if low.get(key):
                channel = str(low[key]).strip()
                break

        desc = ''
        for key in ('desc', 'description'):
            if low.get(key):
                desc = str(low[key]).strip()[:400]
                break

        tags = []
        for key in ('tags', 'categories', 'category', 'cat', 'group', 'folder'):
            if key in low and low[key]:
                for t in _parse_tags_field(low[key]):
                    if t not in tags:
                        tags.append(t)

        if not orig_url and vid.startswith('g_'):
            return None
        url = orig_url or (f'https://www.youtube.com/watch?v={vid}' if _YT_ID_RE.fullmatch(vid) else '')
        local_path = str(low.get('local_path') or '').strip()
        rec = {
            'id': vid, 'url': url,
            'title': title, 'duration': dur, 'channel': channel, 'desc': desc, 'tags': tags,
        }
        if local_path:
            rec['local_path'] = local_path
        return rec
    return None


def parse_import_data(content_text, filename=''):
    text = (content_text or '').lstrip('\ufeff').strip()
    ext = os.path.splitext((filename or '').lower())[1]
    if not text:
        return {'videos': [], 'stats': {'imported': 0, 'duplicates': 0, 'invalid': 0}, 'chipOrder': [], 'channel': '', 'title': ''}

    raw_items, chip_order, meta_channel, meta_title = [], [], '', ''
    is_json = ext == '.json' or text.startswith('{') or text.startswith('[')
    if is_json:
        try:
            data = json.loads(text)
            if isinstance(data, list):
                raw_items = data
            elif isinstance(data, dict):
                meta_channel = str(data.get('channel') or '').strip()
                meta_title = str(data.get('title') or '').strip()
                if isinstance(data.get('chipOrder'), list):
                    chip_order = [str(c).strip() for c in data['chipOrder'] if str(c).strip()]
                for k in ('videos', 'urls', 'items', 'entries', 'data', 'links'):
                    if isinstance(data.get(k), list):
                        raw_items = data[k]
                        break
                if not raw_items and extract_video_id(data.get('url') or data.get('id')):
                    raw_items = [data]
            else:
                raise ValueError('Unsupported JSON root structure')
        except json.JSONDecodeError as e:
            if ext == '.json':
                raise ValueError(f'Invalid JSON file: {e}')
            is_json = False

    if not is_json:
        is_csv = ext in ('.csv', '.tsv')
        lines = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith('#')]
        if not is_csv and lines:
            first = lines[0]
            if '\t' in first or (',' in first and not first.startswith('http')):
                is_csv = True
        if is_csv and lines:
            sample = '\n'.join(lines[:10])
            if ext == '.tsv' or ('\t' in lines[0] and ',' not in lines[0]):
                delim = '\t'
            else:
                try:
                    delim = csv.Sniffer().sniff(sample, delimiters=',;\t').delimiter
                except Exception:
                    delim = ';' if (';' in lines[0] and ',' not in lines[0]) else ','

            rows = list(csv.reader(io.StringIO('\n'.join(lines)), delimiter=delim))
            known_headers = {
                'url', 'link', 'video_url', 'videourl', 'href', 'youtube_url',
                'id', 'video_id', 'videoid', 'yt_id', 'title', 'name', 'video_title',
                'category', 'categories', 'tags', 'tag', 'cat', 'group',
                'duration', 'dur', 'length', 'seconds', 'channel', 'uploader', 'desc', 'description',
            }
            header_cells = [c.strip().lower() for c in rows[0]] if rows else []
            has_header = any(c in known_headers for c in header_cells)
            if has_header:
                headers = [c.strip() for c in rows[0]]
                for row in rows[1:]:
                    if not any(cell.strip() for cell in row):
                        continue
                    d = {h: row[i].strip() for i, h in enumerate(headers) if h and i < len(row)}
                    raw_items.append(d)
            else:
                for row in rows:
                    cells = [c.strip() for c in row if c is not None]
                    if not any(cells):
                        continue
                    vid, vid_idx = None, -1
                    for idx, cell in enumerate(cells):
                        vid = extract_video_id(cell)
                        if vid:
                            vid_idx = idx
                            break
                    if not vid:
                        raw_items.append({'url': cells[0]})
                        continue
                    rest = [c for idx, c in enumerate(cells) if idx != vid_idx and c]
                    title, dur, tags = '', None, []
                    if len(rest) >= 2 and _parse_duration(rest[0]) is not None:
                        dur, title = _parse_duration(rest[0]), rest[1]
                        if len(rest) >= 3:
                            tags = _parse_tags_field(rest[2])
                    elif len(rest) == 1:
                        if _parse_duration(rest[0]) is not None and len(rest[0]) <= 8:
                            dur = _parse_duration(rest[0])
                        else:
                            title = rest[0]
                    elif len(rest) >= 2:
                        title = rest[0]
                        if _parse_duration(rest[1]) is not None:
                            dur = _parse_duration(rest[1])
                            if len(rest) >= 3:
                                tags = _parse_tags_field(rest[2])
                        else:
                            tags = _parse_tags_field(rest[1])
                    raw_items.append({'id': vid, 'url': cells[vid_idx] if multisite.http_url(cells[vid_idx]) else '', 'title': title, 'duration': dur, 'tags': tags})
        else:
            for ln in lines:
                raw_items.append(ln.strip())

    videos, by_id, duplicates, invalid = [], {}, 0, 0
    for item in raw_items:
        norm = _normalize_video_entry(item)
        if not norm:
            invalid += 1
            continue
        vid = norm['id']
        if vid in by_id:
            duplicates += 1
            ex = by_id[vid]
            if not ex['title'] and norm['title']:
                ex['title'] = norm['title']
            if ex['duration'] is None and norm['duration'] is not None:
                ex['duration'] = norm['duration']
            if not ex['channel'] and norm['channel']:
                ex['channel'] = norm['channel']
            if not ex['desc'] and norm['desc']:
                ex['desc'] = norm['desc']
            for t in norm['tags']:
                if t not in ex['tags']:
                    ex['tags'].append(t)
        else:
            by_id[vid] = norm
            videos.append(norm)

    seen_chips = {c.lower() for c in chip_order}
    for v in videos:
        for t in v['tags']:
            if t.lower() not in seen_chips:
                seen_chips.add(t.lower())
                chip_order.append(t)

    return {
        'videos': videos,
        'stats': {'imported': len(videos), 'duplicates': duplicates, 'invalid': invalid},
        'chipOrder': chip_order,
        'channel': meta_channel,
        'title': meta_title,
    }


# ---------------- Workspace, Templates & Listing ----------------
def _resolve_template_dir(template_id):
    tid = (template_id or 'youtube').strip().lower()
    cand = os.path.join(TEMPLATE, tid)
    if os.path.isdir(cand) and os.path.exists(os.path.join(cand, 'index.html')):
        return cand
    return TEMPLATE


def prepare_workspace(name, template_id='youtube'):
    """Create (or reuse) an isolated workspace dir with the chosen offline ZIM UI template."""
    ws = os.path.join(WORKSPACES, slugify(name))
    for sub in ('videos', 'thumbs', 'subs', 'meta', 'src'):
        os.makedirs(os.path.join(ws, sub), exist_ok=True)
    tdir = _resolve_template_dir(template_id)
    for f in ('index.html', 'app.js', 'style.css'):
        src = os.path.join(tdir, f)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(ws, f))
    return ws


def clean_workspace_videos(ws):
    """Delete cached MP4s & temp src files in workspace to free disk space (e.g. 30 GB SSD)."""
    freed = 0
    for sub in ('videos', 'src'):
        d = os.path.join(ws, sub)
        if os.path.isdir(d):
            for f in os.listdir(d):
                p = os.path.join(d, f)
                if os.path.isfile(p):
                    try:
                        freed += os.path.getsize(p)
                        os.remove(p)
                    except OSError:
                        pass
    return freed


def clean_archived_cache(ws, archived_ids, stop_event=None):
    """Remove only generated artifacts for successfully archived online media."""
    import stat
    real_root = os.path.realpath(WORKSPACES)
    real_ws = os.path.realpath(ws)
    if os.path.dirname(real_ws) != real_root or os.path.islink(ws):
        raise ValueError('Invalid cleanup workspace')
    plan = load_workspace_plan(ws)
    records = (plan or {}).get('videos') or []
    original_paths = {os.path.normcase(os.path.realpath(v['local_path']))
                      for v in records if v.get('local_path')}
    local_ids = {v['id'] for v in records if v.get('local_path')}
    ids = {v for v in archived_ids if isinstance(v,str) and
           (_YT_ID_RE.fullmatch(v) or re.fullmatch(r'g_[a-f0-9]{10}',v)) and v not in local_ids}
    result = dict(freed=0, removed=0, errors=[], cancelled=False)
    completed = set(ids)
    def remove(path):
        if stop_event is not None and stop_event.is_set():
            result['cancelled'] = True
            return False
        try:
            st = os.lstat(path)
            resolved = os.path.normcase(os.path.realpath(path))
            if not stat.S_ISREG(st.st_mode) or resolved in original_paths:
                return False
            os.remove(path)
            result['freed'] += st.st_size
            result['removed'] += 1
            return True
        except FileNotFoundError:
            return True
        except OSError as exc:
            result['errors'].append(os.path.basename(path)+': '+type(exc).__name__)
            return False
    if not ids:
        return result
    for subdir in ('videos','src','meta','subs','thumbs','v','comments'):
        directory = os.path.join(real_ws,subdir)
        if not os.path.isdir(directory):
            continue
        if os.path.realpath(directory) != directory:
            result['errors'].append(subdir+': unsafe folder skipped')
            completed.clear()
            continue
        for filename in os.listdir(directory):
            vid = filename.split('.',1)[0]
            if vid in ids and not remove(os.path.join(directory,filename)):
                completed.discard(vid)
    # Generated archive manifests contain duplicated metadata. Rebuild them on next package.
    if completed and not result['cancelled']:
        for filename in ('manifest.json','data.js'):
            remove(os.path.join(real_ws,filename))
        if plan:
            remaining = [v for v in records if v.get('id') not in completed]
            plan_file = os.path.join(real_ws,'categories.json')
            if remaining:
                # Atomic rewrite of generated plan, preserving only still-cached/unarchived selections.
                import tempfile
                with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=real_ws,delete=False) as fh:
                    staged = fh.name
                    plan['videos'] = remaining
                    json.dump(plan,fh,ensure_ascii=False,indent=2)
                try:
                    if os.path.islink(plan_file) or os.path.normcase(os.path.realpath(plan_file)) in original_paths:
                        raise OSError('Unsafe plan')
                    os.replace(staged,plan_file)
                finally:
                    if os.path.isfile(staged): os.remove(staged)
            else:
                remove(plan_file)
    return result


def _yt_playlist_id(url):
    """Return the YouTube `list=` playlist ID from a YouTube URL, or ''."""
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return ''
    host = (parsed.hostname or '').lower()
    if not (host in ('youtube.com', 'youtu.be', 'www.youtu.be', 'youtube-nocookie.com')
            or host.endswith(('.youtube.com', '.youtube-nocookie.com'))):
        return ''
    lid = (urllib.parse.parse_qs(parsed.query).get('list') or [''])[0].strip()
    return lid if re.fullmatch(r'[A-Za-z0-9_-]{2,128}', lid) else ''


def _channel_sources(url, mode):
    if mode not in ('auto','videos','shorts','both'):
        raise ValueError('Invalid channel tab')
    if re.match(r'^(?:(?:www|m|music)\.)?youtube\.com/|^youtu\.be/', url, re.I):
        url = 'https://' + url
    if re.fullmatch(r'UC[\w-]{22}',url,re.ASCII):
        url='https://www.youtube.com/channel/'+url
    if re.fullmatch(r'(?:PL|UU|LL|FL|OLAK5uy_|RDCLAK5uy_)[\w-]{10,120}',url,re.ASCII):
        url='https://www.youtube.com/playlist?list='+url
    if url.startswith('@'):
        url = 'https://www.youtube.com/' + url
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ('https','http') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Enter an HTTP(S) video, playlist or channel URL')
    host = parsed.hostname.lower()
    yt = host in ('youtube.com','youtu.be','www.youtu.be','youtube-nocookie.com') or host.endswith(('.youtube.com','.youtube-nocookie.com'))
    match = re.fullmatch(r'/(@[^/]+|(?:channel|user|c)/[^/]+)(?:/(videos|shorts|featured|streams|playlists|about|community))?/?', parsed.path)
    if yt and match and 'youtu.be' != host:
        tab = match[2] if mode == 'auto' else mode
        tabs = [tab] if tab in ('videos','shorts','streams') else ['videos','shorts']
        return True, [(t, 'https://www.youtube.com/'+match[1]+'/'+t) for t in tabs]
    return yt, [('playlist',url)]


class _Deadline:
    def __init__(self, stop, seconds):
        self.stop = stop
        self.until = time.monotonic()+seconds

    def is_set(self):
        return time.monotonic() >= self.until or bool(self.stop and self.stop.is_set())


def _lookup_channel_handle(handle, deadline, proxy):
    """Use only an exact uploader handle match. Never trust result ranking."""
    found=set()
    def check(line):
        try:
            item=json.loads(line)
        except ValueError:
            return
        if not isinstance(item,dict): return
        cid=str(item.get('channel_id') or '')
        if (str(item.get('uploader_id') or '').casefold()==handle.casefold()
                and re.fullmatch(r'UC[\w-]{22}',cid,re.ASCII)):
            found.add(cid)
    cmd=[YTDLP,'--ignore-config','--flat-playlist','--skip-download','--no-warnings',
         '--socket-timeout','10','--extractor-retries','0','--print','%(.{channel_id,uploader_id})j',
         *_ytdlp_cookie_args()]
    if proxy: cmd+=['--proxy',proxy]
    _run_cancellable(cmd+['--','ytsearch10:'+handle],stop_event=deadline,line_cb=check)
    return next(iter(found)) if len(found)==1 else None


def list_videos(url, proxy_pool=None, mode='auto', page=1, limit=50, stop_event=None, progress=None, source_plugin='auto', scope='page', since='', from_video=False, playlist_all=False):
    """List a page or stream a bounded channel tab/playlist. Never turn a channel/playlist into a playable item."""
    url = (url or '').strip()
    page, limit = int(page), int(limit)
    if not 1 <= limit <= 100 or not 1 <= page <= 100 or len(url)>2048:
        raise ValueError('Use 1–100 items per tab and page 1–100')
    if source_plugin not in ('auto', 'youtube', multisite.ID):
        raise ValueError('Unknown source plugin')
    yt, sources = _channel_sources(url,mode if source_plugin != multisite.ID else 'auto')
    if source_plugin == 'youtube' and not yt:
        raise ValueError('Select Multi-site (experimental) for non-YouTube URLs')
    if source_plugin == multisite.ID and yt:
        raise ValueError('Select the YouTube source for YouTube URLs')
    if not multisite.http_url(sources[0][1]):
        raise ValueError('Enter a valid HTTP(S) media URL')
    if playlist_all:
        if not yt or not _yt_playlist_id(sources[0][1]):
            raise ValueError('Paste a YouTube playlist URL (containing list=...) to capture all playlist videos.')
        scope = 'all'
        from_video = False
        sources = [('playlist', sources[0][1])]
    if scope not in ('page','all','since'):
        raise ValueError('Invalid fetch range')
    if from_video:
        vid=extract_video_id(url)
        if not yt or not vid or not _YT_ID_RE.fullmatch(vid):
            raise ValueError('Paste a public YouTube video or Short link to find its channel.')
        if progress: progress('Channel',0,0,[])
        try:
            rc,out=_run_cancellable([YTDLP,'--ignore-config','--no-playlist','--skip-download',
                '--ignore-no-formats-error','--socket-timeout','12','--no-warnings',
                '--print','%(channel_id)s',*_ytdlp_cookie_args(),'--','https://www.youtube.com/watch?v='+vid],
                stop_event=_Deadline(stop_event,60))
        except BuildCancelled:
            if stop_event and stop_event.is_set(): raise
            raise ValueError('Channel lookup timed out.')
        cid=next((line for line in out.splitlines() if re.fullmatch(r'UC[\w-]{22}',line,re.ASCII)),None)
        if rc or not cid: raise ValueError('Could not find the channel. Try another public video link.')
        _,sources=_channel_sources(cid,mode)
    bulk=scope!='page'
    if bulk and (not yt or any(
            not (tab in ('videos','shorts','streams') or (tab=='playlist' and _yt_playlist_id(target)))
            for tab,target in sources)):
        raise ValueError('Choose a YouTube channel, playlist, or enable Channel from video link.')
    if scope=='since':
        try:
            cutoff=datetime.date.fromisoformat(since).strftime('%Y%m%d')
        except (TypeError,ValueError):
            raise ValueError('Choose a valid start date.')
    pool = proxy_pool if isinstance(proxy_pool, ProxyPool) else ProxyPool()
    start = (page-1)*limit+1
    if bulk:
        start,limit=1,10000
    fields = '%(.{id,title,upload_date,duration,channel,uploader,playlist_title,playlist_channel,playlist_uploader,webpage_url,url,ie_key,extractor_key,_type,availability,description,is_live,live_status,has_drm})j'
    seen, videos, warnings = set(), [], []
    counts={}
    resolved_channel=None
    playlist_title=''
    for tab, target in sources:
        if resolved_channel:
            target=f'https://www.youtube.com/channel/{resolved_channel}/{tab}'
        scanned=unknown=0
        before = len(videos)
        def report():
            if progress:
                progress(tab,len(videos)-before,0 if bulk else limit,[v['title'] for v in videos[before:before+4]])
        report()
        def consume(line):
            nonlocal scanned, unknown, playlist_title
            if not line.startswith('{'):
                return
            try:
                e = json.loads(line)
            except ValueError:
                return
            scanned+=1
            if (bulk and scanned>limit) or len(videos)-before>=limit: return
            if not isinstance(e,dict) or e.get('_type') in ('playlist','multi_video') or e.get('availability') in ('private','premium_only','subscriber_only','needs_auth'):
                return
            date=str(e.get('upload_date') or '')
            if scope=='since':
                if not re.fullmatch('[0-9]{8}',date):
                    unknown+=1
                    return
                if date<cutoff: return
            if bulk and (e.get('is_live') or e.get('live_status') in ('is_live','is_upcoming')):return
            vid = str(e.get('id') or '')
            link = str(e.get('webpage_url') or e.get('url') or '')
            if yt:
                if not _YT_ID_RE.fullmatch(vid) or 'tab' in str(e.get('ie_key')).lower():
                    return
                link = 'https://www.youtube.com/watch?v='+vid
            else:
                resolved = multisite.item_source(e)
                if not resolved:
                    return
                vid, link = resolved
                vid = extract_video_id(link) or vid
            if vid in seen:
                return
            seen.add(vid)
            if tab=='playlist' and not playlist_title and e.get('playlist_title'):
                playlist_title = str(e.get('playlist_title'))[:200]
            name = e.get('channel') or e.get('uploader') or e.get('playlist_channel') or e.get('playlist_uploader') or ''
            videos.append(dict(id=vid,url=link,source_tab=tab,upload_date=date,title=str(e.get('title') or vid)[:512],
                               channel=str(name)[:200],duration=_parse_duration(e.get('duration')),
                               desc=str(e.get('description') or '')[:300],tags=[]))
            report()
        is_yt_playlist = yt and tab=='playlist' and bool(_yt_playlist_id(target))
        cmd = [YTDLP,'--ignore-config',*(([] if scope=='since' else ['--flat-playlist']) if yt else multisite.LIST_ARGS),'--lazy-playlist','--skip-download',
               '--no-warnings','--socket-timeout','12','--retries','1','--extractor-retries','1',
               '--playlist-items',f'{start}:{start+limit-1+int(bulk)}','--print',fields,*_ytdlp_cookie_args()]
        if scope=='since':
            cmd += ['--dateafter',cutoff]
            if not is_yt_playlist:
                cmd += ['--break-on-reject']
        if yt:
            cmd += ['--ignore-no-formats-error']
            if is_yt_playlist:
                cmd += ['--yes-playlist']
            elif tab=='playlist' and _YT_ID_RE.fullmatch(extract_video_id(target) or ''):
                cmd += ['--no-playlist']
        proxy = pool.next_proxy() if pool.active() and pool.apply_to_listing else None
        deadline = _Deadline(stop_event,7200 if scope=='since' else 1800 if bulk else 75)
        for attempt in range(3):
            try:
                rc, tail = _run_cancellable(cmd+(['--proxy',proxy] if proxy else [])+['--',target],
                                             stop_event=deadline,line_cb=consume)
                if (rc and yt and not resolved_channel and len(videos)==before
                        and 'failed to resolve url' in tail.lower()
                        and target.startswith('https://www.youtube.com/@')):
                    handle=urllib.parse.unquote(urllib.parse.urlsplit(target).path.split('/')[1])
                    resolved_channel=_lookup_channel_handle(handle,deadline,proxy)
                    if resolved_channel:
                        target=f'https://www.youtube.com/channel/{resolved_channel}/{tab}'
                        continue
            except BuildCancelled:
                if stop_event and stop_event.is_set():
                    raise
                warnings.append(tab+': timed out')
                break
            if not rc or (scope=='since' and rc==101):
                break
            if yt and attempt==0 and proxy and len(videos)==before and len(pool.pool)>1:
                pool.mark_failed(proxy)
                proxy=pool.next_proxy(exclude={proxy})
                if proxy:
                    continue
            errors=[s for s in tail.splitlines() if s.startswith('ERROR:')]
            if yt and 'failed to resolve url' in tail.lower():
                warnings.append(tab+': YouTube could not resolve this channel. Check the handle or use Channel from video link with a public video by the creator.')
                break
            warnings.append(tab+': '+(errors[-1][:200] if errors and not proxy else 'Could not read this tab'))
            break
        counts[tab]=len(videos)-before
        if bulk and scanned>limit: warnings.append(tab+': partial list, reached the 10,000 item safety limit.')
        if unknown: warnings.append(f'{tab}: skipped {unknown} entries without upload dates.')
    if not videos:
        raise ValueError('; '.join(warnings) or ('No uploads found on or after this date.' if scope=='since' else '') or ('No video entries on this page. Check the URL, tab and page number.' if yt else 'No eligible media entries found. The site may be unsupported, the media unavailable/live/DRM-protected, or the page empty.'))
    return dict(tab_counts=counts,channel=videos[0]['channel'],playlist_title=playlist_title,count=len(videos),videos=videos,warnings=warnings,source_plugin='youtube' if yt else multisite.ID)


# Estimates use metadata only, a sentinel item beyond the chosen cap, and no media downloads.
_ESTIMATE_RATES = {'audio':(0.08,0.192),'360p':(0.35,1.2),'480p':(0.6,2.0),
                   '720p':(1.0,4.0),'1080p':(1.8,8.0),'1440p':(3,12),'2160p':(6,25)}

def estimate_youtube_library(url, mode='auto', cap=100, quality='720p', stop_event=None, progress=None):
    cap=int(cap)
    if cap not in (100,250,500,1000) or len(url)>2048:
        raise ValueError('Select a scan limit of 100, 250, 500 or 1000 per tab')
    yt,sources=_channel_sources(url.strip(),mode)
    if not yt or not multisite.http_url(sources[0][1]):
        raise ValueError('Library estimate supports YouTube channel, playlist or video URLs')
    tabs=[]; seen={}; warnings=[]
    # Shared wall clock cap across all tabs.
    deadline=_Deadline(stop_event,90)
    for tab,target in sources:
        if deadline.is_set():
            if stop_event and stop_event.is_set(): raise BuildCancelled('Cancelled')
            warnings.append(tab+': estimate deadline reached')
            tabs.append(dict(tab=tab,count=0,complete=False,reported_total=None,known_durations=0,seconds=0))
            continue
        ids={}; received=0; counts=[]; finished=False
        def consume(line):
            nonlocal received
            if not line.startswith('{'):return
            try:e=json.loads(line)
            except ValueError:return
            if not isinstance(e,dict):return
            received+=1
            if received>cap:return
            vid=str(e.get('id') or '')
            if not _YT_ID_RE.fullmatch(vid) or 'tab' in str(e.get('ie_key','')).lower() or e.get('_type') in ('playlist','multi_video'):return
            if e.get('availability') in ('private','premium_only','subscriber_only','needs_auth'):return
            if e.get('is_live') or e.get('live_status') in ('is_live','is_upcoming'):return
            duration=_parse_duration(e.get('duration'))
            ids.setdefault(vid,duration if duration and duration>0 else None)
            seen.setdefault(vid,ids[vid])
            n=e.get('playlist_count')
            if isinstance(n,int) and n>=0: counts.append(n)
            if progress:progress(tab,len(seen),cap*len(sources),[])
        cmd=[YTDLP,'--ignore-config','--flat-playlist','--lazy-playlist','--skip-download',
             '--no-warnings','--socket-timeout','10','--retries','0','--extractor-retries','0',
             '--playlist-items',f'1:{cap+1}','--ignore-no-formats-error',
             '--print','%(.{id,duration,playlist_count,ie_key,_type,availability,is_live,live_status})j',*_ytdlp_cookie_args()]
        if tab=='playlist' and _yt_playlist_id(target):cmd+=['--yes-playlist']
        elif tab=='playlist' and _YT_ID_RE.fullmatch(extract_video_id(target) or ''):cmd+=['--no-playlist']
        try:
            rc,_=_run_cancellable(cmd+['--',target],stop_event=deadline,line_cb=consume)
            finished=(rc==0 and received<=cap)
            if rc:warnings.append(tab+': provider did not finish the scan')
        except BuildCancelled:
            if stop_event and stop_event.is_set():raise
            warnings.append(tab+': estimate deadline reached')
        # playlist_count is optional and may represent all entries including unavailable media.
        reported=max(counts) if counts and max(counts)>=len(ids) else None
        durations=[v for v in ids.values() if v]
        tabs.append(dict(tab=tab,count=len(ids),complete=finished,reported_total=reported,
                         known_durations=len(durations),seconds=sum(durations)))
    observed=len(seen); known=[v for v in seen.values() if v]; seconds=sum(known)
    complete=all(t['complete'] for t in tabs)
    declared=(sum(t['count'] if t['complete'] else t['reported_total'] for t in tabs)
              if all(t['complete'] or t['reported_total'] is not None for t in tabs) else None)
    total=observed if complete else declared
    # Do not extrapolate from sparse missing duration metadata.
    projected_seconds=(seconds/len(known)*total if total is not None and known
                       and len(known)>=max(1,observed/2) else None)
    rates=_ESTIMATE_RATES.get(quality,_ESTIMATE_RATES['720p'])
    scope='whole estimated library' if projected_seconds is not None else 'known sampled durations only'
    period=projected_seconds if projected_seconds is not None else seconds
    size=[round(period*rate*1e6/8) for rate in rates] if period else None
    return dict(tabs=tabs,observed=observed,complete=complete,provider_total=declared if not complete else None,
                known_durations=len(known),known_seconds=seconds,projected_seconds=projected_seconds,
                size_bytes=size,size_scope=scope,quality=quality,cap=cap,warnings=warnings,
                suggested_page_size=10 if observed<=10 else 25 if observed<=25 else 50,size_note='Approximate encoded media only; source formats, overhead and temporary files vary.')


LOCAL_MEDIA_EXTS = {'.mp4', '.webm', '.mkv', '.mov', '.avi', '.m4v', '.mp3', '.m4a', '.opus', '.ogg', '.wav'}


def scan_local_media_folder(folder_path):
    """Scan a local folder of videos/audio files to package directly into an offline ZIM."""
    if not (folder_path or '').strip():
        raise ValueError('Select a local media folder')
    ap = os.path.abspath(folder_path.strip())
    if not ap or not os.path.isdir(ap):
        raise ValueError(f'Folder does not exist: {ap}')
    vids, chips = [], []
    for root, dirs, fnames in os.walk(ap):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        rel_dir = os.path.relpath(root, ap)
        cat = '' if rel_dir == '.' else rel_dir.split(os.sep)[0].replace('_', ' ').title()
        if cat and cat not in chips:
            chips.append(cat)
        for fn in sorted(fnames):
            ext = os.path.splitext(fn.lower())[1]
            if ext not in LOCAL_MEDIA_EXTS:
                continue
            full = os.path.join(root, fn)
            vid = 'loc_' + hashlib.sha1(full.encode('utf-8')).hexdigest()[:10]
            title = os.path.splitext(fn)[0].replace('_', ' ').replace('-', ' ').strip()
            vids.append({
                'id': vid,
                'url': '',
                'local_path': full,
                'title': title,
                'duration': None,
                'channel': os.path.basename(ap),
                'desc': '',
                'tags': [cat] if cat else [],
            })
    return {'channel': os.path.basename(ap), 'count': len(vids), 'videos': vids, 'chipOrder': chips}


def fetch_missing_metadata(ids, max_workers=4, proxy_pool=None):
    """Resolve title, duration, channel, description snippet, and YouTube tags via yt-dlp."""
    pool = proxy_pool if isinstance(proxy_pool, ProxyPool) else ProxyPool()
    ck_args = _ytdlp_cookie_args()

    def _one(vid):
        if not isinstance(vid, str) or (not _YT_ID_RE.fullmatch(vid) and not multisite.http_url(vid)):
            return vid, None
        proxy = pool.next_proxy() if (pool.active() and pool.apply_to_listing) else None
        cmd = [YTDLP, '--ignore-config','--print','%(.{title,duration,channel,uploader,description,tags})j',
               '--skip-download','--no-playlist','--playlist-end','1','--ignore-no-formats-error',
               '--socket-timeout','12','--retries','1','--extractor-retries','1','--no-warnings',*ck_args]
        if proxy:
            cmd += ['--proxy', proxy]
        target_u = multisite.http_url(vid) or f'https://www.youtube.com/watch?v={vid}'
        if not _channel_sources(target_u, 'auto')[0]:
            cmd.remove('--ignore-no-formats-error')
            cmd.extend(['--match-filter', '!is_live & !has_drm'])
        cmd.extend(['--',target_u])
        try:
            r = _run(cmd,timeout=45)
        except (subprocess.TimeoutExpired,OSError):
            return vid,None
        if r.returncode != 0 or not r.stdout.strip():
            if proxy:
                pool.mark_failed(proxy)
            return vid, None
        try:
            d = json.loads(r.stdout.lstrip('\ufeff').splitlines()[0])
            return vid, {
                'id': vid,
                'title': (d.get('title') or '').strip(),
                'duration': _parse_duration(d.get('duration')),
                'channel': (d.get('channel') or d.get('uploader') or '').strip(),
                'desc': (d.get('description') or '').strip()[:350],
                'yt_tags': (d.get('tags') or [])[:8],
            }
        except Exception:
            return vid, None

    results, failed = {}, []
    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, 6))) as ex:
        futs = [ex.submit(_one, vid) for vid in ids]
        for fut in as_completed(futs):
            vid, info = fut.result()
            if info:
                results[vid] = info
            else:
                failed.append(vid)
    return {'resolved': results, 'failed': failed}


# ---------------- Download + Smart Remux / Fast Encode ----------------
_YTDLP_PCT_RE = re.compile(
    r'\[download\]\s+(\d+(?:\.\d+)?)%(?:\s+of\s+~?\s*([^\s]+))?(?:\s+at\s+([^\s]+))?(?:\s+ETA\s+([^\s]+))?'
)


_FFMPEG_PROG_PREFIXES = (
    'frame=', 'fps=', 'stream_', 'bitrate=', 'total_size=',
    'out_time_us=', 'out_time_ms=', 'out_time=',
    'dup_frames=', 'drop_frames=', 'speed=', 'progress=',
)


def _clean_ffmpeg_err(tail, rc=None):
    """Strip -progress pipe:1 key=value noise so real FFmpeg error lines are preserved."""
    lines = [
        ln.strip() for ln in (tail or '').splitlines()
        if ln.strip() and not ln.strip().startswith(_FFMPEG_PROG_PREFIXES)
    ]
    cleaned = '\n'.join(lines).strip()
    if cleaned:
        return cleaned[-450:]
    raw = (tail or '').strip()
    if raw:
        return raw[-300:]
    return f'exit code {rc}' if rc is not None else 'unknown error'


def _find_downloaded_src(ws, vid, target_ext):
    """Pick the completed media file in ws/src for vid, ignoring partial/temp artifacts."""
    exact = os.path.join(ws, 'src', vid + target_ext)
    if os.path.isfile(exact) and os.path.getsize(exact) > 0:
        return exact
    cands = []
    for p in glob.glob(os.path.join(ws, 'src', vid + '.*')):
        base = os.path.basename(p).lower()
        if base.startswith('.pending-') or base.endswith(('.part', '.ytdl', '.info.json')):
            continue
        if '.temp.' in base:
            continue
        if os.path.splitext(p)[1].lower() in LOCAL_MEDIA_EXTS and os.path.isfile(p):
            try:
                sz = os.path.getsize(p)
            except OSError:
                sz = 0
            if sz > 0:
                cands.append((sz, p))
    if cands:
        cands.sort(reverse=True)
        return cands[0][1]
    return exact


def _is_mp4_h264_aac(info_dict, src_path):
    """Check yt-dlp info.json to see if stream is already browser/Kiwix-safe H.264 + AAC MP4."""
    if not src_path.lower().endswith('.mp4') or not isinstance(info_dict, dict):
        return False
    vc = str(info_dict.get('vcodec') or '').lower()
    ac = str(info_dict.get('acodec') or '').lower()
    v_ok = vc.startswith(('avc1', 'h264'))
    a_ok = (not ac) or ac == 'none' or ac.startswith(('mp4a', 'aac'))
    return v_ok and a_ok


def _archive_extras(vid, ws, url, proxy, captions, languages, comments, stop, log, metadata=False):
    """Optional requests never prevent a completed video from being packaged."""
    base = [YTDLP, '--ignore-config', '--skip-download', '--no-warnings', '--no-playlist',
            '--socket-timeout','12','--retries','1','--extractor-retries','1',
            '--ignore-no-formats-error', *_ytdlp_cookie_args()]
    if proxy:
        base += ['--proxy',proxy]
    def request(args, label, callback=None):
        try:
            rc,_ = _run_cancellable(base+args+['--',url],stop_event=_Deadline(stop,90),line_cb=callback)
            if not rc:
                return True
        except BuildCancelled:
            if stop and stop.is_set():
                raise
        except (OSError,ValueError):
            pass
        log(f'{vid}: {label} unavailable or timed out')
        return False

    if metadata:
        meta_path = os.path.join(ws,'meta',vid+'.json')
        try:
            with open(meta_path,encoding='utf8') as f:
                meta=json.load(f)
        except (OSError,ValueError):
            meta={}
        if 'description' not in meta:
            def update(line):
                if line.startswith('{'):
                    meta.update(json.loads(line))
            fields='%(.{id,title,duration,uploader,upload_date,description,view_count,tags})j'
            if request(['--print',fields],'metadata',update) and meta:
                with open(meta_path,'w',encoding='utf8') as f:
                    json.dump(meta,f,ensure_ascii=False)
    if captions and languages.strip():
        import tempfile
        folder=os.path.join(ws,'subs')
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            ok_subs = request([*_ytdlp_ffmpeg_args(),'--write-subs','--write-auto-subs',
                               '--sub-langs',languages.strip(),'--convert-subs','vtt',
                               '-o',os.path.join(tmp,vid+'.%(ext)s')],'captions')
            tracks=[f for f in os.listdir(tmp) if f.startswith(vid+'.') and f.endswith('.vtt')]
            for old in glob.glob(os.path.join(folder,vid+'.*.vtt')):
                os.remove(old)
            for name in tracks:
                os.replace(os.path.join(tmp,name),os.path.join(folder,name))
            if tracks and not ok_subs:
                log(f'{vid}: saved {len(tracks)} subtitle track(s) (other languages unavailable)')
            elif not tracks:
                log(f'{vid}: no matching subtitles')
    if comments and _YT_ID_RE.fullmatch(vid) and _channel_sources(url, 'auto')[0] and extract_video_id(url)==vid:
        items=[]
        def collect(line):
            if not line.startswith('{'):
                return
            for c in (json.loads(line).get('comments') or [])[:100]:
                if not isinstance(c,dict) or c.get('parent') not in (None,'root') or not c.get('text'):
                    continue
                items.append({'author':str(c.get('author') or '')[:120],'text':str(c['text'])[:2000]})
        request(['--write-comments','--extractor-args','youtube:comment_sort=top;max_comments=100,100,0,0,1',
                 '--print','%(.{comments})j'],'comments',collect)
        with open(os.path.join(ws,'meta',vid+'.comments.json'),'w',encoding='utf8') as f:
            json.dump(items[:100],f,ensure_ascii=False)
        log(f'{vid}: {min(100,len(items))} top-level comments')


def fetch_video(vid, ws, title='', subs_enabled=False, subs_langs='en.*,id.*',
                crf=DEF_CRF, preset=DEF_PRESET, maxh=DEF_MAXH, fps=DEF_FPS, audio=DEF_AUDIO,
                speed_mode='smart_copy', threads=0, proxy_pool=None,
                duration_hint=None, source_url='', local_path='', audio_only=False,
                log=print, progress_cb=None, stop_event=None, comments=False, metadata=False,
                source_checks=None):
    """
    Download (or import local media) + remux/encode one video/audio into ws/videos/<id>.mp4|.m4a (+meta+subs).
    Supports cookies, generic yt-dlp URLs, audio-only mode, local folders, and rotating proxy failover.
    """
    if stop_event and stop_event.is_set():
        raise BuildCancelled('Build cancelled by user')

    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,160}', vid):
        raise ValueError('Invalid media identifier')
    if local_path and not os.path.isfile(local_path):
        raise FileNotFoundError('Missing local media: ' + local_path)
    media_url = (source_url or '').strip()
    if not local_path:
        if not media_url and _YT_ID_RE.fullmatch(vid):
            media_url = f'https://www.youtube.com/watch?v={vid}'
        if not multisite.http_url(media_url):
            raise ValueError('Original HTTP(S) media URL required')
        is_youtube = _channel_sources(media_url, 'auto')[0]
    else:
        is_youtube = False
    is_audio_only = bool(audio_only) or (int(maxh or 0) == 0)
    target_ext = '.m4a' if is_audio_only else '.mp4'
    target = os.path.join(ws, 'videos', vid + target_ext)
    if not local_path and os.path.exists(target) and os.path.getsize(target) > 2000:
        if subs_enabled or comments or metadata:
            pool = proxy_pool if isinstance(proxy_pool, ProxyPool) else ProxyPool()
            _archive_extras(vid,ws,media_url,
                            pool.next_proxy() if pool.active() else None,subs_enabled,subs_langs,comments,stop_event,log,metadata)
        if progress_cb:
            progress_cb('cached', 100.0, 'already cached')
        return {'id': vid, 'size': os.path.getsize(target), 'skipped': True}

    final_target = target
    if local_path and (os.path.normcase(os.path.realpath(local_path)) == os.path.normcase(os.path.realpath(final_target))
                       or os.path.normcase(os.path.realpath(local_path)).startswith(os.path.normcase(os.path.realpath(os.path.join(ws,'src'))) + os.sep)):
        raise ValueError('Use an input outside the output workspace')
    target = os.path.join(ws, 'src', '.pending-' + secrets.token_hex(8) + target_ext)
    label = (title or vid)[:56]
    ck_args = _ytdlp_cookie_args()

    # Local media file ingestion (zero network!)
    if local_path and os.path.isfile(local_path):
        from hub.zim_project import FileChecks

        def check_input():
            if stop_event and stop_event.is_set():
                raise BuildCancelled('Cancelled while checking local media')

        source_checks = source_checks or FileChecks()
        input_digest = source_checks.digest(local_path, check_input)
        src = local_path
        info_dict = {'id': vid, 'title': title or os.path.splitext(os.path.basename(local_path))[0]}
        dur_sec = duration_hint or 0
        active_proxy = None
        log(f'📂 Importing local media {os.path.basename(local_path)} — {label}')
        subs_enabled = False
    else:
        if is_audio_only:
            fmt = 'ba[ext=m4a][protocol=https]/ba[ext=m4a]/ba/b'
        elif speed_mode == 'smart_copy':
            fmt = (
                f'bv*[height<={maxh}][vcodec^=avc1][protocol=https]+ba[ext=m4a][protocol=https]/'
                f'bv*[height<={maxh}][vcodec^=avc1]+ba[ext=m4a]/'
                f'b[height<={maxh}][ext=mp4]/'
                f'bv*[height<={maxh}]+ba/b[height<={maxh}]/b'
            )
        else:
            fmt = f'bv*[height<={maxh}][protocol=https]+ba[protocol=https]/bv*[height<={maxh}]+ba/b[height<={maxh}]/b'

        def _on_dl_line(line):
            m = _YTDLP_PCT_RE.search(line)
            if m and progress_cb:
                pct = float(m.group(1))
                size_s, spd_s, eta_s = m.group(2) or '', m.group(3) or '', m.group(4) or ''
                parts = [f'{pct:.0f}%']
                if spd_s and spd_s != 'Unknown':
                    parts.append(spd_s)
                if size_s:
                    parts.append(size_s)
                if eta_s and eta_s != 'Unknown':
                    parts.append(f'ETA {eta_s}')
                progress_cb('download', min(100.0, pct), ' · '.join(parts))

        def _clear_vid_src():
            for p in glob.glob(os.path.join(ws, 'src', vid + '.*')):
                try:
                    os.remove(p)
                except OSError:
                    pass

        def _build_dl_cmd(fmt_str, proxy_url, extra_args=()):
            cmd = [
                YTDLP, *extra_args, *([] if is_youtube else multisite.DOWNLOAD_ARGS),
                *_ytdlp_ffmpeg_args(), *ck_args,
                '-f', fmt_str,
                '--no-playlist', '--no-warnings', '--newline', '--progress', '--no-write-comments',
                '--retries', '4', '--fragment-retries', '8',
                '--write-info-json',
            ]
            if not is_audio_only:
                cmd += ['--merge-output-format', 'mp4']
            if proxy_url:
                cmd += ['--proxy', proxy_url]
            cmd += [
                '-o', os.path.join(ws, 'src', f'{vid}.%(ext)s'),
                '--', media_url,
            ]
            return cmd

        def _read_info_json():
            info_path = os.path.join(ws, 'src', vid + '.info.json')
            d_sec = duration_hint or 0
            i_dict = None
            if os.path.exists(info_path):
                try:
                    with open(info_path, encoding='utf-8') as info_file:
                        i_dict = json.load(info_file)
                    if i_dict.get('duration'):
                        d_sec = float(i_dict['duration'])
                except Exception:
                    i_dict = None
            return i_dict, d_sec

        pool = proxy_pool if isinstance(proxy_pool, ProxyPool) else None
        max_attempts = min(pool.retries, max(1, len(pool.pool))) if (is_youtube and pool and pool.active()) else 1
        tried_proxies = set()
        active_proxy = None
        src = os.path.join(ws, 'src', vid + target_ext)
        last_err = ''
        q_tag = 'audio-only' if is_audio_only else f'{maxh}p'

        for attempt in range(1, max_attempts + 1):
            _clear_vid_src()
            active_proxy = pool.next_proxy(exclude=tried_proxies) if (pool and pool.active()) else None
            if active_proxy:
                tried_proxies.add(active_proxy)
                log(f'↓ Downloading {vid} ({q_tag}) via proxy {mask_proxy_url(active_proxy)} — {label}')
            else:
                log(f'↓ Downloading {vid} ({q_tag}) — {label}')
            if progress_cb:
                progress_cb('download', 0.0, 'starting download…' + (f' (proxy #{attempt})' if active_proxy else ''))

            dl_cmd = _build_dl_cmd(fmt, active_proxy)
            rc, tail = _run_cancellable(dl_cmd, stop_event=stop_event, line_cb=_on_dl_line)
            src = _find_downloaded_src(ws, vid, target_ext)

            if rc == 0 and os.path.isfile(src) and os.path.getsize(src) > 0:
                break

            # Automatic 403 Forbidden fallback: retry once with alternate YouTube player clients
            if is_youtube and ('403' in tail or 'Forbidden' in tail):
                log(f'↻ HTTP 403 on {vid} — retrying with alternate YouTube player clients (android_vr/tv/web_safari)…')
                _clear_vid_src()
                fb_cmd = _build_dl_cmd(fmt, active_proxy, extra_args=('--extractor-args', 'youtube:player_client=android_vr,tv,web_safari'))
                rc, tail = _run_cancellable(fb_cmd, stop_event=stop_event, line_cb=_on_dl_line)
                src = _find_downloaded_src(ws, vid, target_ext)
                if rc == 0 and os.path.isfile(src) and os.path.getsize(src) > 0:
                    break

            last_err = tail[-300:] or f'exit code {rc}'
            if is_youtube and '403' in last_err:
                last_err += ' (Tip: click "🍪 Cookies / yt-dlp" → "Update yt-dlp Now")'
            if active_proxy and pool:
                pool.mark_failed(active_proxy)
                if attempt < max_attempts:
                    log(f'↻ Proxy {mask_proxy_url(active_proxy)} failed, rotating to next proxy ({attempt + 1}/{max_attempts})…')
                    _clear_vid_src()

        if rc != 0 or not os.path.isfile(src) or os.path.getsize(src) == 0:
            raise RuntimeError('download failed: ' + last_err)

        info_dict, dur_sec = _read_info_json()

    def _transcode_or_remux(src_path, cur_info, cur_dur):
        if os.path.exists(target):
            try:
                os.remove(target)
            except OSError:
                pass
        did_remux = False
        if is_audio_only:
            log(f'🎵 Packaging audio {vid} (AAC {audio})')
            if progress_cb:
                progress_cb('encode', 40.0, 'packaging audio…')
            if src_path.lower().endswith('.m4a') and speed_mode == 'smart_copy':
                rc_a, _ = _run_cancellable([
                    FFMPEG, '-y', '-hide_banner', '-loglevel', 'error',
                    '-i', src_path, '-map', '0:a:0', '-vn', '-sn', '-dn',
                    '-c:a', 'copy', '-movflags', '+faststart', target,
                ], stop_event=stop_event)
                if rc_a == 0 and os.path.exists(target) and os.path.getsize(target) > 1000:
                    did_remux = True
                elif os.path.exists(target):
                    try:
                        os.remove(target)
                    except OSError:
                        pass
            if not did_remux:
                rc_a, tail_a = _run_cancellable([
                    FFMPEG, '-y', '-hide_banner', '-loglevel', 'error',
                    '-fflags', '+genpts+discardcorrupt', '-err_detect', 'ignore_err',
                    '-i', src_path, '-map', '0:a:0', '-vn', '-sn', '-dn',
                    '-c:a', 'aac', '-b:a', str(audio or '64k'), '-ac', '2',
                    '-movflags', '+faststart', target,
                ], stop_event=stop_event)
                if rc_a != 0 or not os.path.exists(target) or os.path.getsize(target) < 1000:
                    if os.path.exists(target):
                        try:
                            os.remove(target)
                        except OSError:
                            pass
                    return False, False, 'audio encode failed: ' + _clean_ffmpeg_err(tail_a, rc_a)
            if progress_cb:
                progress_cb('encode', 100.0, 'audio ready')
            return True, True, ''

        if speed_mode == 'smart_copy' and (_is_mp4_h264_aac(cur_info, src_path) or (local_path and src_path.lower().endswith('.mp4'))):
            log(f'⚡ Fast Remux {vid} (native H.264/AAC — zero re-encode)')
            if progress_cb:
                progress_cb('encode', 50.0, 'fast remux (stream copy)…')
            rc_cp, tail_cp = _run_cancellable([
                FFMPEG, '-y', '-hide_banner', '-loglevel', 'error',
                '-i', src_path, '-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn',
                '-c', 'copy', '-movflags', '+faststart', target,
            ], stop_event=stop_event)
            if rc_cp == 0 and os.path.exists(target) and os.path.getsize(target) > 2000:
                if progress_cb:
                    progress_cb('encode', 100.0, 'remux done')
                return True, True, ''
            if os.path.exists(target):
                try:
                    os.remove(target)
                except OSError:
                    pass
            remux_err = _clean_ffmpeg_err(tail_cp, rc_cp).splitlines()[0] if tail_cp else f'exit code {rc_cp}'
            log(f'↻ Fast Remux skipped for {vid} ({remux_err[:120]}) — re-encoding…')

        use_preset = str(preset or 'veryfast')
        if speed_mode == 'smart_copy':
            use_preset = 'veryfast'
        log(f'⚙ Encoding {vid} ({maxh}p, CRF {crf}, preset {use_preset}, AAC {audio})')
        if progress_cb:
            progress_cb('encode', 0.0, f'encoding ({use_preset})…')

        def _on_enc_line(line):
            if line.startswith('out_time_us='):
                try:
                    us = int(line.split('=', 1)[1].strip())
                    if cur_dur and cur_dur > 0 and us >= 0 and progress_cb:
                        pct = min(99.5, (us / 1_000_000.0) / cur_dur * 100.0)
                        progress_cb('encode', pct, f'encoding {pct:.0f}%')
                except ValueError:
                    pass
            elif line.startswith('progress=end') and progress_cb:
                progress_cb('encode', 100.0, 'encode done')

        vf = f"fps={fps},scale=w=-2:h='min({maxh},ih)':flags=lanczos"
        enc_cmd = [
            FFMPEG, '-y', '-hide_banner', '-loglevel', 'error', '-nostats',
            '-fflags', '+genpts+discardcorrupt', '-err_detect', 'ignore_err',
            '-progress', 'pipe:1',
            '-i', src_path,
            '-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn',
            '-vf', vf,
            '-c:v', 'libx264', '-preset', use_preset, '-crf', str(crf),
            '-profile:v', 'high', '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', str(audio), '-ac', '2',
            '-max_muxing_queue_size', '1024',
            '-movflags', '+faststart',
        ]
        if int(threads or 0) > 0:
            enc_cmd += ['-threads', str(int(threads))]
        enc_cmd.append(target)

        rc_enc, tail_enc = _run_cancellable(enc_cmd, stop_event=stop_event, line_cb=_on_enc_line)
        if rc_enc != 0 or not os.path.exists(target) or os.path.getsize(target) < 2000:
            if os.path.exists(target):
                try:
                    os.remove(target)
                except OSError:
                    pass
            return False, False, 'encode failed: ' + _clean_ffmpeg_err(tail_enc, rc_enc)
        return True, False, ''

    ok_media, remuxed, media_err = _transcode_or_remux(src, info_dict, dur_sec)
    if not ok_media and not local_path:
        # Automatic single clean re-download fallback when FFmpeg rejects a corrupted/malformed stream
        log(f'↻ FFmpeg rejected stream for {vid} ({media_err.splitlines()[0][:120]}) — re-downloading once with fallback stream…')
        _clear_vid_src()
        fb_fmt = 'ba/b' if is_audio_only else f'bv*[height<={maxh}]+ba/b[height<={maxh}]/b'
        fb_extra = ('--extractor-args', 'youtube:player_client=android_vr,tv,web_safari') if is_youtube else ()
        fb_cmd = _build_dl_cmd(fb_fmt, active_proxy, extra_args=fb_extra)
        rc_fb, tail_fb = _run_cancellable(fb_cmd, stop_event=stop_event, line_cb=_on_dl_line)
        src = _find_downloaded_src(ws, vid, target_ext)
        if rc_fb == 0 and os.path.isfile(src) and os.path.getsize(src) > 0:
            info_dict, dur_sec = _read_info_json()
            ok_media, remuxed, media_err = _transcode_or_remux(src, info_dict, dur_sec)
        else:
            media_err = f'{media_err} (fallback re-download failed: {(tail_fb or "").strip()[-160:] or f"exit code {rc_fb}"})'
    if not ok_media:
        raise RuntimeError(media_err)

    if not local_path and (subs_enabled or comments):
        if progress_cb:
            progress_cb('extras',95.0,'Fetching optional tracks and comments')
        _archive_extras(vid,ws,media_url,active_proxy,subs_enabled,subs_langs,comments,stop_event,log)

    if local_path:
        # Re-check the source identity after FFmpeg exits.
        source_checks.digest(local_path, check_input)
    meta_dst = os.path.join(ws, 'meta', vid + '.json')
    if info_dict is not None:
        try:
            slim = {k: info_dict.get(k) for k in (
                'id', 'title', 'description', 'upload_date',
                'duration', 'view_count', 'uploader', 'channel_url',
                'thumbnail', 'tags', 'categories',
            )}
            if not metadata:
                slim={k:slim.get(k) for k in ('id','title','duration','uploader')}
            if local_path:
                slim['input_sha256'] = input_digest
            if title and not slim.get('title'):
                slim['title'] = title
            with open(meta_dst,'w',encoding='utf8') as fh:
                json.dump(slim,fh,ensure_ascii=False,indent=1)
        except Exception:
            pass
    elif not os.path.exists(meta_dst):
        json.dump({'id': vid, 'title': title or vid, 'duration': int(dur_sec or 0)},
                  open(meta_dst, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    for p in glob.glob(os.path.join(ws, 'src', vid + '.*')):
        try:
            os.remove(p)
        except OSError:
            pass

    if stop_event and stop_event.is_set():
        raise BuildCancelled('Cancelled before publishing media')
    os.replace(target, final_target)
    sz = os.path.getsize(final_target)
    if progress_cb:
        progress_cb('done', 100.0, f'{sz / 1048576:.1f} MiB')
    log(f'✓ Ready {vid} ({sz / 1048576:.1f} MiB' + (' · remuxed' if remuxed else '') + ')')
    return {'id': vid, 'size': sz, 'skipped': False, 'remuxed': remuxed}


class _DirectLocalFile:
    """Read-only local media source streamed directly into a Lilith ZIM without workspace copy."""

    def __init__(self, path):
        import stat as _stat
        self.path = os.path.abspath(path)
        info = os.stat(self.path)
        if not _stat.S_ISREG(info.st_mode) or not info.st_size:
            raise ValueError(f'Expected a non-empty media file: {os.path.basename(self.path)}')
        self.stamp = self._stamp(info)
        self.size = info.st_size
        self.error = None
        with open(self.path, 'rb') as stream:
            self._handle_stamp = self._stamp(os.fstat(stream.fileno()))
        self.check()
        if self._handle_stamp[0] != self.size:
            raise RuntimeError(f'Source changed during build: {os.path.basename(self.path)}')

    @staticmethod
    def _stamp(info):
        return (info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino, info.st_ctime_ns)

    def check(self, info=None):
        if (self._stamp(os.stat(self.path)) != self.stamp or
                (info is not None and self._stamp(info) != self._handle_stamp)):
            raise RuntimeError(f'Source changed during build: {os.path.basename(self.path)}')

    def provider(self, stop_event):
        from libzim.writer import Blob, ContentProvider
        source = self

        class Provider(ContentProvider):
            def get_size(self):
                return source.size

            def gen_blob(self):
                try:
                    with open(source.path, 'rb') as stream:
                        source.check(os.fstat(stream.fileno()))
                        remaining = source.size
                        while remaining:
                            if stop_event is not None and stop_event.is_set():
                                return
                            block = stream.read(min(remaining, 1024 * 1024))
                            if not block:
                                raise OSError('Unexpected end of source media')
                            remaining -= len(block)
                            yield Blob(block)
                        source.check(os.fstat(stream.fileno()))
                except Exception as exc:
                    source.error = str(exc) or 'Source read failed'

        return Provider()


def prepare_direct_local_media(vid, ws, local_path, title='', audio_only=False,
                               duration_hint=None, log=print, progress_cb=None,
                               stop_event=None, source_checks=None):
    """Register a browser-ready local MP4/M4A for direct ZIM streaming (zero workspace copy)."""
    if stop_event and stop_event.is_set():
        raise BuildCancelled('Build cancelled')
    if not local_path or not os.path.isfile(local_path):
        raise ValueError(f'Local media file not found: {local_path}')
    ap = os.path.abspath(local_path)
    ws_real = os.path.normcase(os.path.realpath(ws))
    lp_real = os.path.normcase(os.path.realpath(ap))
    if lp_real == ws_real or lp_real.startswith(ws_real + os.sep):
        raise ValueError('Use an input outside the output workspace')
    ext = os.path.splitext(ap)[1].lower()
    expected = '.m4a' if audio_only else '.mp4'
    if ext != expected:
        raise ValueError(f'Direct local packing requires {expected}, got {ext}')
    sz = os.path.getsize(ap)
    if sz < 1000:
        raise ValueError(f'Local media file is empty or too small: {os.path.basename(ap)}')

    from hub.zim_project import FileChecks

    def check_input():
        if stop_event and stop_event.is_set():
            raise BuildCancelled('Cancelled while checking local media')

    checks = source_checks or FileChecks()
    input_digest = checks.digest(ap, check_input)
    os.makedirs(os.path.join(ws, 'meta'), exist_ok=True)
    meta_dst = os.path.join(ws, 'meta', vid + '.json')
    meta = {
        'id': vid,
        'title': title or os.path.splitext(os.path.basename(ap))[0],
        'duration': int(duration_hint or 0),
        'input_sha256': input_digest,
    }
    with open(meta_dst, 'w', encoding='utf-8') as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    # Remove any stale copied file in ws/videos so build_zim streams directly from source.
    stale = os.path.join(ws, 'videos', vid + expected)
    if os.path.lexists(stale):
        try:
            os.remove(stale)
        except OSError:
            pass
    rel_src = 'videos/' + vid + expected
    if progress_cb:
        progress_cb('done', 100.0, f'{sz / 1048576:.1f} MiB (direct)')
    log(f'⚡ Direct local stream {vid} ({sz / 1048576:.1f} MiB — zero workspace copy)')
    return {'id': vid, 'size': sz, 'skipped': False, 'remuxed': False,
            'direct': True, 'rel_src': rel_src, 'direct_path': ap}


def _thumb(vid, ws, media_path=None):
    dst = os.path.join(ws, 'thumbs', vid + '.jpg')
    if os.path.exists(dst) and os.path.getsize(dst) > 1000:
        return dst
    vp = media_path or os.path.join(ws, 'videos', vid + '.mp4')
    if not vp or not os.path.exists(vp):
        return None
    _run([
        FFMPEG, '-y', '-hide_banner', '-loglevel', 'error',
        '-ss', '0.5', '-i', vp, '-frames:v', '1',
        '-vf', 'scale=480:-2', '-q:v', '4', dst,
    ])
    if not os.path.exists(dst) or os.path.getsize(dst) < 500:
        _run([
            FFMPEG, '-y', '-hide_banner', '-loglevel', 'error',
            '-i', vp, '-frames:v', '1',
            '-vf', 'scale=480:-2', '-q:v', '4', dst,
        ])
    return dst if (os.path.exists(dst) and os.path.getsize(dst) > 200) else None


def save_workspace_plan(ws, title, channel, videos_spec, chip_order, metadata=None, template_id='youtube'):
    plan = {
        'title': title,
        'channel': channel,
        'template': template_id or 'youtube',
        'chipOrder': list(chip_order or []),
        'metadata': metadata or {},
        'videos': [
            {
                'id': v['id'],
                'local_path': v.get('local_path', ''),
                'url': v.get('url', ''),
                'title': v.get('title', ''),
                'tags': list(v.get('tags') or []),
                'channel': v.get('channel', ''),
                'duration': v.get('duration'),
                'desc': v.get('desc', ''),
            }
            for v in (videos_spec or [])
        ],
    }
    with open(os.path.join(ws, 'categories.json'), 'w', encoding='utf-8') as fh:
        json.dump(plan, fh, ensure_ascii=False, indent=2)


def load_recovery(ws):
    path = os.path.join(ws, '_recovery.json')
    if not os.path.isfile(path):
        return {}
    with open(path, encoding='utf8') as fh:
        state = json.load(fh)
    if not state.get('records') or not state.get('hashes'):
        raise ValueError('Invalid recovery state. Restore from the original ZIM again.')
    return state


def load_workspace_plan(ws):
    p = os.path.join(ws, 'categories.json')
    if os.path.exists(p):
        try:
            with open(p, encoding='utf-8') as fh:
                return json.load(fh)
        except Exception:
            pass
    return None


def _vtt_to_plain_text(vtt_path, max_chars=8000):
    """Extract clean deduplicated caption text from WebVTT for offline Kiwix full-text indexing."""
    try:
        with open(vtt_path, 'r', encoding='utf-8', errors='replace') as fh:
            raw = fh.read()
    except Exception:
        return ''
    lines = []
    prev = ''
    for ln in raw.splitlines():
        s = ln.strip()
        if not s or s.startswith(('WEBVTT', 'Kind:', 'Language:', 'NOTE')) or '-->' in s or s.isdigit():
            continue
        s = re.sub(r'<[^>]+>', '', s).strip()
        if s and s != prev:
            lines.append(s)
            prev = s
    return ' '.join(lines)[:max_chars]


def _write_searchable_video_stub(ws, vrec, transcript_text='', comments=()):
    """Generate a lightweight Kiwix-searchable HTML page per video/audio (v/<id>.html) with transcript."""
    import html as html_mod
    esc = html_mod.escape
    vdir = os.path.join(ws, 'v')
    os.makedirs(vdir, exist_ok=True)
    vid = vrec['id']
    media_tag = (
        f'<audio controls style="width:100%" src="../{esc(vrec["src"])}"></audio>'
        if vrec.get('is_audio') else
        f'<video controls playsinline style="width:100%;max-height:72vh;background:#000;border-radius:10px" poster="../{esc(vrec["thumb"])}" src="../{esc(vrec["src"])}">'
        + ''.join(
            f'<track kind="captions" label="{esc(t["label"])}" srclang="{esc(t["lang"])}" src="../{esc(t["file"])}"{" default" if i == 0 else ""}>'
            for i, t in enumerate(vrec.get('subTracks') or [])
        )
        + '</video>'
    )
    tags_html = ''.join(f'<span style="display:inline-block;padding:2px 8px;margin:2px;border-radius:99px;background:#22283a;font-size:12px">{esc(t)}</span>' for t in (vrec.get('tags') or []))
    tr_html = f'<details style="margin-top:16px"><summary style="cursor:pointer;font-weight:700">Offline Transcript / Captions</summary><p style="white-space:pre-wrap;color:#b8c2d8;font-size:13px">{esc(transcript_text)}</p></details>' if transcript_text else ''
    discussion = ''
    if comments:
        rows = ''.join('<article><b>'+esc(c['author'])+'</b><p style="white-space:pre-wrap;overflow-wrap:anywhere">'+esc(c['text'])+'</p></article>' for c in comments)
        discussion = '<section id="comments"><h2>Top comments ('+str(len(comments))+')</h2>'+rows+'</section>'
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(vrec['title'])}</title>
<style>body{{margin:0;background:#0f1117;color:#eef2fa;font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
.wrap{{max-width:960px;margin:0 auto;padding:18px}}a{{color:#60a5fa}}</style></head>
<body><div class="wrap">
<p><a href="../index.html#/watch/{esc(vid)}">← Open in Full Archive Player</a> · <a href="../index.html">All Videos</a></p>
{media_tag}
<h1 style="font-size:20px;margin:14px 0 6px">{esc(vrec['title'])}</h1>
<div style="color:#8f9bb3;font-size:13px;margin-bottom:10px">{esc(vrec.get('channel') or '')} {tags_html}</div>
<p style="white-space:pre-wrap">{esc(vrec.get('desc') or '')}</p>
{tr_html}
{discussion}
</div></body></html>"""
    with open(os.path.join(vdir, vid + '.html'), 'w', encoding='utf-8') as fh:
        fh.write(doc)


def build_manifest(ws, title, channel='', videos_spec=None, chip_order=None, template_id='youtube',
                   progress_cb=None, options=None, direct_media=None):
    """Scan ws/videos + ws/meta -> thumbs, searchable v/<id>.html stubs, template files, ws/manifest.json + ws/data.js."""
    tdir = _resolve_template_dir(template_id)
    for f in ('index.html', 'app.js', 'style.css'):
        src = os.path.join(tdir, f)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(ws, f))

    spec_map, order = {}, []
    if videos_spec:
        for v in videos_spec:
            vid = v['id']
            if vid not in spec_map:
                spec_map[vid] = v
                order.append(vid)
    else:
        plan = load_workspace_plan(ws)
        if plan and plan.get('videos'):
            for v in plan['videos']:
                vid = v['id']
                if vid not in spec_map:
                    spec_map[vid] = v
                    order.append(vid)
            if chip_order is None:
                chip_order = plan.get('chipOrder', [])
            if not channel:
                channel = plan.get('channel', '')
        else:
            vdir = os.path.join(ws, 'videos')
            if os.path.isdir(vdir):
                for f in sorted(os.listdir(vdir)):
                    if f.endswith(('.mp4', '.m4a')):
                        order.append(os.path.splitext(f)[0])

    videos = []
    total = len(order) or 1
    opts = options or {}
    direct_map = dict(direct_media or {})
    recovery = load_recovery(ws)
    recovered = recovery.get('records', {})
    subs_dir = os.path.join(ws, 'subs')
    subs_files = sorted(os.listdir(subs_dir)) if opts.get('subs_enabled',False) and os.path.isdir(subs_dir) else []

    for idx, vid in enumerate(order, 1):
        cached = recovered.get(vid)
        direct_entry = direct_map.get(vid)
        vp_mp4 = os.path.join(ws, 'videos', vid + '.mp4')
        vp_m4a = os.path.join(ws, 'videos', vid + '.m4a')
        is_audio = False
        if cached:
            rel_src = cached['files'][0]
            vp = os.path.join(ws, rel_src)
            is_audio = rel_src.endswith('.m4a')
        elif direct_entry and os.path.isfile(direct_entry[1]) and os.path.getsize(direct_entry[1]) >= 1000:
            rel_src, vp = direct_entry
            is_audio = rel_src.endswith('.m4a')
        elif os.path.exists(vp_mp4) and os.path.getsize(vp_mp4) >= 1000:
            vp = vp_mp4
            rel_src = 'videos/' + vid + '.mp4'
        elif os.path.exists(vp_m4a) and os.path.getsize(vp_m4a) >= 1000:
            vp = vp_m4a
            rel_src = 'videos/' + vid + '.m4a'
            is_audio = True
        else:
            continue

        meta_path = os.path.join(ws, 'meta', vid + '.json')
        try:
            with open(meta_path,encoding='utf8') as fh:
                d=json.load(fh)
        except Exception:
            d = {}

        spec = spec_map.get(vid, {})
        if not cached and not opts.get('metadata_enabled'):
            d={key:d.get(key) for key in ('title','duration','uploader')}
            spec=dict(spec,desc='')
        comments=[]
        if (cached or opts.get('comments_enabled')) and not spec.get('local_path'):
            try:
                with open(os.path.join(ws,'meta',vid+'.comments.json'),encoding='utf8') as fh:
                    rows=json.load(fh)
                    if isinstance(rows,list):
                        comments=[r for r in rows[:100] if isinstance(r,dict)]
            except (OSError,ValueError):
                pass
        # Fix: preserve exact VTT filename (including -orig!) in subTracks so captions never 404
        sub_tracks = []
        seen_lang = set()
        track_files = ([path[5:] for path in cached['files'] if path.startswith('subs/')]
                       if cached else subs_files)
        for f in track_files:
            if f.startswith(vid + '.') and f.endswith('.vtt'):
                raw_code = f[len(vid) + 1:-4]
                clean_lang = raw_code.removesuffix('-orig')
                if clean_lang in seen_lang and raw_code.endswith('-orig'):
                    continue
                seen_lang.add(clean_lang)
                lbl = clean_lang.upper() + (' (Auto)' if raw_code.endswith('-orig') else '')
                sub_tracks.append({'lang': clean_lang, 'label': lbl, 'file': 'subs/' + f})
        subs = [t['lang'] for t in sub_tracks]

        th = cached['thumb'] if cached else (None if is_audio else _thumb(vid, ws, media_path=vp))
        v_tags = list(spec.get('tags') or [])
        v_title = (d.get('title') or spec.get('title') or vid).strip()
        v_chan = (d.get('uploader') or spec.get('channel') or channel or '').strip()

        vrec = {
            'id': vid,
            'title': v_title,
            'channel': v_chan,
            'desc': (d.get('description') or spec.get('desc') or '').strip(),
            'date': d.get('upload_date') or '',
            'dur': int(d.get('duration') or spec.get('duration') or 0),
            'size': cached['size'] if cached and 'virtual' in recovery else os.path.getsize(vp),
            'views': d.get('view_count') or 0,
            'tags': v_tags,
            'subs': subs,
            'subTracks': sub_tracks,
            'is_audio': is_audio,
            'thumb': ('thumbs/' + os.path.basename(th)) if th else '',
            'src': rel_src,
        }
        transcript = ''
        if sub_tracks:
            transcript = _vtt_to_plain_text(os.path.join(ws, *sub_tracks[0]['file'].split('/')))
        comments = [dict(author=str(c.get('author') or '')[:120],text=str(c.get('text') or '')[:2000])
                    for c in comments if isinstance(c,dict) and c.get('text')][:100]
        vrec['commentCount']=len(comments)
        if comments:
            folder=os.path.join(ws,'comments')
            os.makedirs(folder,exist_ok=True)
            vrec['commentFile']='comments/'+vid+'.json'
            with open(os.path.join(folder,vid+'.json'),'w',encoding='utf8') as fh:
                json.dump(comments,fh,ensure_ascii=False)
        _write_searchable_video_stub(ws, vrec, transcript_text=transcript, comments=comments)
        videos.append(vrec)
        if progress_cb:
            progress_cb(idx, total)

    final_chips, seen_chips = [], set()
    used_tags = {t for v in videos for t in v['tags']}
    for c in (chip_order or []):
        c = str(c).strip()
        if c and c in used_tags and c not in seen_chips:
            seen_chips.add(c)
            final_chips.append(c)
    for v in videos:
        for t in v['tags']:
            if t and t not in seen_chips:
                seen_chips.add(t)
                final_chips.append(t)

    manifest = {
        'channel': channel or '',
        'title': title or 'Offline Archive',
        'template': template_id or 'youtube',
        'count': len(videos),
        'chipOrder': final_chips,
        'videos': videos,
    }
    payload = json.dumps(manifest, ensure_ascii=False, separators=(',', ':'))
    with open(os.path.join(ws, 'manifest.json'), 'w', encoding='utf-8') as fh:
        fh.write(payload)
    with open(os.path.join(ws, 'data.js'), 'w', encoding='utf-8') as fh:
        fh.write('window.MANIFEST=' + payload + ';\n')
    return manifest


def _make_illustration(ws):
    tdir = os.path.join(ws, 'thumbs')
    if not os.path.isdir(tdir):
        return None
    thumbs = sorted(f for f in os.listdir(tdir) if f.lower().endswith(('.jpg', '.jpeg', '.png')))
    if not thumbs:
        return None
    src = os.path.join(tdir, thumbs[0])
    dst = os.path.join(ws, '_illu48.png')
    try:
        _run([
            FFMPEG, '-y', '-hide_banner', '-loglevel', 'error',
            '-i', src, '-vf', "crop='min(iw,ih)':'min(iw,ih)',scale=48:48", dst,
        ])
        if os.path.exists(dst) and os.path.getsize(dst) > 100:
            with open(dst, 'rb') as fh:
                return fh.read()
    except Exception:
        return None
    finally:
        if os.path.exists(dst):
            try:
                os.remove(dst)
            except OSError:
                pass
    return None


def _source_kinds(records):
    kinds = {}
    for row in records or ():
        key = row['id']
        url = row.get('url') or ''
        if row.get('local_path'):
            kinds[key] = 'local'
        elif url.startswith(('http://', 'https://')):
            kinds[key] = ('youtube' if _YT_ID_RE.fullmatch(key) and extract_video_id(url) == key
                          else 'external')
    return kinds


def build_zim(zim_path, ws, title, name, language='eng', description='',
              creator_name='', publisher='', tags='_videos:yes;_pictures:yes;_ftindex:yes',
              progress_cb=None, stop_event=None, *, project_videos=None, project_settings=None,
              embed_project=True, checks=None, direct_media=None):
    from hub import libzim_compat, zim_project
    from lilith import virtual
    from libzim.writer import Creator, FileProvider, Hint
    libzim_compat.ensure_large_zim_support()

    if stop_event and stop_event.is_set():
        raise BuildCancelled('Build cancelled by user')

    # Read manifest titles so each v/<id>.html page is indexed under its real video title!
    title_map = {'index.html': title or name}
    allowed = set()
    man = None
    man_path = os.path.join(ws, 'manifest.json')
    if os.path.isfile(man_path):
        try:
            with open(man_path, encoding='utf-8') as mf:
                man = json.load(mf)
            for v in (man.get('videos') or []):
                allowed.update([v.get('src'),v.get('thumb'),v.get('commentFile'),'v/'+v['id']+'.html'])
                allowed.update(track['file'] for track in v.get('subTracks',[]))
                if v.get('id') and v.get('title'):
                    title_map['v/' + v['id'] + '.html'] = v['title']
        except (ValueError, OSError, KeyError, TypeError) as exc:
            raise ValueError('Invalid workspace manifest') from exc

    def check_cancel():
        if stop_event and stop_event.is_set():
            raise BuildCancelled('Build cancelled')

    parent = os.path.dirname(os.path.abspath(zim_path))
    os.makedirs(parent, exist_ok=True)
    state = load_recovery(ws)
    if os.path.lexists(zim_path) and linked_users(zim_path):
        raise ValueError('Output is a linked source. Choose a different project name.')
    linked = {}
    if 'virtual' in state:
        if not man or not man.get('videos') or not embed_project:
            raise ValueError('Linked projects need a player catalog and project metadata')
        linked, verify_base = virtual.selected(state, man, Path(zim_path), check_cancel)
        media_size = sum(row['size'] for row in man['videos'])
        if media_size > shutil.disk_usage(parent).free:
            raise OSError(f'Not enough free space for {media_size:,} bytes of output media')

    direct_sources = {}
    for rel, src_path in sorted(dict(direct_media or {}).items()):
        if not rel.startswith('videos/') or rel in linked or (allowed and rel not in allowed):
            raise ValueError(f'Invalid direct media entry: {rel}')
        if os.path.realpath(src_path) == os.path.realpath(zim_path):
            raise ValueError('Output ZIM cannot replace a source media file')
        direct_sources[rel] = _DirectLocalFile(src_path)

    files = []
    for n in ('index.html', 'style.css', 'app.js', 'data.js', 'manifest.json'):
        p = os.path.join(ws, n)
        if os.path.exists(p):
            files.append((n, p))
    for d in ('v', 'videos', 'thumbs', 'subs', 'comments'):
        dp = os.path.join(ws, d)
        if os.path.isdir(dp):
            for f in sorted(os.listdir(dp)):
                full = os.path.join(dp, f)
                if d+'/'+f in linked:
                    raise ValueError(f'A local file conflicts with linked media: {f}')
                if d+'/'+f in direct_sources:
                    raise ValueError(f'A local file conflicts with direct media: {f}')
                if d+'/'+f in allowed and os.path.isfile(full):
                    files.append((d + '/' + f, full))

    files.extend((key, None) for key in linked)
    files.extend((key, src.path) for key, src in direct_sources.items())
    if not files:
        raise RuntimeError('No files found in workspace to package')

    if not any(rel == 'index.html' for rel, _ in files):
        raise ValueError('Missing main page in workspace')
    project = None
    if embed_project and man and man.get('videos'):
        if project_videos is None:
            project_videos = (load_workspace_plan(ws) or {}).get('videos', [])
        checks = checks or zim_project.FileChecks()
        project = zim_project.create(ws, man, files, _source_kinds(project_videos),
                                     project_settings, check_cancel, engine_version=APP_VERSION,
                                     checks=checks, linked=linked)
        project_data = zim_project.encode(project)
        fingerprints = zim_project.source_hashes(ws, project)
        source_data = zim_project.encode_sources(project, fingerprints) if fingerprints else None
        check_cancel()

    import tempfile
    from libzim.reader import Archive
    # Keep the last known good ZIM until the new archive is closed and verified.
    with tempfile.TemporaryDirectory(dir=parent, prefix='.zmk-') as staging:
        pending = os.path.join(staging, 'output.zim')
        illu_bytes = _make_illustration(ws)
        lang3 = (language or 'eng').strip()[:3] or 'eng'
    
        class Item:
            def __init__(self, p, m, path, item_title, is_front):
                self._p, self._m, self._path, self._t, self._front = p, m, path, item_title, is_front
            def get_path(self): return self._path
            def get_mimetype(self): return self._m
            def get_title(self): return self._t
            def get_hints(self): return {Hint.FRONT_ARTICLE: self._front}
            def get_contentprovider(self):
                if self._path in linked:
                    return linked[self._path].provider(stop_event)
                if self._path in direct_sources:
                    return direct_sources[self._path].provider(stop_event)
                return FileProvider(self._p)
            def get_filename(self): return self._p or self._path
    
        total_files = len(files)
        n = 0
        creator = Creator(pending)
        if os.environ.get('ZIMS_LOW_MEMORY') == '1':
            creator.config_nbworkers(1)
        creator.config_verbose(False)
        creator.config_clustersize(1024 * 1024)
        creator.config_indexing(True, lang3)
    
        write_error = None
        try:
            with creator:
                if illu_bytes:
                    try:
                        creator.add_illustration(illu_bytes, 48)   # libzim 4.x
                    except TypeError:
                        creator.add_illustration(48, illu_bytes)   # libzim 3.x fallback
                if project:
                    creator.add_metadata(zim_project.KEY, project_data, 'application/json')
                    if source_data:
                        creator.add_metadata(zim_project.SOURCES, source_data, 'application/json')
                creator.add_metadata('Title', title or name)
                creator.add_metadata('Name', slugify(name))
                creator.add_metadata('Language', lang3)
                creator.add_metadata('Date', datetime.date.today().isoformat())
                if creator_name:
                    creator.add_metadata('Creator', creator_name)
                if publisher:
                    creator.add_metadata('Publisher', publisher)
                if description:
                    creator.add_metadata('Description', description)
                if tags:
                    creator.add_metadata('Tags', tags)

                for path, full in files:
                    if stop_event and stop_event.is_set():
                        raise BuildCancelled('Build cancelled during ZIM packaging')
                    if path in direct_sources:
                        direct_sources[path].check()
                    mime = MIMES.get(os.path.splitext(path)[1].lower(), 'application/octet-stream')
                    is_front = (path == 'index.html') or (path.startswith('v/') and path.endswith('.html'))
                    item_title = title_map.get(path, os.path.basename(path))
                    creator.add_item(Item(full, mime, path, item_title, is_front))
                    n += 1
                    if progress_cb:
                        progress_cb(n, total_files)
                creator.set_mainpath('index.html')
        except RuntimeError as exc:
            # A short feed (cancellation or lost media) fails native finalization.
            # Keep only the message so its traceback releases the writer on Windows.
            write_error = str(exc)
        finally:
            del creator
        check_cancel()
        for rel, region in linked.items():
            if region.error:
                raise OSError(f'Could not stream {rel}: {region.error}')
        for rel, src in direct_sources.items():
            if src.error:
                raise OSError(f'Could not read {rel}: {src.error}')
            src.check()
        if write_error is not None:
            raise RuntimeError(write_error)
        validation_error = None
        archive = Archive(pending)
        try:
            if not archive.has_main_entry or not archive.check():
                raise RuntimeError('Archive validation failed')
            for rel, src in direct_sources.items():
                if archive.get_entry_by_path(rel).get_item().size != src.size:
                    raise RuntimeError(f'Incomplete direct media entry: {rel}')
            if project:
                packed = json.loads(bytes(archive.get_entry_by_path('manifest.json').get_item().content))
                if (zim_project.read(archive, packed) != project
                        or zim_project.read_sources(archive, project) != fingerprints):
                    raise RuntimeError('Staged project metadata does not match the workspace')
        except (KeyError, ValueError, RuntimeError, RecursionError) as exc:
            # A reader traceback can hold a libzim mapping open through Windows cleanup.
            validation_error = str(exc)
        finally:
            del archive
        if validation_error is not None:
            raise RuntimeError(f'Cannot publish staged ZIM: {validation_error}')
        if stop_event and stop_event.is_set():
            raise BuildCancelled('Build cancelled')
        for src in direct_sources.values():
            src.check()
        if project:
            checks.check_unchanged()
        if 'virtual' in state:
            verify_base()
            check_cancel()
        os.replace(pending, zim_path)

    result = {'path': zim_path, 'items': n, 'size': os.path.getsize(zim_path)}
    if project:
        result['revision'] = project['revision']
        try:
            zim_project.save_state(ws, project_data)
        except OSError as exc:
            # The archive was already published. Keep its successful result visible.
            import warnings
            warnings.warn(f'ZIM verified, but local project revision could not be saved: {exc}')
    return result


def list_zims(out_dir=None):
    d = out_dir or OUT_DIR
    os.makedirs(d, exist_ok=True)
    items = []
    for f in sorted(os.listdir(d)):
        if not f.lower().endswith('.zim'):
            continue
        p = os.path.join(d, f)
        if os.path.isfile(p):
            st = os.stat(p)
            items.append({
                'filename': f, 'name': f[:-4], 'path': p,
                'size': st.st_size, 'mtime': int(st.st_mtime),
            })
    items.sort(key=lambda x: x['mtime'], reverse=True)
    return items


def linked_users(path):
    """Find workspaces whose media would be lost if this library ZIM changed."""
    root = Path(WORKSPACES)
    if not root.is_dir():
        return []
    users = []
    target = Path(path).resolve()
    for marker in root.glob('*/_recovery.json'):
        if marker.parent.name.startswith('.'):
            continue
        try:
            base = load_recovery(marker.parent).get('virtual')
            if base and Path(base['path']) == target:
                users.append(marker.parent.name)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return users


def list_workspaces():
    os.makedirs(WORKSPACES, exist_ok=True)
    out = []
    for slug in sorted(os.listdir(WORKSPACES)):
        ws = os.path.join(WORKSPACES, slug)
        if slug.startswith('.') or not os.path.isdir(ws):
            continue
        vdir = os.path.join(ws, 'videos')
        mp4s = [f for f in os.listdir(vdir) if f.endswith(('.mp4', '.m4a'))] if os.path.isdir(vdir) else []
        total_bytes = sum(os.path.getsize(os.path.join(vdir, f)) for f in mp4s)
        plan = load_workspace_plan(ws) or {}
        try:
            state = load_recovery(ws)
        except (OSError, ValueError):
            state = {}
        linked = state.get('records', {}) if state.get('virtual') else {}
        selected = {v.get('id') for v in plan.get('videos', [])} & linked.keys()
        out.append({
            'slug': slug,
            'title': plan.get('title') or slug,
            'channel': plan.get('channel') or '',
            'template': plan.get('template') or 'youtube',
            'video_count': len(mp4s) + len(selected),
            'linked_bytes': sum(linked[key]['size'] for key in selected),
            'linked_source': state.get('source') if linked else None,
            'size': total_bytes,
            'chipOrder': plan.get('chipOrder') or [],
            'has_plan': bool(plan),
            'recovered': os.path.isfile(os.path.join(ws, '_recovery.json')),
        })
    return out

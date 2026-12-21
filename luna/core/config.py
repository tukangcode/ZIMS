"""
core/config.py — Luna paths, persistent config (AI, Auth, Crawl/Proxy), and PBKDF2 auth helpers.
"""
import hashlib
import hmac
import json
import os
import secrets
import sys
import urllib.parse

_ENV_ROOT = (os.environ.get('LUNA_DATA_DIR') or '').strip()
if _ENV_ROOT:
    ROOT = os.path.abspath(_ENV_ROOT)
    ASSET_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
elif getattr(sys, 'frozen', False):
    _EXE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    if os.path.isdir(os.path.join(_EXE_DIR, 'data', 'luna')) or os.path.basename(sys.executable).lower().startswith('zimmakerkit'):
        ROOT = os.path.join(_EXE_DIR, 'data', 'luna')
    else:
        ROOT = _EXE_DIR
    ASSET_ROOT = os.path.join(getattr(sys, '_MEIPASS', _EXE_DIR), 'luna')
    if not os.path.isdir(ASSET_ROOT):
        ASSET_ROOT = _EXE_DIR
else:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ASSET_ROOT = ROOT

IS_WIN = (os.name == 'nt')
WORKSPACES = os.path.join(ROOT, 'workspace')
OUT_DIR = os.path.join(ROOT, 'out')
TEMPLATES_DIR = os.path.join(ROOT, 'templates') if os.path.isdir(os.path.join(ROOT, 'templates')) else os.path.join(ASSET_ROOT, 'templates')
UI_DIR = os.path.join(ROOT, 'ui') if os.path.isdir(os.path.join(ROOT, 'ui')) else os.path.join(ASSET_ROOT, 'ui')
CONFIG_PATH = os.path.join(ROOT, 'luna_config.json')

os.makedirs(WORKSPACES, exist_ok=True)
os.makedirs(OUT_DIR, exist_ok=True)

AI_PROVIDER_DEFAULTS = {
    'gemini':     {'base_url': 'https://generativelanguage.googleapis.com/v1beta', 'model': 'gemini-2.5-flash',        'needs_key': True},
    'openai':     {'base_url': 'https://api.openai.com/v1',                        'model': 'gpt-4o-mini',             'needs_key': True},
    'openrouter': {'base_url': 'https://openrouter.ai/api/v1',                     'model': 'google/gemini-2.5-flash', 'needs_key': True},
    'groq':       {'base_url': 'https://api.groq.com/openai/v1',                   'model': 'llama-3.3-70b-versatile', 'needs_key': True},
    'deepseek':   {'base_url': 'https://api.deepseek.com/v1',                      'model': 'deepseek-chat',           'needs_key': True},
    'ollama':     {'base_url': 'http://127.0.0.1:11434/v1',                        'model': 'llama3.2',                'needs_key': False},
    'custom':     {'base_url': '',                                                 'model': '',                        'needs_key': False},
}

DEFAULT_CONFIG = {
    'ai': {
        'provider': 'gemini',
        'api_key': '',
        'base_url': '',
        'model': 'gemini-2.5-flash',
        'custom_prompt': '',
        'batch_size': 25,
    },
    'crawl': {
        'user_agent': 'LunaWebArchiver/1.0 (+offline-archive)',
        'delay_sec': 0.8,
        'bypass_antibot': True,  # legacy setting; challenges always detected
        'challenge_plugin': 'disabled',
        'retry_max': 3,
        'timeout_sec': 20,
        'proxy': '',
    },
    'auth': {
        'enabled': False,
        'username': 'admin',
        'password_hash': '',
        'password_salt': '',
        'session_hours': 24,
    },
}


def as_bool(value, default=False):
    """Coerce config flags so 'false', '0' and 0 are never truthy."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value or '').strip().lower()
    if not text:
        return default
    return text in ('1', 'true', 'yes', 'on')


def clamp_float(value, default, lo, hi):
    """Float coercion that tolerates '', None and NaN, then clamps to [lo, hi]."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return float(default)
    if num != num:  # NaN
        return float(default)
    return max(lo, min(hi, num))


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


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if os.path.exists(CONFIG_PATH):
        try:
            saved = json.load(open(CONFIG_PATH, encoding='utf-8'))
            for sec in ('ai', 'crawl', 'auth'):
                if isinstance(saved.get(sec), dict):
                    cfg[sec].update(saved[sec])
        except Exception:
            pass
    cr = cfg['crawl']
    cr.pop('respect_robots', None)
    cr['delay_sec'] = clamp_float(cr.get('delay_sec'), DEFAULT_CONFIG['crawl']['delay_sec'], 0.0, 30.0)
    cr['timeout_sec'] = int(clamp_float(cr.get('timeout_sec'), DEFAULT_CONFIG['crawl']['timeout_sec'], 5, 120))
    cr['retry_max'] = int(clamp_float(cr.get('retry_max'), DEFAULT_CONFIG['crawl']['retry_max'], 0, 8))
    for bk in ('bypass_antibot',):
        cr[bk] = as_bool(cr.get(bk), DEFAULT_CONFIG['crawl'][bk])
    return cfg


def save_config(new_cfg):
    cfg = load_config()
    if isinstance(new_cfg.get('ai'), dict):
        ai_in = dict(new_cfg['ai'])
        if ai_in.get('api_key') == '__KEEP__':
            ai_in['api_key'] = cfg['ai'].get('api_key', '')
        cfg['ai'].update(ai_in)
    if isinstance(new_cfg.get('crawl'), dict):
        cr = dict(new_cfg['crawl'])
        cr.pop('respect_robots', None)
        if 'delay_sec' in cr:
            cr['delay_sec'] = round(clamp_float(cr.get('delay_sec'), 0.8, 0.0, 30.0), 3)
        if 'timeout_sec' in cr:
            cr['timeout_sec'] = int(clamp_float(cr.get('timeout_sec'), 20, 5, 120))
        if 'retry_max' in cr:
            cr['retry_max'] = int(clamp_float(cr.get('retry_max'), 3, 0, 8))
        for bk in ('bypass_antibot',):
            if bk in cr:
                cr[bk] = as_bool(cr[bk], DEFAULT_CONFIG['crawl'][bk])
        if 'challenge_plugin' in cr:
            mode = str(cr.get('challenge_plugin') or 'disabled').strip().lower()
            cr['challenge_plugin'] = mode if mode in ('disabled', 'session_handoff') else 'disabled'
        if 'proxy' in cr:
            cr['proxy'] = str(cr['proxy'] or '').strip()
            cr['proxy_chain'] = cr['proxy']  # chain alias keeps one source of truth
        cfg['crawl'].update(cr)
    if isinstance(new_cfg.get('auth'), dict):
        au = dict(new_cfg['auth'])
        pw = au.pop('password', None)
        if pw:
            h_hex, s_hex = hash_password(str(pw))
            au['password_hash'] = h_hex
            au['password_salt'] = s_hex
        if 'username' in au:
            au['username'] = str(au['username'] or 'admin').strip() or 'admin'
        if 'session_hours' in au:
            au['session_hours'] = max(1, min(720, int(au['session_hours'] or 24)))
        cfg['auth'].update(au)
    with open(CONFIG_PATH, 'w', encoding='utf-8') as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    try:
        if not IS_WIN:
            os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass
    return cfg


def set_auth_credentials(username, password, enabled=True, session_hours=24):
    return save_config({
        'auth': {
            'enabled': bool(enabled),
            'username': (username or 'admin').strip(),
            'password': password,
            'session_hours': session_hours,
        }
    })


def safe_config_dict(cfg=None):
    c = cfg or load_config()
    ai = dict(c['ai'])
    has_key = bool(ai.get('api_key'))
    ai['has_api_key'] = has_key
    ai['api_key'] = '__KEEP__' if has_key else ''
    au = {
        'enabled': bool(c['auth'].get('enabled')),
        'username': c['auth'].get('username') or 'admin',
        'has_password': bool(c['auth'].get('password_hash')),
        'session_hours': int(c['auth'].get('session_hours') or 24),
    }
    return {'ai': ai, 'crawl': dict(c['crawl']), 'auth': au, 'providers': AI_PROVIDER_DEFAULTS}


def slugify(s, maxlen=64):
    import re
    s = re.sub(r'[^a-z0-9]+', '_', (s or '').lower()).strip('_')
    return s[:maxlen] or 'page'


def build_opener(crawl_cfg=None):
    """Create a urllib opener with configured User-Agent, cookie jar, and optional proxy chain."""
    import urllib.request
    from http.cookiejar import CookieJar
    c = dict(load_config()['crawl'])
    if crawl_cfg:
        c.update(crawl_cfg)
    handlers = [urllib.request.HTTPCookieProcessor(CookieJar())]
    raw_px = (c.get('proxy_chain') or c.get('proxy') or '').strip()
    px = ''
    if raw_px:
        first = [x.strip() for x in raw_px.replace(';', ',').replace('\r', '\n').replace('\n', ',').split(',') if x.strip()]
        if first:
            px = first[0]
            if '://' not in px:
                px = 'http://' + px
            handlers.append(urllib.request.ProxyHandler({'http': px, 'https': px}))
    opener = urllib.request.build_opener(*handlers)
    opener.addheaders = [
        ('User-Agent', c.get('user_agent') or DEFAULT_CONFIG['crawl']['user_agent']),
        ('Accept', 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'),
    ]
    return opener, c

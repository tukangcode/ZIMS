"""
config.py — Portable configuration, offline-first LAN IP detection, PBKDF2 admin auth,
and ZIM folder auto-discovery for Terra Offline ZIM Server.
"""
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import shutil
import socket
import sys

_ENV_ROOT = (os.environ.get('TERRA_DATA_DIR') or '').strip()
if _ENV_ROOT:
    ROOT = os.path.abspath(_ENV_ROOT)
    BUNDLE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
elif getattr(sys, 'frozen', False):
    _EXE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    # Support unified ZIMMakerKit.exe (data/terra) or standalone Terra.exe
    if os.path.isdir(os.path.join(_EXE_DIR, 'data', 'terra')) or os.path.basename(sys.executable).lower().startswith('zimmakerkit'):
        ROOT = os.path.join(_EXE_DIR, 'data', 'terra')
    else:
        ROOT = _EXE_DIR
    BUNDLE_DIR = getattr(sys, '_MEIPASS', _EXE_DIR)
else:
    ROOT = os.path.dirname(os.path.abspath(__file__))
    BUNDLE_DIR = ROOT

IS_WIN = (os.name == 'nt')
LIBRARY_DIR = os.path.join(ROOT, 'library')
CERTS_DIR = os.path.join(ROOT, 'certs')

# Kit root directory (top-level kit folder when Launch_ZIM_Maker_Kit.bat is above Windows/, else EXE dir / parent kit dir)
if getattr(sys, 'frozen', False):
    _EXE_BASE = os.path.dirname(os.path.abspath(sys.executable))
    _PARENT_BASE = os.path.dirname(_EXE_BASE)
    if os.path.basename(_EXE_BASE).lower() == 'windows' and (
        os.path.isfile(os.path.join(_PARENT_BASE, 'Launch_ZIM_Maker_Kit.bat'))
        or os.path.isdir(os.path.join(_PARENT_BASE, 'ZIM_Library'))
    ):
        KIT_ROOT = _PARENT_BASE
    else:
        KIT_ROOT = _EXE_BASE
    _SHARED_BIN = os.path.join(_EXE_BASE, 'bin')
else:
    KIT_ROOT = os.path.dirname(ROOT)
    _SHARED_BIN = ''

# Explicit, unmistakable top-level ZIM drop folder (auto-created & always auto-watched!)
PRIMARY_ZIM_DIR = os.path.join(KIT_ROOT, 'ZIM_Library')

# Shared bin/ in unified build takes priority if present, else local terra/bin
BIN_DIR = _SHARED_BIN if (_SHARED_BIN and os.path.isdir(_SHARED_BIN)) else os.path.join(ROOT, 'bin')
CONFIG_PATH = os.path.join(ROOT, 'terra_config.json')


def _resolve_ui_path():
    candidates = [
        os.path.join(ROOT, 'ui.html'),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ui.html'),
        os.path.join(BUNDLE_DIR, 'terra', 'ui.html'),
        os.path.join(BUNDLE_DIR, 'ui.html'),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return candidates[0]


UI_PATH = _resolve_ui_path()

os.makedirs(LIBRARY_DIR, exist_ok=True)
os.makedirs(CERTS_DIR, exist_ok=True)
os.makedirs(BIN_DIR, exist_ok=True)
try:
    os.makedirs(PRIMARY_ZIM_DIR, exist_ok=True)
except OSError:
    pass


def hash_password(password, salt_hex=None):
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac('sha256', str(password).encode('utf-8'), salt, 260000)
    return dk.hex(), salt.hex()


def verify_password(password, stored_hash, stored_salt):
    if not password or not stored_hash or not stored_salt:
        return False
    try:
        calc, _ = hash_password(password, stored_salt)
        return hmac.compare_digest(calc, stored_hash)
    except Exception:
        return False


def _discover_default_folders():
    folders = []
    seen = set()
    for first in (PRIMARY_ZIM_DIR, LIBRARY_DIR):
        if first and os.path.isdir(first):
            ap = os.path.abspath(first)
            nc = os.path.normcase(ap)
            if nc not in seen:
                seen.add(nc)
                folders.append(ap)
    # Never publish unrelated library folders above the portable kit.
    bases = [KIT_ROOT]
    rel_targets = (('luna','out'), ('lilith','out'))
    for base in bases:
        for parts in rel_targets:
            ap = os.path.abspath(os.path.join(base, *parts))
            nc = os.path.normcase(ap)
            if nc not in seen and os.path.isdir(ap):
                seen.add(nc)
                folders.append(ap)
    return folders


def default_config():
    return {
        'host': '127.0.0.1',
        'port': 8443,
        'lite_port': 8444,
        'lite_enabled': False,      # Optional companion Zero-JS / Low-RAM Web UI alongside kiwix-serve
        'http_guest_port': 0,
        'https': False,             # Pure official kiwix-serve HTTP by default (zero cert warnings!)
        'engine': 'kiwix',          # Official kiwix-serve engine (no custom viewer page)
        'auto_unload_sec': 60,
        'allow_zim_download': True,
        'folders': _discover_default_folders(),
        'files': [],
        'admin_auth': {
            'enabled': False,
            'username': 'admin',
            'password_hash': '',
            'password_salt': '',
            'session_hours': 24,
        },
    }


def _is_within(path, parent):
    try:
        return os.path.normcase(os.path.commonpath([os.path.abspath(parent), os.path.abspath(path)])) == os.path.normcase(os.path.abspath(parent))
    except ValueError:
        return False


def _to_portable_path(raw_path):
    """Store paths inside KIT_ROOT as portable relative paths from ROOT so moving/copying never breaks Terra."""
    s = str(raw_path or '').strip()
    if not s:
        return ''
    ap = os.path.abspath(os.path.join(ROOT, s)) if not os.path.isabs(s) else os.path.abspath(s)
    if _is_within(ap, KIT_ROOT):
        try:
            rel = os.path.relpath(ap, ROOT).replace('\\', '/')
            return rel
        except ValueError:
            pass
    return ap


def _remap_moved_kit_path(raw_path, old_kit_root=''):
    """
    Resolve a saved folder/file path cleanly, automatically migrating paths when the user
    moves or copies the entire ZIM Maker Kit folder to a new directory or drive.
    """
    s = str(raw_path or '').strip()
    if not s:
        return '', False
    # Already portable relative path (e.g. 'library', '../luna/out', '../lilith/out')
    if not os.path.isabs(s):
        return os.path.abspath(os.path.join(ROOT, s)), False

    ap = os.path.abspath(s)

    # 1. If terra_config.json recorded a previous _kit_root that differs from current KIT_ROOT,
    #    remap any path that lived inside old_kit_root -> current KIT_ROOT (handles both MOVE and COPY!).
    if old_kit_root and os.path.normcase(os.path.abspath(old_kit_root)) != os.path.normcase(os.path.abspath(KIT_ROOT)):
        if _is_within(ap, old_kit_root):
            try:
                rel_from_old = os.path.relpath(ap, old_kit_root)
                remapped = os.path.abspath(os.path.join(KIT_ROOT, rel_from_old))
                return remapped, True
            except ValueError:
                pass

    # 2. Legacy absolute config migration (configs created before _kit_root / relative storage):
    #    Detect well-known kit internal subfolders from a moved/copied directory and remap to current kit.
    norm_s = ap.replace('\\', '/').lower().rstrip('/')
    if not _is_within(ap, KIT_ROOT):
        legacy_map = (
            ('/zim_library',        os.path.abspath(PRIMARY_ZIM_DIR)),
            ('/data/terra/library', os.path.abspath(LIBRARY_DIR)),
            ('/terra/library',      os.path.abspath(LIBRARY_DIR)),
            ('/data/luna/out',      os.path.abspath(os.path.join(os.path.dirname(ROOT), 'luna', 'out'))),
            ('/luna/out',           os.path.abspath(os.path.join(os.path.dirname(ROOT), 'luna', 'out'))),
            ('/data/lilith/out',    os.path.abspath(os.path.join(os.path.dirname(ROOT), 'lilith', 'out'))),
            ('/lilith/out',         os.path.abspath(os.path.join(os.path.dirname(ROOT), 'lilith', 'out'))),
        )
        for suffix, target in legacy_map:
            if norm_s.endswith(suffix):
                if os.path.isdir(target):
                    return target, True
    return ap, False


def _resolve_portable_path(raw_path):
    ap, _ = _remap_moved_kit_path(raw_path)
    return ap


def load_config():
    cfg = default_config()
    raw = None
    old_kit_root = ''
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                old_kit_root = str(raw.get('_kit_root') or '').strip()
                for k in ('host', 'port', 'lite_port', 'lite_enabled', 'http_guest_port', 'https', 'engine',
                          'auto_unload_sec', 'allow_zim_download', 'folders', 'files'):
                    if k in raw:
                        cfg[k] = raw[k]
                if isinstance(raw.get('admin_auth'), dict):
                    cfg['admin_auth'].update(raw['admin_auth'])
        except Exception:
            raw = None

    # Normalize & auto-migrate folders when the kit folder was moved or copied
    clean = []
    seen = set()
    migrated = False
    for f in (cfg.get('folders') or []):
        ap, did_remap = _remap_moved_kit_path(f, old_kit_root=old_kit_root)
        if did_remap:
            migrated = True
        if not ap:
            continue
        nc = os.path.normcase(ap)
        if nc not in seen:
            seen.add(nc)
            clean.append(ap)

    # Always ensure current kit's default folders exist if moved/migrated or if all saved folders vanished
    existing_cnt = sum(1 for d in clean if os.path.isdir(d))
    if not clean or existing_cnt == 0:
        clean = _discover_default_folders()
        migrated = True
    elif migrated:
        # Prune dead folders from previous location and make sure current kit folders are present
        clean = [d for d in clean if os.path.isdir(d)]
        seen = {os.path.normcase(d) for d in clean}
        for d in _discover_default_folders():
            nc = os.path.normcase(d)
            if nc not in seen:
                seen.add(nc)
                clean.append(d)
    # Always ensure PRIMARY_ZIM_DIR is included if it exists (explicit drop folder at kit root)
    if PRIMARY_ZIM_DIR and os.path.isdir(PRIMARY_ZIM_DIR):
        p_nc = os.path.normcase(os.path.abspath(PRIMARY_ZIM_DIR))
        if p_nc not in {os.path.normcase(d) for d in clean}:
            clean.insert(0, os.path.abspath(PRIMARY_ZIM_DIR))
    cfg['folders'] = clean

    clean_files = []
    seen_f = set()
    for f in (cfg.get('files') or []):
        ap, did_remap = _remap_moved_kit_path(f, old_kit_root=old_kit_root)
        if did_remap:
            migrated = True
        if not ap:
            continue
        nc = os.path.normcase(ap)
        if nc not in seen_f:
            seen_f.add(nc)
            clean_files.append(ap)
    cfg['files'] = clean_files

    cfg['port'] = int(cfg.get('port') or 8443)
    cfg['lite_port'] = max(1, min(65535, int(cfg.get('lite_port') or 8444)))
    cfg['lite_enabled'] = bool(cfg.get('lite_enabled', False))
    cfg['http_guest_port'] = max(0, min(65535, int(cfg.get('http_guest_port') or 0)))
    cfg['https'] = bool(cfg.get('https', False))
    cfg['allow_zim_download'] = bool(cfg.get('allow_zim_download', True))
    cfg['engine'] = 'kiwix'
    cfg['auto_unload_sec'] = max(0, int(cfg.get('auto_unload_sec') if cfg.get('auto_unload_sec') is not None else 60))

    # Persist portable relative paths automatically if we just migrated a moved/legacy config file
    if migrated and raw is not None and os.path.isfile(CONFIG_PATH):
        try:
            _write_config_file(cfg)
        except Exception:
            pass
    return cfg


def _write_config_file(cfg):
    to_save = dict(cfg)
    to_save['_kit_root'] = KIT_ROOT
    to_save['folders'] = [_to_portable_path(f) for f in (cfg.get('folders') or []) if f]
    to_save['files'] = [_to_portable_path(f) for f in (cfg.get('files') or []) if f]
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, 'w', encoding='utf-8') as fh:
        json.dump(to_save, fh, indent=2)
    if not IS_WIN:
        try:
            os.chmod(CONFIG_PATH, 0o600)
        except OSError:
            pass


def save_config(updates=None):
    cfg = load_config()
    if isinstance(updates, dict):
        if isinstance(updates.get('admin_auth'), dict):
            au = dict(updates['admin_auth'])
            pw = au.pop('password', None)
            if pw:
                h_hex, s_hex = hash_password(str(pw))
                au['password_hash'] = h_hex
                au['password_salt'] = s_hex
            if 'username' in au:
                au['username'] = str(au['username'] or 'admin').strip() or 'admin'
            if 'session_hours' in au:
                au['session_hours'] = max(1, min(720, int(au['session_hours'] or 24)))
            cfg['admin_auth'].update(au)
        for k, v in updates.items():
            if k != 'admin_auth':
                cfg[k] = v
    _write_config_file(cfg)
    return load_config()


def set_admin_credentials(username, password, enabled=True, session_hours=24):
    return save_config({
        'admin_auth': {
            'enabled': bool(enabled),
            'username': (username or 'admin').strip(),
            'password': password,
            'session_hours': session_hours,
        }
    })


def get_lan_ips():
    """
    Offline-first LAN IPv4 enumerator for true Sneakernet networks (no internet / no default gateway needed).
    Prioritizes Wi-Fi / LAN RFC 1918 addresses (192.168.x.x, 10.x.x.x, 172.16-31.x.x).
    """
    candidates = []
    # 1. Enumerate OS network interfaces directly via psutil (100% offline!)
    try:
        import psutil
        stats = {}
        try:
            stats = psutil.net_if_stats()
        except Exception:
            pass
        for ifname, addrs in psutil.net_if_addrs().items():
            st = stats.get(ifname)
            if st is not None and not st.isup:
                continue
            low_if = ifname.lower()
            is_virtual = any(tok in low_if for tok in (
                'vethernet', 'vmware', 'virtualbox', 'vbox', 'docker', 'wsl', 'hyper-v', 'loopback', 'bluetooth',
            ))
            for a in addrs:
                if a.family != socket.AF_INET:
                    continue
                ip = (a.address or '').strip()
                if not ip or ip.startswith('127.') or ip.startswith('169.254.'):
                    continue
                try:
                    ip_obj = ipaddress.ip_address(ip)
                except ValueError:
                    continue
                # Score: prefer real Wi-Fi/Ethernet 192.168 / 10 / 172.16 over virtual adapters
                score = 0
                if not is_virtual:
                    score += 50
                if any(tok in low_if for tok in ('wi-fi', 'wifi', 'wlan', 'wireless', 'wlp')):
                    score += 30
                elif any(tok in low_if for tok in ('ethernet', 'eth', 'enp', 'ens', 'en0', 'lan')):
                    score += 20
                if ip.startswith('192.168.'):
                    score += 15
                elif ip.startswith('10.'):
                    score += 12
                elif ip_obj.is_private:
                    score += 10
                candidates.append((score, ip, ifname))
    except Exception:
        pass

    # 2. Fallback UDP routing probe (works when internet/gateway exists & psutil absent)
    if not candidates:
        for target in (('192.168.1.1', 80), ('10.0.0.1', 80), ('8.8.8.8', 80)):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.settimeout(0.3)
                s.connect(target)
                ip = s.getsockname()[0]
                if ip and not ip.startswith('127.') and not ip.startswith('169.254.'):
                    candidates.append((10, ip, 'default'))
                    break
            except Exception:
                pass
            finally:
                try:
                    s.close()
                except Exception:
                    pass

    candidates.sort(key=lambda t: (-t[0], t[1]))
    seen = set()
    out = []
    for _, ip, _ in candidates:
        if ip not in seen:
            seen.add(ip)
            out.append(ip)
    return out


def get_lan_ip():
    ips = get_lan_ips()
    return ips[0] if ips else '127.0.0.1'


def _find_kiwix_tool(base_name):
    names = [f'{base_name}.exe', base_name] if IS_WIN else [base_name]
    search_dirs = [
        BIN_DIR,
        os.path.join(ROOT, 'bin'),
        ROOT,
        os.path.join(KIT_ROOT, 'Windows', 'bin'),
        os.path.join(KIT_ROOT, 'bin'),
        KIT_ROOT,
        os.path.join(os.path.dirname(KIT_ROOT), 'bin'),
        os.path.join(KIT_ROOT, '_bin_cache', 'kiwix'),
    ]
    seen = set()
    for d in search_dirs:
        if not d:
            continue
        nd = os.path.normcase(os.path.abspath(d))
        if nd in seen:
            continue
        seen.add(nd)
        for n in names:
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return p
    for n in names:
        w = shutil.which(n)
        if w:
            return w
    return None


def find_kiwix_serve():
    return _find_kiwix_tool('kiwix-serve')


def find_kiwix_manage():
    return _find_kiwix_tool('kiwix-manage')

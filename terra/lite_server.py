"""
terra/lite_server.py — Zero-JavaScript, Low-RAM Web UI Server for ZIM Archives.

Designed as an additive companion to official `kiwix-serve` (preserving all existing
JS Kiwix functionality untouched) for constrained browsers that fail on modern SPAs:
  - Rooted / legacy Smart TVs (e.g., 512 MB RAM LG webOS TVs)
  - E-ink readers, legacy Android/iOS browsers, NetSurf, Dillo, Links2, w3m, Lynx

Capabilities (100% server-rendered HTML, ZERO <script> tags in Terra Lite UI):
  - Video (Lilith, Luna Cinema M6, generic .mp4/.webm/.mkv):
      Paginated cards -> <video controls> + <track> subtitles + HTTP 206 Range streaming
      directly from libzim (256 KB chunked reads, zero full-file RAM copy) + M3U playlists.
  - Music / Audio (.m4a/.mp3/.ogg/.flac/.wav):
      Paginated track list -> <audio controls> + Prev/Next links + M3U playlist download.
  - PDF (Luna Documents M5, generic .pdf):
      Server-side 1-page-at-a-time rendering via bundled PyMuPDF (JPEG) with Prev/Next/Jump
      forms + extracted Text Mode + direct PDF download (no browser PDF plugin needed!).
  - Comics (.cbz/.zip & Luna M5 manga pages):
      1-page-at-a-time server-paginated image viewer so low-RAM TVs hold only 1 image at a time.
  - Web / Wiki / EPUB / Documents (Wikipedia, Luna M1-M5, generic Kiwix ZIMs):
      libzim title + fulltext search, HTML Lite sanitizer (strips scripts/heavy CSS/embeds,
      rewrites internal links, optional No-Images mode & text chunking) + Raw fallback.
  - Universal File Browser:
      Filterable by All / Video / Audio / PDF / Pages / Images / Other for any ZIM archive.
"""
import argparse
import collections
import hashlib
import html as html_mod
import io
import json
import mimetypes
import os
import posixpath
import re
import signal
import socket
import sys
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from . import config as C
except ImportError:
    import config as C

APP_NAME = 'Terra Lite (Non-JS / Low-RAM)'
APP_VERSION = '1.0.0'
STREAM_CHUNK = 262144  # 256 KiB streaming slices from libzim memoryview
ITEMS_PER_PAGE = 12
FILES_PER_PAGE = 40
MAX_CATALOG_BYTES = 8 * 1024 * 1024
MAX_HTML_SANITIZE_BYTES = 6 * 1024 * 1024
MAX_ARTICLE_CHUNK_CHARS = 45000
MAX_PDF_CACHE_ITEMS = 16
MAX_PDF_CACHE_BYTES = 16 * 1024 * 1024  # 16 MiB cap for rendered PDF page JPEGs
MAX_REDIRECT_HOPS = 8
# Keep native PDF work serialized across HTTP threads, including multiple Lite servers.
_PDF_LOCK = threading.Lock()


VIDEO_MIMES = ('video/',)
AUDIO_MIMES = ('audio/',)
IMAGE_MIMES = ('image/',)
VIDEO_EXTS = {'.mp4', '.m4v', '.webm', '.ogv', '.mkv', '.mov', '.ts', '.avi'}
AUDIO_EXTS = {'.mp3', '.m4a', '.ogg', '.oga', '.opus', '.flac', '.wav', '.aac'}
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.svg'}
COMIC_EXTS = {'.cbz', '.zip'}
COMIC_IMG_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp'}
PDF_EXTS = {'.pdf'}

_MOVIE_ASSIGN_RE = re.compile(r'window\.(LUNA_MOVIE_MANIFEST|LUNA_MANIFEST|MANIFEST)\s*=\s*')
_RANGE_RE = re.compile(r'^bytes=(\d*)-(\d*)$')
_SAFE_SLUG_RE = re.compile(r'[^a-zA-Z0-9._-]+')


def _esc(s):
    return html_mod.escape(str(s if s is not None else ''), quote=True)


def _qpath(path):
    """Percent-encode an internal ZIM path while keeping '/' separators."""
    return urllib.parse.quote(str(path or ''), safe='/')


def _query_number(raw, default=1):
    # Bound work before conversion. Some Unicode digits are not parseable by int().
    if not raw or len(raw) > 10 or not raw.isascii() or not raw.isdecimal():
        return default
    return int(raw)


def _fmt_bytes(n):
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        return '0 B'
    if n < 1024:
        return f'{n} B'
    for unit in ('KB', 'MB', 'GB', 'TB'):
        n /= 1024.0
        if n < 1024.0 or unit == 'TB':
            return f'{n:.1f} {unit}'
    return f'{n:.1f} TB'


def _fmt_dur(sec):
    try:
        sec = int(round(float(sec or 0)))
    except (TypeError, ValueError):
        return ''
    if sec <= 0:
        return ''
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m}:{s:02d}'


def _safe_filename(name, fallback='file'):
    base = os.path.basename(str(name or '').replace('\\', '/'))
    base = re.sub(r'[\r\n"\\;/<>:|?*]+', '_', base).strip(' .')
    return base or fallback


def _attachment_header(filename):
    """Give legacy clients an ASCII fallback and modern clients the original UTF-8 name."""
    name = _safe_filename(filename)
    ascii_name = re.sub(r'[^ -~]', '_', name)
    header = f'attachment; filename="{ascii_name}"'
    if name != ascii_name:
        header += "; filename*=UTF-8''" + urllib.parse.quote(name, safe='')
    return header


def _clean_zim_path(raw_path):
    """Normalize an archive path and reject traversal or null bytes."""
    if not isinstance(raw_path, str):
        return None
    s = raw_path.replace('\\', '/').lstrip('/')
    if '\x00' in s or not s:
        return None
    parts = []
    for seg in s.split('/'):
        if seg in ('', '.'):
            continue
        if seg == '..':
            return None
        parts.append(seg)
    return '/'.join(parts) if parts else None


def _guess_mime(path, zim_mime=''):
    zm = (zim_mime or '').split(';', 1)[0].strip().lower()
    if zm and zm != 'application/octet-stream':
        return zm
    ext = os.path.splitext((path or '').lower())[1]
    overrides = {
        '.mp4': 'video/mp4',
        '.m4v': 'video/mp4',
        '.webm': 'video/webm',
        '.mkv': 'video/x-matroska',
        '.avi': 'video/x-msvideo',
        '.ts': 'video/mp2t',
        '.m4a': 'audio/mp4',
        '.mp3': 'audio/mpeg',
        '.ogg': 'audio/ogg',
        '.opus': 'audio/opus',
        '.flac': 'audio/flac',
        '.wav': 'audio/wav',
        '.vtt': 'text/vtt',
        '.pdf': 'application/pdf',
        '.cbz': 'application/vnd.comicbook+zip',
        '.epub': 'application/epub+zip',
        '.webp': 'image/webp',
        '.svg': 'image/svg+xml',
        '.html': 'text/html',
        '.htm': 'text/html',
        '.css': 'text/css',
        '.js': 'application/javascript',
        '.json': 'application/json',
    }
    if ext in overrides:
        return overrides[ext]
    guessed, _ = mimetypes.guess_type(path or '')
    return guessed or zm or 'application/octet-stream'


def _classify_mime(path, mime):
    m = _guess_mime(path, mime).lower()
    ext = os.path.splitext((path or '').lower())[1]
    if m.startswith(VIDEO_MIMES) or ext in VIDEO_EXTS:
        return 'video'
    if m.startswith(AUDIO_MIMES) or ext in AUDIO_EXTS:
        return 'audio'
    if m == 'application/pdf' or ext in PDF_EXTS:
        return 'pdf'
    if m.startswith(IMAGE_MIMES) or ext in IMAGE_EXTS:
        return 'image'
    if m in ('text/html', 'application/xhtml+xml') or ext in ('.html', '.htm'):
        return 'html'
    if ext in COMIC_EXTS:
        return 'comic'
    return 'other'


def _lookup_entry(archive, path):
    """Exact entry lookup in a libzim Archive, following safe redirects."""
    clean = _clean_zim_path(path)
    if not clean:
        return None
    try:
        entry = archive.get_entry_by_path(clean)
    except KeyError:
        # Try with leading A/ or C/ only if exact failed? Keep exact first for ZIM v6,
        # and let libzim handle standard namespace resolution when exact matches.
        return None
    seen = {entry.path}
    hops = 0
    while entry.is_redirect and hops < MAX_REDIRECT_HOPS:
        entry = entry.get_redirect_entry()
        if entry.path in seen:
            return None
        seen.add(entry.path)
        hops += 1
    if entry.is_redirect:
        return None
    return entry


def _iter_entries(archive):
    if hasattr(archive, 'iter_by_path'):
        return archive.iter_by_path()
    return (archive.get_entry_by_id(i) for i in range(archive.entry_count))


def _parse_catalog(archive):
    """
    Detect ZIMS catalog (lilith, luna-movies, luna-documents, luna-wiki,
    luna-course, luna-mirror) without executing JS. Returns (layout, manifest_dict).
    """
    for fname in ('manifest.json', 'data.js'):
        entry = _lookup_entry(archive, fname)
        if entry is None:
            continue
        item = entry.get_item()
        if item.size > MAX_CATALOG_BYTES:
            continue
        try:
            text = bytes(item.content).decode('utf-8-sig', 'replace').strip()
            engine = 'json'
            if fname == 'data.js':
                m = _MOVIE_ASSIGN_RE.match(text)
                if not m:
                    continue
                var_name = m.group(1)
                if var_name == 'LUNA_MOVIE_MANIFEST':
                    engine = 'luna-movies'
                elif var_name == 'LUNA_MANIFEST':
                    engine = 'luna'
                else:
                    engine = 'lilith'
                text = text[m.end():].rstrip()
                if text.endswith(';'):
                    text = text[:-1].rstrip()
            obj = json.loads(text)
            if not isinstance(obj, dict):
                continue
        except (ValueError, RuntimeError):
            continue

        # Identify layout from manifest structure
        if isinstance(obj.get('movies'), list) and (
            engine == 'luna-movies' or obj.get('template') == 'movie_cinema'
        ):
            return 'luna-movies', obj
        if isinstance(obj.get('videos'), list) and (
            engine in ('lilith', 'json') and ('chipOrder' in obj or 'template' in obj or 'channel' in obj)
        ):
            return 'lilith', obj
        if isinstance(obj.get('lessons'), list) and 'slug' in obj:
            return 'luna-course', obj
        pages = obj.get('pages')
        if isinstance(pages, list) and pages and all(isinstance(p, dict) for p in pages[:5]):
            if 'ui_theme' in obj and all('format' in p for p in pages[:5]):
                return 'luna-documents', obj
            if all('orig_url' in p for p in pages[:5]):
                return 'luna-mirror', obj
            if 'categories' in obj and all('slug' in p for p in pages[:5]):
                return 'luna-wiki', obj
    return 'generic', None


def _parse_range_header(range_hdr, total_size):
    """
    Parse a single HTTP Range header -> (start, end) inclusive, or None if invalid.
    Returns ('unsatisfiable', None) when the range cannot be satisfied.
    """
    if not range_hdr or total_size <= 0:
        return None
    spec = range_hdr.strip()
    if ',' in spec:
        spec = spec.split(',', 1)[0].strip()
    m = _RANGE_RE.match(spec)
    if not m:
        return None
    s_str, e_str = m.group(1), m.group(2)
    if max(len(s_str), len(e_str)) > 20 or not (s_str or e_str):
        return ('unsatisfiable', None)
    if not s_str:
        # Suffix range: bytes=-N
        length = int(e_str)
        if length <= 0:
            return ('unsatisfiable', None)
        start = max(0, total_size - length)
        end = total_size - 1
    else:
        start = int(s_str)
        if start >= total_size:
            return ('unsatisfiable', None)
        end = int(e_str) if e_str else (total_size - 1)
        if end < start:
            return ('unsatisfiable', None)
        end = min(end, total_size - 1)
    return (start, end)


class _PDFPageCache:
    """Bounded LRU cache for server-rendered PDF page JPEG bytes."""

    def __init__(self, max_items=MAX_PDF_CACHE_ITEMS, max_bytes=MAX_PDF_CACHE_BYTES):
        self._lock = threading.Lock()
        self._data = collections.OrderedDict()
        self._bytes = 0
        self._max_items = max_items
        self._max_bytes = max_bytes

    def get(self, key):
        with self._lock:
            val = self._data.get(key)
            if val is not None:
                self._data.move_to_end(key)
            return val

    def put(self, key, val):
        sz = len(val)
        if sz > self._max_bytes:
            return
        with self._lock:
            old = self._data.pop(key, None)
            if old is not None:
                self._bytes -= len(old)
            self._data[key] = val
            self._bytes += sz
            while len(self._data) > self._max_items or self._bytes > self._max_bytes:
                _, evicted = self._data.popitem(last=False)
                self._bytes -= len(evicted)

    def clear(self):
        with self._lock:
            self._data.clear()
            self._bytes = 0


class ZimRecord:
    """Metadata + lazy libzim Archive handle for one discovered ZIM file."""

    def __init__(self, zid, path, size, mtime):
        self.zid = zid
        self.path = path
        self.filename = os.path.basename(path)
        self.size = size
        self.mtime = mtime
        self.cache_token = object()  # A late render from a replaced ZIM cannot populate its successor's cache.
        self._index_lock = threading.Lock()
        self.archive = None
        self.meta = {}
        self.layout = 'generic'
        self.manifest = None
        self.main_path = None
        self.entry_count = 0
        self.article_count = 0
        self.has_title_index = False
        self.has_fulltext_index = False
        self.has_illustration = False
        self.error = None
        self._loaded = False
        self._file_index = None  # lazy list of dicts for /files/

    @property
    def title(self):
        return (
            (self.manifest or {}).get('title')
            or self.meta.get('Title')
            or self.meta.get('Name')
            or os.path.splitext(self.filename)[0]
        )

    @property
    def description(self):
        return (
            (self.manifest or {}).get('subtitle')
            or self.meta.get('Description')
            or ''
        )

    @property
    def type_badge(self):
        return {
            'lilith': 'Video / Audio',
            'luna-movies': 'Movies',
            'luna-documents': 'Books / PDF',
            'luna-wiki': 'Wiki / Web',
            'luna-course': 'Course',
            'luna-mirror': 'Web Mirror',
            'generic': 'ZIM Archive',
        }.get(self.layout, 'ZIM Archive')

    def item_count(self):
        if self.manifest:
            for k in ('videos', 'movies', 'pages', 'lessons'):
                if isinstance(self.manifest.get(k), list):
                    return len(self.manifest[k])
        return self.article_count or self.entry_count

    def ensure_loaded(self):
        if self._loaded and self.archive is not None:
            return self.archive
        from libzim.reader import Archive
        arch = Archive(self.path)
        self.archive = arch
        self.entry_count = arch.entry_count
        self.article_count = arch.article_count
        self.has_title_index = bool(arch.has_title_index)
        self.has_fulltext_index = bool(arch.has_fulltext_index)
        if arch.has_main_entry:
            try:
                self.main_path = arch.main_entry.get_item().path
            except (KeyError, RuntimeError):
                self.main_path = None
        for k in ('Name', 'Title', 'Description', 'Language', 'Creator', 'Publisher', 'Date'):
            if k in arch.metadata_keys:
                try:
                    mi = arch.get_metadata_item(k)
                    if mi.size <= 65536:
                        self.meta[k] = bytes(mi.content).decode('utf-8', 'replace').strip()
                except (KeyError, RuntimeError):
                    pass
        try:
            self.has_illustration = bool(arch.get_illustrations_info())
        except RuntimeError:
            self.has_illustration = False
        self.layout, self.manifest = _parse_catalog(arch)
        self._loaded = True
        return arch

    def get_file_index(self, max_entries=15000):
        """Build a lightweight cached file inventory for /files/ without reading blobs."""
        if self._file_index is not None:
            return self._file_index
        with self._index_lock:
            if self._file_index is None:
                self._file_index = self._build_file_index(max_entries)
            return self._file_index

    def _build_file_index(self, max_entries):
        arch = self.ensure_loaded()
        rows = []
        for idx, ent in enumerate(_iter_entries(arch)):
            if idx >= max_entries:
                break
            if ent.is_redirect:
                continue
            try:
                it = ent.get_item()
                path = ent.path
                mime = _guess_mime(path, it.mimetype)
                kind = _classify_mime(path, mime)
                rows.append({
                    'path': path,
                    'title': ent.title or os.path.basename(path),
                    'mime': mime,
                    'kind': kind,
                    'size': int(it.size),
                })
            except RuntimeError:
                continue
        return rows

    def close(self):
        self.archive = None
        self._loaded = False
        self._file_index = None


class ZimRegistry:
    """Thread-safe auto-refreshing registry of discovered ZIM archives."""

    def __init__(self, extra_dirs=None, only_dir=None, refresh_sec=3.0):
        self.extra_dirs = list(extra_dirs or [])
        self.only_dir = only_dir
        self.refresh_sec = float(refresh_sec)
        self._lock = threading.RLock()
        self._records = {}  # zid -> ZimRecord
        self._order = []
        self._last_fp = None
        self._last_scan = 0.0
        self.low_memory = os.environ.get('ZIMS_LOW_MEMORY') == '1'
        self.pdf_cache = (_PDFPageCache(max_items=4, max_bytes=4 * 1024 * 1024)
                          if self.low_memory else _PDFPageCache())

    def _discover(self):
        try:
            from . import server as terra_server
        except ImportError:
            import server as terra_server
        return terra_server.discover_zim_files(extra_dirs=self.extra_dirs, only_dir=self.only_dir)

    def refresh(self, force=False):
        now = time.monotonic()
        with self._lock:
            if not force and (now - self._last_scan) < self.refresh_sec and self._last_fp is not None:
                return
            self._last_scan = now
            paths = self._discover()
            fp = []
            stats = {}
            for p in paths:
                try:
                    st = os.stat(p)
                    nc = os.path.normcase(os.path.abspath(p))
                    fp.append((nc, st.st_size, st.st_mtime_ns))
                    stats[nc] = (p, st.st_size, st.st_mtime_ns)
                except OSError:
                    continue
            fp = tuple(fp)
            if fp == self._last_fp and not force:
                return

            # Reuse unchanged open records, close removed/modified ones immediately
            old_by_path = {os.path.normcase(r.path): r for r in self._records.values()}
            new_records = {}
            new_order = []
            used_ids = set()

            for nc, (p, sz, mt) in stats.items():
                stem = os.path.splitext(os.path.basename(p))[0]
                base_id = _SAFE_SLUG_RE.sub('_', stem).strip('_.-').lower()[:48] or 'archive'
                zid = base_id
                if zid in used_ids:
                    h = hashlib.sha256(nc.encode('utf-8', 'replace')).hexdigest()[:6]
                    zid = f'{base_id}_{h}'
                used_ids.add(zid)

                old = old_by_path.pop(nc, None)
                if old is not None and old.size == sz and old.mtime == mt:
                    old.zid = zid
                    rec = old
                else:
                    if old is not None:
                        old.close()
                    rec = ZimRecord(zid, p, sz, mt)
                    try:
                        rec.ensure_loaded()
                    except Exception as exc:
                        rec.error = str(exc)
                new_records[zid] = rec
                new_order.append(zid)

            for stale in old_by_path.values():
                stale.close()

            self._records = new_records
            self._order = new_order
            self._last_fp = fp
            self.pdf_cache.clear()

    def list_records(self):
        self.refresh()
        with self._lock:
            return [self._records[z] for z in self._order if z in self._records]

    def get(self, zid):
        self.refresh()
        with self._lock:
            rec = self._records.get(zid)
            if rec is None:
                return None
            if rec.archive is None and rec.error is None:
                try:
                    rec.ensure_loaded()
                except Exception as exc:
                    rec.error = str(exc)
            return rec

    def close_all(self):
        with self._lock:
            for r in self._records.values():
                r.close()
            self._records.clear()
            self._order.clear()
            self._last_fp = None
            self.pdf_cache.clear()


# ---------------------------------------------------------------------------
# HTML Rendering Helpers (100% Zero-JS, Low-RAM TV Friendly)
# ---------------------------------------------------------------------------

_BASE_CSS = """
body{margin:0;padding:0;font-family:sans-serif;font-size:18px;line-height:1.5}
body.dark{background:#11141a;color:#eef2f7}
body.light{background:#f7f7f5;color:#1a1c20}
a{color:#66b3ff;text-decoration:none}
body.light a{color:#0b57d0}
a:focus,button:focus,input:focus{outline:3px solid #f59e0b;outline-offset:2px}
.top{padding:12px 16px;border-bottom:1px solid #2b3240;background:#181d26}
body.light .top{background:#fff;border-bottom-color:#d8dce3}
.top a.brand{font-weight:bold;font-size:20px;margin-right:16px}
.nav{display:inline-block;margin:4px 10px 4px 0}
.wrap{max-width:1100px;margin:0 auto;padding:14px 16px}
.bar{margin:10px 0 14px;padding:10px 12px;background:#181d26;border:1px solid #2b3240;border-radius:6px}
body.light .bar{background:#fff;border-color:#d8dce3}
input[type=text],input[type=number],select{font-size:17px;padding:7px 10px;border:1px solid #445066;border-radius:4px;background:#0e1116;color:#eef2f7}
body.light input[type=text],body.light input[type=number],body.light select{background:#fff;color:#111;border-color:#b8c0cc}
.btn,button{display:inline-block;font-size:16px;padding:7px 13px;border-radius:4px;border:1px solid #3c485e;background:#232b3a;color:#eef2f7;cursor:pointer;margin:2px 4px 2px 0}
body.light .btn,body.light button{background:#eef1f6;color:#111;border-color:#b8c0cc}
.btn.pri,button.pri{background:#1d64c8;border-color:#2c7be5;color:#fff}
.btn.on{background:#0f766e;border-color:#14b8a6;color:#fff}
.card{padding:12px 14px;margin:10px 0;background:#181d26;border:1px solid #2b3240;border-radius:6px;overflow:hidden}
body.light .card{background:#fff;border-color:#d8dce3}
.thumb{float:left;width:160px;max-height:110px;object-fit:cover;margin:0 14px 6px 0;border-radius:4px;background:#000}
.poster{float:left;width:105px;max-height:155px;object-fit:cover;margin:0 14px 6px 0;border-radius:4px;background:#000}
.badge{display:inline-block;font-size:13px;padding:2px 8px;border-radius:4px;background:#273247;color:#9fd0ff;margin-right:6px;vertical-align:middle}
body.light .badge{background:#e5eefc;color:#0b57d0}
.mut{color:#9aa6ba;font-size:15px}
body.light .mut{color:#556070}
.pager{margin:16px 0;padding:10px 0;border-top:1px solid #2b3240}
.stage{background:#000;text-align:center;margin:10px 0;border-radius:6px;overflow:hidden}
video{width:100%;max-height:72vh;background:#000}
video::cue{background:rgba(0,0,0,0.78);color:#fff;font-size:1.15em}
audio{width:100%;margin:10px 0}
.pageimg{display:block;max-width:100%;height:auto;margin:10px auto;border:1px solid #2b3240;background:#fff}
.article{padding:14px 16px;background:#161b23;border:1px solid #2b3240;border-radius:6px;word-wrap:break-word;overflow-wrap:anywhere}
body.light .article{background:#fff;border-color:#d8dce3}
.article img{max-width:100%;height:auto}
table.tbl{width:100%;border-collapse:collapse;font-size:16px}
table.tbl th,table.tbl td{text-align:left;padding:8px 10px;border-bottom:1px solid #2b3240}
body.light table.tbl th,body.light table.tbl td{border-bottom-color:#d8dce3}
pre.txt{white-space:pre-wrap;word-wrap:break-word;font-family:sans-serif;font-size:17px;line-height:1.6}
.chips{margin:8px 0}
.chips a{display:inline-block;padding:4px 10px;margin:3px 4px 3px 0;border-radius:4px;border:1px solid #354155;font-size:15px}
.chips a.on{background:#1d64c8;color:#fff;border-color:#2c7be5}
"""


def _qs_update(base_path, params, **updates):
    merged = {}
    for k, v in params.items():
        if v not in (None, ''):
            merged[k] = str(v)
    for k, v in updates.items():
        if v in (None, ''):
            merged.pop(k, None)
        else:
            merged[k] = str(v)
    if not merged:
        return base_path
    return base_path + '?' + urllib.parse.urlencode(merged)


def _render_shell(title, body_html, *, crumbs=None, theme='dark', kiwix_url='', cur_path='/', cur_params=None):
    cur_params = cur_params or {}
    tcls = 'light' if theme == 'light' else 'dark'
    other_theme = 'dark' if tcls == 'light' else 'light'
    theme_label = 'Dark' if tcls == 'light' else 'Light'
    theme_href = _qs_update(cur_path, cur_params, theme=other_theme)

    crumb_parts = ['<a class="brand" href="' + _esc(_qs_update('/', {'theme': theme if theme != 'dark' else None})) + '">Terra Lite</a>']
    for label, href in (crumbs or []):
        if href:
            crumb_parts.append(f'<span class="nav">/ <a href="{_esc(href)}">{_esc(label)}</a></span>')
        else:
            crumb_parts.append(f'<span class="nav">/ {_esc(label)}</span>')

    right_links = [f'<a class="btn" href="{_esc(theme_href)}">{theme_label}</a>']
    if kiwix_url:
        right_links.append(f'<a class="btn" href="{_esc(kiwix_url)}">Full Kiwix (JS)</a>')

    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{_esc(title)} — Terra Lite</title>'
        f'<style>{_BASE_CSS}</style></head>'
        f'<body class="{tcls}">'
        '<div class="top">'
        f'{"".join(crumb_parts)} '
        f'<span style="float:right">{"".join(right_links)}</span>'
        '<div style="clear:both"></div></div>'
        f'<div class="wrap">{body_html}</div>'
        '</body></html>'
    ).encode('utf-8')


def _render_pager(base_path, params, page, total_pages, total_items):
    if total_pages <= 1:
        return f'<div class="pager mut">Showing all {total_items} item(s).</div>'
    parts = [f'<div class="pager">Page <b>{page}</b> of <b>{total_pages}</b> ({total_items} items) &nbsp; ']
    if page > 1:
        parts.append(f'<a class="btn" href="{_esc(_qs_update(base_path, params, page=1))}">&laquo; First</a>')
        parts.append(f'<a class="btn pri" href="{_esc(_qs_update(base_path, params, page=page - 1))}">&lsaquo; Prev</a>')
    if page < total_pages:
        parts.append(f'<a class="btn pri" href="{_esc(_qs_update(base_path, params, page=page + 1))}">Next &rsaquo;</a>')
        parts.append(f'<a class="btn" href="{_esc(_qs_update(base_path, params, page=total_pages))}">Last &raquo;</a>')
    parts.append('</div>')
    return ''.join(parts)


# ---------------------------------------------------------------------------
# HTML Sanitizer for Low-RAM / Non-JS Web & Wiki Reading
# ---------------------------------------------------------------------------

def _rewrite_zim_url(raw_url, zid, cur_dir, mode_params):
    """Rewrite a relative link/asset inside an HTML ZIM article into a Terra Lite URL."""
    if not raw_url:
        return raw_url
    u = raw_url.strip()
    if not u or u.startswith(('#', 'mailto:', 'tel:', 'data:')):
        return u
    low = u.lower()
    if low.startswith(('javascript:', 'vbscript:')):
        return '#'
    if low.startswith(('http://', 'https://', '//')):
        return u  # external link untouched (never fetched by server)

    # Split fragment and query
    frag = ''
    if '#' in u:
        u, frag = u.split('#', 1)
        frag = '#' + frag
    if '?' in u:
        u, _q = u.split('?', 1)

    if u.startswith('/'):
        target = _clean_zim_path(u)
    else:
        joined = posixpath.normpath(posixpath.join(cur_dir, u))
        target = _clean_zim_path(joined)
    if not target:
        return '#'

    ext = os.path.splitext(target.lower())[1]
    if ext in PDF_EXTS:
        return _qs_update(f'/z/{zid}/pdf/{_qpath(target)}', mode_params)
    if ext in VIDEO_EXTS or ext in AUDIO_EXTS:
        return _qs_update(f'/z/{zid}/media/{_qpath(target)}', mode_params)
    if ext in COMIC_EXTS:
        return _qs_update(f'/z/{zid}/comic/{_qpath(target)}', mode_params)
    if ext in ('.html', '.htm', ''):
        return _qs_update(f'/z/{zid}/page/{_qpath(target)}', mode_params) + frag
    return f'/z/{zid}/raw/{_qpath(target)}' + frag


def _sanitize_html_for_lite(raw_bytes, zid, cur_path, *, keep_images=True, theme='dark', chunk=1):
    """
    Sanitize an HTML entry from a ZIM into ultra-light, zero-JS HTML suitable for
    512 MB TV browsers. Returns (page_title, clean_html, total_chunks).
    """
    from lxml import html as LH
    from lxml import etree

    text = raw_bytes[:MAX_HTML_SANITIZE_BYTES].decode('utf-8', 'replace')
    try:
        doc = LH.fromstring(text)
    except Exception:
        escaped = _esc(text[:MAX_ARTICLE_CHUNK_CHARS])
        return os.path.basename(cur_path), f'<pre class="txt">{escaped}</pre>', 1

    title_el = doc.find('.//title')
    page_title = (title_el.text_content().strip() if title_el is not None else '') or os.path.basename(cur_path)

    body = doc.find('.//body')
    root = body if body is not None else doc

    # Unwrap <noscript> so lazy-loaded fallback images/content appear without JS
    for ns in list(root.iter('noscript')):
        try:
            inner = LH.fragments_fromstring(ns.text_content() if len(ns) == 0 else ''.join(
                etree.tostring(c, encoding='unicode') for c in ns
            ))
            parent = ns.getparent()
            if parent is not None:
                idx = list(parent).index(ns)
                for frag in inner:
                    if isinstance(frag, str):
                        continue
                    parent.insert(idx, frag)
                    idx += 1
                parent.remove(ns)
        except Exception:
            pass

    # Strip heavy / unsafe / JS-only elements
    drop_tags = ('script', 'style', 'iframe', 'object', 'embed', 'canvas', 'svg', 'template', 'link', 'meta')
    for tag in drop_tags:
        for el in list(root.iter(tag)):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)

    cur_dir = posixpath.dirname(cur_path)
    mode_params = {}
    if theme != 'dark':
        mode_params['theme'] = theme
    if not keep_images:
        mode_params['img'] = '0'

    for el in list(root.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.lower()
        # Strip inline event handlers and heavy inline styles/srcset
        for attr in list(el.attrib.keys()):
            al = attr.lower()
            if al.startswith('on') or al in ('style', 'srcset', 'integrity', 'crossorigin'):
                del el.attrib[attr]

        if tag == 'img':
            if not keep_images:
                alt = (el.get('alt') or '').strip()
                parent = el.getparent()
                if parent is not None:
                    span = etree.Element('span')
                    span.set('class', 'mut')
                    span.text = f' [Image: {alt}] ' if alt else ''
                    span.tail = el.tail
                    parent.replace(el, span)
                continue
            src = el.get('src') or el.get('data-src') or ''
            if src:
                el.set('src', _rewrite_zim_url(src, zid, cur_dir, mode_params))
            el.set('loading', 'lazy')
        elif tag == 'a':
            href = el.get('href')
            if href:
                el.set('href', _rewrite_zim_url(href, zid, cur_dir, mode_params))
        elif tag in ('video', 'audio', 'source', 'track'):
            if tag in ('video', 'audio'):
                el.set('controls', 'controls')
                el.set('preload', 'metadata')
            for a_name in ('src', 'poster'):
                val = el.get(a_name)
                if val:
                    # Media sources always go to /raw/
                    clean_m = _clean_zim_path(
                        val if val.startswith('/') else posixpath.normpath(posixpath.join(cur_dir, val.split('#', 1)[0].split('?', 1)[0]))
                    )
                    if clean_m:
                        el.set(a_name, f'/z/{zid}/raw/{_qpath(clean_m)}')

    # Serialize children of body
    parts = []
    if root.text and root.text.strip():
        parts.append(_esc(root.text))
    for child in root:
        parts.append(etree.tostring(child, encoding='unicode', method='html'))
    full_html = ''.join(parts)

    # Chunk huge articles at block boundaries so 512 MB TV browsers never OOM
    if len(full_html) <= MAX_ARTICLE_CHUNK_CHARS:
        return page_title, full_html, 1

    chunks = []
    pos = 0
    n = len(full_html)
    while pos < n:
        end = min(n, pos + MAX_ARTICLE_CHUNK_CHARS)
        if end < n:
            cut = -1
            for marker in ('</p>', '</div>', '</section>', '</h2>', '</h3>', '</table>', '</ul>', '<br>'):
                found = full_html.rfind(marker, pos + MAX_ARTICLE_CHUNK_CHARS // 2, end)
                if found > cut:
                    cut = found + len(marker)
            if cut > pos:
                end = cut
        chunks.append(full_html[pos:end])
        pos = end

    total_chunks = max(1, len(chunks))
    idx = max(1, min(total_chunks, int(chunk or 1))) - 1
    return page_title, chunks[idx], total_chunks


# ---------------------------------------------------------------------------
# Subtitle Helpers (Zero-JS Track Switcher + Smart-TV-Safe WebVTT Cleaner)
# ---------------------------------------------------------------------------

_VTT_CUE_TIME_RE = re.compile(
    r'^(\d{1,2}:)?(\d{2}:\d{2})[.,](\d{3})\s*-->\s*(\d{1,2}:)?(\d{2}:\d{2})[.,](\d{3})(.*)$'
)
_VTT_INLINE_TAG_RE = re.compile(r'<\d{2}:\d{2}:\d{2}\.\d{3}>|</?c(?:\.[^>]*)?>|\{\\[^}]*\}')


def _clean_vtt_for_tv(raw_bytes):
    """
    Normalize .vtt or .srt into clean, strict WebVTT compatible with legacy Smart TV
    browsers (LG webOS WebKit/Blink): strips YouTube inline <c>/<timestamp> karaoke tags,
    ASS {\\an8} overrides, and cue positioning settings that break older VTT parsers.
    """
    text = raw_bytes.decode('utf-8-sig', 'replace').replace('\r\n', '\n').replace('\r', '\n')
    out = ['WEBVTT', '']
    lines = text.split('\n')
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].strip()
        m = _VTT_CUE_TIME_RE.match(line)
        if not m:
            i += 1
            continue
        h1 = (m.group(1) or '00:')
        if len(h1) == 2:
            h1 = '0' + h1
        h2 = (m.group(4) or '00:')
        if len(h2) == 2:
            h2 = '0' + h2
        ts_line = f'{h1}{m.group(2)}.{m.group(3)} --> {h2}{m.group(5)}.{m.group(6)}'
        i += 1
        cue_lines = []
        while i < n and lines[i].strip() != '':
            cleaned = _VTT_INLINE_TAG_RE.sub('', lines[i]).strip()
            if cleaned and (not cue_lines or cleaned != cue_lines[-1]):
                cue_lines.append(cleaned)
            i += 1
        if cue_lines:
            out.append(ts_line)
            out.extend(cue_lines)
            out.append('')
    return ('\n'.join(out).rstrip() + '\n').encode('utf-8')


def _extract_vtt_transcript(raw_bytes, max_chars=40000):
    """Extract clean readable plain text from a VTT/SRT subtitle file."""
    text = _clean_vtt_for_tv(raw_bytes).decode('utf-8', 'replace')
    lines = []
    prev = ''
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s == 'WEBVTT' or '-->' in s:
            continue
        s = re.sub(r'<[^>]+>', '', s).strip()
        if s and s != prev:
            lines.append(s)
            prev = s
    return '\n'.join(lines)[:max_chars]


def _collect_sub_tracks(rec, item_dict=None, media_path=''):
    """Collect verified subtitle tracks from subTracks, subs, or archive sidecars."""
    arch = rec.ensure_loaded()
    raw_tracks = []
    if isinstance(item_dict, dict):
        for key in ('subTracks', 'subs'):
            vals = item_dict.get(key)
            if not isinstance(vals, list):
                continue
            for item in vals:
                if isinstance(item, dict) and item.get('file'):
                    raw_tracks.append({
                        'lang': str(item.get('lang') or 'en').strip() or 'en',
                        'label': str(item.get('label') or item.get('lang') or 'Sub').strip() or 'Sub',
                        'file': str(item.get('file')).strip(),
                    })
                elif isinstance(item, str) and item.strip() and item_dict.get('id'):
                    lang = item.strip()
                    raw_tracks.append({
                        'lang': lang,
                        'label': lang.upper(),
                        'file': f'subs/{item_dict["id"]}.{lang}.vtt',
                    })

    # Fallback: discover sidecar .vtt/.srt matching media filename stem
    if not raw_tracks and media_path:
        stem = os.path.splitext(os.path.basename(media_path))[0].lower()
        if stem:
            for f in rec.get_file_index():
                low = f['path'].lower()
                if not low.endswith(('.vtt', '.srt')):
                    continue
                bname = os.path.basename(low)
                if bname.startswith(stem + '.') or bname == stem + '.vtt' or bname == stem + '.srt':
                    raw_tracks.append({
                        'lang': 'und',
                        'label': os.path.splitext(os.path.basename(f['path']))[0],
                        'file': f['path'],
                    })

    seen = set()
    verified = []
    for t in raw_tracks:
        clean_f = _clean_zim_path(t['file'])
        if not clean_f or clean_f in seen:
            continue
        if _lookup_entry(arch, clean_f) is None:
            continue
        seen.add(clean_f)
        verified.append({'lang': t['lang'], 'label': t['label'], 'file': clean_f})
    return verified


def _select_sub_index(tracks, sub_param):
    """Resolve active subtitle index (or None when off / no tracks)."""
    if not tracks:
        return None
    sp = (sub_param or '').strip().lower()
    if sp == 'off':
        return None
    idx = _query_number(sp, -1)
    if 0 <= idx < len(tracks):
        return idx
    # Smart default: prefer non-auto en/id track, else first track
    for pref in ('en', 'id'):
        for i, t in enumerate(tracks):
            if t['lang'].lower() == pref and 'auto' not in t['label'].lower():
                return i
    for pref in ('en', 'id'):
        for i, t in enumerate(tracks):
            if t['lang'].lower().startswith(pref):
                return i
    return 0


def _build_subtitle_ui(rec, tracks, page_path, qs, base_params):
    """Build (active_track_html, subtitle_selector_bar_html, transcript_html) with zero JS."""
    if not tracks:
        return '', '', ''
    active_idx = _select_sub_index(tracks, qs.get('sub'))
    show_tr = qs.get('tr') == '1'
    cur_p = dict(base_params)
    if qs.get('sub'):
        cur_p['sub'] = qs['sub']
    if show_tr:
        cur_p['tr'] = '1'

    track_html = ''
    transcript_html = ''
    active_file = ''
    if active_idx is not None:
        t = tracks[active_idx]
        active_file = t['file']
        vtt_url = f'/z/{rec.zid}/vtt/{_qpath(active_file)}'
        track_html = (
            f'<track kind="subtitles" label="{_esc(t["label"])}" '
            f'srclang="{_esc(t["lang"])}" src="{_esc(vtt_url)}" default>'
        )
        if show_tr:
            ent = _lookup_entry(rec.ensure_loaded(), active_file)
            if ent is not None:
                sub_item = ent.get_item()
                with sub_item.content as view:
                    tr_txt = _extract_vtt_transcript(bytes(view[:MAX_CATALOG_BYTES]))
                transcript_html = (
                    f'<div class="card"><h3>Subtitle Transcript ({_esc(t["label"])})</h3>'
                    f'<pre class="txt">{_esc(tr_txt or "(Empty subtitle track)")}</pre></div>'
                )

    btns = [
        '<div class="bar"><b>Subtitles / CC:</b> ',
        f'<a class="btn{" on" if active_idx is None else ""}" href="{_esc(_qs_update(page_path, cur_p, sub="off", tr=None))}">Off</a>',
    ]
    for i, t in enumerate(tracks):
        lbl = t['label']
        if len(lbl) > 22:
            lbl = lbl[:20] + '…'
        # Make generic luna_up_* labels friendlier with track number
        if lbl.lower().startswith('luna_up_'):
            lbl = f'Track {i + 1}'
        btns.append(
            f'<a class="btn{" on" if active_idx == i else ""}" '
            f'href="{_esc(_qs_update(page_path, cur_p, sub=str(i)))}">{_esc(lbl)}</a>'
        )
    if active_file:
        btns.append(
            f' <a class="btn{" on" if show_tr else ""}" '
            f'href="{_esc(_qs_update(page_path, cur_p, sub=str(active_idx), tr=(None if show_tr else "1")))}">'
            f'{"Hide Transcript" if show_tr else "Read Transcript"}</a>'
        )
        btns.append(f' <a class="btn" href="/z/{_esc(rec.zid)}/vtt/{_esc(_qpath(active_file))}?dl=1">Save .vtt</a>')
    btns.append('</div>')
    return track_html, ''.join(btns), transcript_html


# ---------------------------------------------------------------------------
# PDF & Comic Helpers
# ---------------------------------------------------------------------------

def _pdf_page_info(view, page_num=1, extract_text=False):
    """Return page count, text and whether page images are available."""
    try:
        import pymupdf
    except ImportError:
        # Source installs ship pypdf. Always extract the requested page in text-only mode.
        from pypdf import PdfReader
        with io.BufferedReader(_ZimBuffer(view)) as stream:
            reader = PdfReader(stream)
            try:
                total = len(reader.pages)
                idx = max(1, min(total, int(page_num or 1))) - 1
                text = (reader.pages[idx].extract_text() or '') if total else ''
                return total, text, False
            finally:
                reader.close()

    with pymupdf.open(stream=view, filetype='pdf') as doc:
        total = len(doc)
        if total == 0:
            return 0, '', True
        idx = max(1, min(total, int(page_num or 1))) - 1
        txt = doc[idx].get_text('text') if extract_text else ''
        return total, txt, True


def _pdf_render_page_jpeg(view, page_num=1, target_width=960, low_memory=False):
    import pymupdf
    with pymupdf.open(stream=view, filetype='pdf') as doc:
        total = len(doc)
        if total == 0:
            return None
        idx = max(1, min(total, int(page_num or 1))) - 1
        page = doc[idx]
        w, h = max(1, page.rect.width), max(1, page.rect.height)
        # A minimum zoom can allocate a huge pixmap on scans, posters and engineering drawings.
        max_pixels = 2_000_000 if low_memory else 4_000_000
        scale = min(2.5, target_width / w, 4096 / h, (max_pixels / (w * h)) ** 0.5)
        pix = page.get_pixmap(
            matrix=pymupdf.Matrix(scale, scale),
            colorspace=pymupdf.csRGB,
            alpha=False,
        )
        # Encode the native RGB pixmap directly, without another RGB buffer in Pillow.
        return pix.tobytes('jpeg', jpg_quality=82)


def _natural_sort_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', s)]


class _ZimBuffer(io.RawIOBase):
    """Seek over a borrowed libzim memoryview without copying the whole document."""

    def __init__(self, view):
        self.view = view
        self.pos = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: len(self.view)}[whence]
        if base + offset < 0:
            raise OSError('Negative seek')
        self.pos = base + offset
        return self.pos

    def readinto(self, buf):
        chunk = self.view[self.pos:self.pos + len(buf)]
        buf[:len(chunk)] = chunk.cast('B')  # libzim exports char, BufferedReader expects unsigned bytes.
        self.pos += len(chunk)
        return len(chunk)


def _comic_list_pages(zf):
    names = [
        n for n in zf.namelist()
        if not n.endswith('/')
        and not os.path.basename(n).startswith('.')
        and '__MACOSX' not in n
        and os.path.splitext(n.lower())[1] in COMIC_IMG_EXTS
    ]
    return sorted(names, key=_natural_sort_key)


def _comic_read_page(view, page_num=1):
    with io.BufferedReader(_ZimBuffer(view)) as stream, zipfile.ZipFile(stream) as zf:
        names = _comic_list_pages(zf)
        if page_num is None:
            return None, None, len(names)
        if not names:
            return None, None, 0
        idx = max(1, min(len(names), int(page_num or 1))) - 1
        name = names[idx]
        return zf.read(name), _guess_mime(name), len(names)


# ---------------------------------------------------------------------------
# HTTP Request Handler
# ---------------------------------------------------------------------------

def make_lite_handler(registry, kiwix_url_fn=None):
    """Build a ThreadingHTTPServer handler class bound to `registry`."""

    class TerraLiteHandler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *args):
            pass

        def _safe_host_header(self, default='127.0.0.1'):
            raw = (self.headers.get('Host') or '').strip()
            if not raw or any(c in raw for c in ('\r', '\n', ' ', '\t', '/', '@', '\\')):
                return default
            return raw

        def _kiwix_url(self):
            if not kiwix_url_fn:
                return ''
            host = self._safe_host_header().split(':', 1)[0].strip() or '127.0.0.1'
            return kiwix_url_fn(host)

        def _send_bytes(self, data, content_type, status=200, extra_headers=None, head_only=False):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            for k, v in (extra_headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if not head_only and data:
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass

        def _send_html(self, title, body_html, *, crumbs=None, theme='dark', cur_path='/', cur_params=None, status=200, head_only=False):
            page = _render_shell(
                title, body_html, crumbs=crumbs, theme=theme,
                kiwix_url=self._kiwix_url(), cur_path=cur_path, cur_params=cur_params,
            )
            self._send_bytes(
                page, 'text/html; charset=utf-8', status=status,
                extra_headers={
                    'Cache-Control': 'no-cache',
                    'Content-Security-Policy': "default-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'; script-src 'none'; object-src 'none'; base-uri 'self'",
                },
                head_only=head_only,
            )

        def _stream_zim_item(self, item, path, *, download=False, head_only=False):
            """Stream a libzim item with full HTTP 206 Partial Content Range support."""
            total = int(item.size)
            mime = _guess_mime(path, item.mimetype)
            if mime.startswith('text/') and 'charset=' not in mime:
                mime += '; charset=utf-8'

            range_hdr = self.headers.get('Range')
            parsed = _parse_range_header(range_hdr, total) if range_hdr else None
            if parsed == ('unsatisfiable', None):
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{total}')
                self.send_header('Content-Length', '0')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                return

            if parsed is not None:
                start, end = parsed
                length = (end - start) + 1
                self.send_response(206)
                self.send_header('Content-Range', f'bytes {start}-{end}/{total}')
            else:
                start, end = 0, max(0, total - 1)
                length = total
                self.send_response(200)

            self.send_header('Content-Type', mime)
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Length', str(length))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Cache-Control', 'public, max-age=3600')
            if download:
                self.send_header('Content-Disposition', _attachment_header(path))
            self.end_headers()

            if head_only or length <= 0:
                return

            # Stream in 256 KiB slices directly from libzim memoryview (no full copy in RAM)
            try:
                with item.content as mv:
                    pos = start
                    limit = start + length
                    while pos < limit:
                        chunk_end = min(limit, pos + STREAM_CHUNK)
                        self.wfile.write(mv[pos:chunk_end])
                        pos = chunk_end
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass

        def do_HEAD(self):
            self._dispatch(head_only=True)

        def do_GET(self):
            self._dispatch(head_only=False)

        def _dispatch(self, head_only=False):
            u = urllib.parse.urlsplit(self.path)
            raw_path = urllib.parse.unquote(u.path)
            qs_raw = urllib.parse.parse_qs(u.query, keep_blank_values=False)
            qs = {k: (v[0] if v else '') for k, v in qs_raw.items()}
            theme = 'light' if qs.get('theme') == 'light' else 'dark'
            base_params = {'theme': theme} if theme != 'dark' else {}

            if raw_path in ('', '/'):
                self._handle_home(qs, theme, base_params, head_only)
                return

            if raw_path == '/health':
                recs = registry.list_records()
                body = json.dumps({'ok': True, 'mode': 'terra-lite-nonjs', 'zims': len(recs)}).encode('utf-8')
                self._send_bytes(body, 'application/json; charset=utf-8', head_only=head_only)
                return

            if raw_path.startswith('/z/'):
                rest = raw_path[3:]
                if '/' in rest:
                    zid, sub = rest.split('/', 1)
                else:
                    zid, sub = rest, ''
                rec = registry.get(zid)
                if rec is None:
                    self._send_html('Archive Not Found', '<h2>Archive not found</h2><p><a class="btn" href="/">Back to Library</a></p>', theme=theme, status=404, head_only=head_only)
                    return
                if rec.error:
                    self._send_html('Archive Error', f'<h2>Cannot open {_esc(rec.filename)}</h2><p class="mut">{_esc(rec.error)}</p><p><a class="btn" href="/">Back</a></p>', theme=theme, status=500, head_only=head_only)
                    return

                if sub in ('', 'index'):
                    self._handle_zim_home(rec, qs, theme, base_params, head_only)
                elif sub == 'icon':
                    self._handle_icon(rec, head_only)
                elif sub == 'search':
                    self._handle_search(rec, qs, theme, base_params, head_only)
                elif sub in ('files', 'files/'):
                    self._handle_files(rec, qs, theme, base_params, head_only)
                elif sub == 'playlist.m3u':
                    self._handle_playlist(rec, head_only)
                elif sub.startswith('raw/'):
                    self._handle_raw(rec, sub[4:], qs, head_only)
                elif sub.startswith('vtt/'):
                    self._handle_vtt(rec, sub[4:], qs, head_only)
                elif sub.startswith('watch/'):
                    self._handle_lilith_watch(rec, sub[6:], qs, theme, base_params, head_only)
                elif sub.startswith('movie/'):
                    self._handle_luna_movie(rec, sub[6:], qs, theme, base_params, head_only)
                elif sub.startswith('media/'):
                    self._handle_generic_media(rec, sub[6:], qs, theme, base_params, head_only)
                elif sub.startswith('pdf/'):
                    self._handle_pdf_viewer(rec, sub[4:], qs, theme, base_params, head_only)
                elif sub.startswith('pdf-img/'):
                    self._handle_pdf_image(rec, sub[8:], qs, head_only)
                elif sub.startswith('comic/'):
                    self._handle_comic_viewer(rec, sub[6:], qs, theme, base_params, head_only)
                elif sub.startswith('comic-img/'):
                    self._handle_comic_image(rec, sub[10:], qs, head_only)
                elif sub.startswith('page/'):
                    self._handle_page_reader(rec, sub[5:], qs, theme, base_params, head_only)
                else:
                    self._send_html('Not Found', f'<h2>Page not found</h2><p><a class="btn" href="/z/{_esc(rec.zid)}/">Back to {_esc(rec.title)}</a></p>', theme=theme, status=404, head_only=head_only)
                return

            self._send_html('Not Found', '<h2>Page not found</h2><p><a class="btn" href="/">Back to Library</a></p>', theme=theme, status=404, head_only=head_only)

        # ---- Home (Library List) ----
        def _handle_home(self, qs, theme, base_params, head_only):
            recs = registry.list_records()
            q = (qs.get('q') or '').strip()
            if q:
                ql = q.lower()
                recs = [r for r in recs if ql in r.title.lower() or ql in r.filename.lower() or ql in r.description.lower()]

            parts = [
                '<h1>Offline ZIM Library <span class="badge">Non-JS · Low RAM</span></h1>',
                '<div class="bar"><form method="GET" action="/">',
                (f'<input type="hidden" name="theme" value="{_esc(theme)}">' if theme != 'dark' else ''),
                f'<input type="text" name="q" value="{_esc(q)}" placeholder="Filter ZIM archives..." size="28"> ',
                '<button class="pri" type="submit">Filter</button> ',
                (f'<a class="btn" href="{_esc(_qs_update("/", base_params))}">Clear</a>' if q else ''),
                '</form></div>',
            ]
            if not recs:
                parts.append('<div class="card"><p class="mut">No .zim archives found. Place .zim files into <code>ZIM_Library</code>, <code>lilith/out</code>, or <code>luna/out</code>.</p></div>')
            else:
                for r in recs:
                    zbase = f'/z/{r.zid}/'
                    parts.append('<div class="card">')
                    if r.has_illustration:
                        parts.append(f'<img class="thumb" style="width:64px;height:64px;object-fit:contain" src="/z/{_esc(r.zid)}/icon" alt="">')
                    parts.append(
                        f'<div><span class="badge">{_esc(r.type_badge)}</span> '
                        f'<a href="{_esc(_qs_update(zbase, base_params))}" style="font-size:20px;font-weight:bold">{_esc(r.title)}</a></div>'
                    )
                    if r.description:
                        parts.append(f'<div class="mut" style="margin:4px 0">{_esc(r.description[:220])}</div>')
                    meta_line = f'{r.item_count()} items · {_fmt_bytes(r.size)} · {_esc(r.filename)}'
                    parts.append(f'<div class="mut" style="margin:4px 0 8px">{meta_line}</div>')
                    parts.append(
                        f'<div><a class="btn pri" href="{_esc(_qs_update(zbase, base_params))}">Open</a> '
                        f'<a class="btn" href="{_esc(_qs_update(f"/z/{r.zid}/search", base_params))}">Search</a> '
                        f'<a class="btn" href="{_esc(_qs_update(f"/z/{r.zid}/files/", base_params))}">All Files</a>'
                    )
                    if r.layout in ('lilith', 'luna-movies'):
                        parts.append(f' <a class="btn" href="/z/{_esc(r.zid)}/playlist.m3u">M3U Playlist</a>')
                    parts.append('</div><div style="clear:both"></div></div>')

            self._send_html('Library', ''.join(parts), theme=theme, cur_path='/', cur_params=qs, head_only=head_only)

        def _handle_icon(self, rec, head_only):
            arch = rec.ensure_loaded()
            try:
                infos = arch.get_illustrations_info()
                if infos:
                    it = arch.get_illustration_item(infos[0].width)
                    self._send_bytes(bytes(it.content), _guess_mime('icon.png', it.mimetype), extra_headers={'Cache-Control': 'public, max-age=86400'}, head_only=head_only)
                    return
            except Exception:
                pass
            self._send_bytes(b'', 'application/octet-stream', status=404, head_only=head_only)

        # ---- ZIM Home (Dispatches by layout) ----
        def _handle_zim_home(self, rec, qs, theme, base_params, head_only):
            if rec.layout == 'lilith':
                self._render_lilith_home(rec, qs, theme, base_params, head_only)
            elif rec.layout == 'luna-movies':
                self._render_movies_home(rec, qs, theme, base_params, head_only)
            elif rec.layout == 'luna-documents':
                self._render_documents_home(rec, qs, theme, base_params, head_only)
            elif rec.layout in ('luna-wiki', 'luna-course', 'luna-mirror'):
                self._render_luna_list_home(rec, qs, theme, base_params, head_only)
            else:
                self._render_generic_home(rec, qs, theme, base_params, head_only)

        def _render_lilith_home(self, rec, qs, theme, base_params, head_only):
            m = rec.manifest or {}
            videos = list(m.get('videos') or [])
            q = (qs.get('q') or '').strip()
            cat = (qs.get('cat') or '').strip()
            no_img = qs.get('img') == '0'
            page = max(1, _query_number(qs.get('page')))

            filtered = []
            for idx, v in enumerate(videos):
                if cat and cat not in (v.get('tags') or []):
                    continue
                if q:
                    hay = f"{v.get('title', '')} {v.get('desc', '')} {v.get('channel', '')} {' '.join(v.get('tags') or [])}".lower()
                    if not all(tok in hay for tok in q.lower().split()):
                        continue
                filtered.append((idx, v))

            total = len(filtered)
            total_pages = max(1, (total + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
            page = min(page, total_pages)
            slice_items = filtered[(page - 1) * ITEMS_PER_PAGE: page * ITEMS_PER_PAGE]

            zbase = f'/z/{rec.zid}/'
            cur_p = dict(base_params)
            if q:
                cur_p['q'] = q
            if cat:
                cur_p['cat'] = cat
            if no_img:
                cur_p['img'] = '0'

            parts = [
                f'<h1>{_esc(rec.title)} <span class="badge">{len(videos)} media</span></h1>',
                f'<div class="bar"><form method="GET" action="{_esc(zbase)}">',
                (f'<input type="hidden" name="theme" value="{_esc(theme)}">' if theme != 'dark' else ''),
                (f'<input type="hidden" name="cat" value="{_esc(cat)}">' if cat else ''),
                (f'<input type="hidden" name="img" value="0">' if no_img else ''),
                f'<input type="text" name="q" value="{_esc(q)}" placeholder="Search videos/audio..." size="26"> ',
                '<button class="pri" type="submit">Search</button> ',
                (f'<a class="btn" href="{_esc(_qs_update(zbase, base_params))}">Reset</a> ' if (q or cat) else ''),
                f'<a class="btn{" on" if no_img else ""}" href="{_esc(_qs_update(zbase, cur_p, img=(None if no_img else "0"), page=1))}">{"Show Thumbs" if no_img else "No Thumbs (Low RAM)"}</a> ',
                f'<a class="btn" href="/z/{_esc(rec.zid)}/playlist.m3u">M3U</a> ',
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/files/", base_params))}">Files</a>',
                '</form></div>',
            ]

            chips = [c for c in (m.get('chipOrder') or []) if isinstance(c, str)]
            if chips:
                parts.append('<div class="chips">')
                parts.append(f'<a class="{"on" if not cat else ""}" href="{_esc(_qs_update(zbase, cur_p, cat=None, page=1))}">All</a>')
                for c in chips[:30]:
                    parts.append(f'<a class="{"on" if cat == c else ""}" href="{_esc(_qs_update(zbase, cur_p, cat=c, page=1))}">{_esc(c)}</a>')
                parts.append('</div>')

            if not slice_items:
                parts.append('<div class="card mut">No matching videos or audio found.</div>')
            for idx, v in slice_items:
                vid = v.get('id') or str(idx)
                wurl = _qs_update(f'/z/{rec.zid}/watch/{urllib.parse.quote(str(vid), safe="")}', cur_p)
                kind_lbl = 'Audio' if v.get('is_audio') else 'Video'
                parts.append('<div class="card">')
                if not no_img and v.get('thumb'):
                    parts.append(f'<a href="{_esc(wurl)}"><img class="thumb" loading="lazy" src="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(v["thumb"]))}" alt=""></a>')
                parts.append(f'<div><span class="badge">{kind_lbl}</span><a href="{_esc(wurl)}" style="font-size:19px;font-weight:bold">{_esc(v.get("title") or vid)}</a></div>')
                bits = [b for b in (v.get('channel'), _fmt_dur(v.get('dur')), _fmt_bytes(v.get('size')) if v.get('size') else '') if b]
                if v.get('subs'):
                    bits.append('CC: ' + '/'.join(str(x).upper() for x in v['subs']))
                parts.append(f'<div class="mut" style="margin:4px 0">{_esc(" · ".join(bits))}</div>')
                parts.append(
                    f'<div><a class="btn pri" href="{_esc(wurl)}">Play</a> '
                    f'<a class="btn" href="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(v.get("src", "")))}">Direct Stream</a></div>'
                    '<div style="clear:both"></div></div>'
                )

            parts.append(_render_pager(zbase, cur_p, page, total_pages, total))
            self._send_html(rec.title, ''.join(parts), crumbs=[(rec.title, None)], theme=theme, cur_path=zbase, cur_params=qs, head_only=head_only)

        def _render_movies_home(self, rec, qs, theme, base_params, head_only):
            m = rec.manifest or {}
            movies = list(m.get('movies') or [])
            q = (qs.get('q') or '').strip()
            genre = (qs.get('cat') or '').strip()
            no_img = qs.get('img') == '0'
            page = max(1, _query_number(qs.get('page')))

            filtered = []
            for idx, mv in enumerate(movies):
                if genre and genre not in (mv.get('genres') or []):
                    continue
                if q:
                    hay = f"{mv.get('title', '')} {mv.get('year', '')} {mv.get('director', '')} {mv.get('synopsis', '')} {' '.join(mv.get('genres') or [])}".lower()
                    if not all(tok in hay for tok in q.lower().split()):
                        continue
                filtered.append((idx, mv))

            total = len(filtered)
            total_pages = max(1, (total + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
            page = min(page, total_pages)
            slice_items = filtered[(page - 1) * ITEMS_PER_PAGE: page * ITEMS_PER_PAGE]

            zbase = f'/z/{rec.zid}/'
            cur_p = dict(base_params)
            if q:
                cur_p['q'] = q
            if genre:
                cur_p['cat'] = genre
            if no_img:
                cur_p['img'] = '0'

            parts = [
                f'<h1>{_esc(rec.title)} <span class="badge">{len(movies)} movies</span></h1>',
                f'<div class="bar"><form method="GET" action="{_esc(zbase)}">',
                (f'<input type="hidden" name="theme" value="{_esc(theme)}">' if theme != 'dark' else ''),
                (f'<input type="hidden" name="img" value="0">' if no_img else ''),
                f'<input type="text" name="q" value="{_esc(q)}" placeholder="Search movies..." size="26"> ',
                '<button class="pri" type="submit">Search</button> ',
                (f'<a class="btn" href="{_esc(_qs_update(zbase, base_params))}">Reset</a> ' if (q or genre) else ''),
                f'<a class="btn{" on" if no_img else ""}" href="{_esc(_qs_update(zbase, cur_p, img=(None if no_img else "0"), page=1))}">{"Show Posters" if no_img else "No Posters"}</a> ',
                f'<a class="btn" href="/z/{_esc(rec.zid)}/playlist.m3u">M3U</a> ',
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/files/", base_params))}">Files</a>',
                '</form></div>',
            ]

            genres = [g for g in (m.get('genres') or []) if isinstance(g, str)]
            if genres:
                parts.append('<div class="chips">')
                parts.append(f'<a class="{"on" if not genre else ""}" href="{_esc(_qs_update(zbase, cur_p, cat=None, page=1))}">All</a>')
                for g in genres[:25]:
                    parts.append(f'<a class="{"on" if genre == g else ""}" href="{_esc(_qs_update(zbase, cur_p, cat=g, page=1))}">{_esc(g)}</a>')
                parts.append('</div>')

            for idx, mv in slice_items:
                slug = mv.get('slug') or mv.get('id') or str(idx)
                murl = _qs_update(f'/z/{rec.zid}/movie/{urllib.parse.quote(str(slug), safe="")}', cur_p)
                parts.append('<div class="card">')
                if not no_img and mv.get('thumb'):
                    parts.append(f'<a href="{_esc(murl)}"><img class="poster" loading="lazy" src="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(mv["thumb"]))}" alt=""></a>')
                yr = f' ({mv["year"]})' if mv.get('year') else ''
                parts.append(f'<div><a href="{_esc(murl)}" style="font-size:20px;font-weight:bold">{_esc(mv.get("title") or slug)}{_esc(yr)}</a></div>')
                bits = [b for b in (mv.get('resolution'), mv.get('duration_str') or _fmt_dur(mv.get('duration_sec')), _fmt_bytes(mv.get('size')) if mv.get('size') else '') if b]
                sub_list = mv.get('subTracks') or mv.get('subs') or []
                if sub_list:
                    bits.append(f'{len(sub_list)} sub(s)')
                parts.append(f'<div class="mut" style="margin:4px 0">{_esc(" · ".join(bits))}</div>')
                if mv.get('synopsis'):
                    parts.append(f'<p style="margin:6px 0">{_esc(mv["synopsis"][:220])}</p>')
                parts.append(
                    f'<div><a class="btn pri" href="{_esc(murl)}">Watch Movie</a> '
                    f'<a class="btn" href="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(mv.get("src", "")))}">Direct Stream</a></div>'
                    '<div style="clear:both"></div></div>'
                )

            parts.append(_render_pager(zbase, cur_p, page, total_pages, total))
            self._send_html(rec.title, ''.join(parts), crumbs=[(rec.title, None)], theme=theme, cur_path=zbase, cur_params=qs, head_only=head_only)

        def _render_documents_home(self, rec, qs, theme, base_params, head_only):
            m = rec.manifest or {}
            pages = list(m.get('pages') or [])
            q = (qs.get('q') or '').strip()
            cat = (qs.get('cat') or '').strip()
            fmt = (qs.get('fmt') or '').strip().upper()
            no_img = qs.get('img') == '0'
            page = max(1, _query_number(qs.get('page')))

            filtered = []
            for p in pages:
                if cat and cat not in (p.get('categories') or []):
                    continue
                if fmt and str(p.get('format') or '').upper() != fmt:
                    continue
                if q:
                    hay = f"{p.get('title', '')} {p.get('author', '')} {p.get('excerpt', '')}".lower()
                    if not all(tok in hay for tok in q.lower().split()):
                        continue
                filtered.append(p)

            total = len(filtered)
            total_pages = max(1, (total + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
            page = min(page, total_pages)
            slice_items = filtered[(page - 1) * ITEMS_PER_PAGE: page * ITEMS_PER_PAGE]

            zbase = f'/z/{rec.zid}/'
            cur_p = dict(base_params)
            if q:
                cur_p['q'] = q
            if cat:
                cur_p['cat'] = cat
            if fmt:
                cur_p['fmt'] = fmt
            if no_img:
                cur_p['img'] = '0'

            fmts = sorted({str(p.get('format') or '').upper() for p in pages if p.get('format')})
            parts = [
                f'<h1>{_esc(rec.title)} <span class="badge">{len(pages)} docs</span></h1>',
                f'<div class="bar"><form method="GET" action="{_esc(zbase)}">',
                (f'<input type="hidden" name="theme" value="{_esc(theme)}">' if theme != 'dark' else ''),
                (f'<input type="hidden" name="fmt" value="{_esc(fmt)}">' if fmt else ''),
                f'<input type="text" name="q" value="{_esc(q)}" placeholder="Search books, PDFs, comics..." size="26"> ',
                '<button class="pri" type="submit">Search</button> ',
                (f'<a class="btn" href="{_esc(_qs_update(zbase, base_params))}">Reset</a> ' if (q or cat or fmt) else ''),
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/files/", base_params))}">All Files</a>',
                '</form></div>',
            ]
            if fmts:
                parts.append('<div class="chips">')
                parts.append(f'<a class="{"on" if not fmt else ""}" href="{_esc(_qs_update(zbase, cur_p, fmt=None, page=1))}">All Formats</a>')
                for f in fmts:
                    parts.append(f'<a class="{"on" if fmt == f else ""}" href="{_esc(_qs_update(zbase, cur_p, fmt=f, page=1))}">{_esc(f)}</a>')
                parts.append('</div>')

            for p in slice_items:
                pfmt = str(p.get('format') or 'DOC').upper()
                dl = p.get('download_href') or ''
                href = p.get('href') or ''
                parts.append('<div class="card">')
                if not no_img and p.get('cover'):
                    parts.append(f'<img class="poster" loading="lazy" src="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(p["cover"]))}" alt="">')
                # Primary read action chosen by format for best low-RAM Non-JS UX
                if pfmt == 'PDF' and dl:
                    primary_url = _qs_update(f'/z/{rec.zid}/pdf/{_qpath(dl)}', base_params)
                    primary_lbl = 'Read PDF (Pages)'
                elif pfmt in ('CBZ', 'ZIP') and dl:
                    primary_url = _qs_update(f'/z/{rec.zid}/comic/{_qpath(dl)}', base_params)
                    primary_lbl = 'Read Comic (1 Page/View)'
                else:
                    primary_url = _qs_update(f'/z/{rec.zid}/page/{_qpath(href)}', base_params)
                    primary_lbl = 'Read'

                parts.append(f'<div><span class="badge">{_esc(pfmt)}</span><a href="{_esc(primary_url)}" style="font-size:19px;font-weight:bold">{_esc(p.get("title") or href)}</a></div>')
                bits = [b for b in (p.get('author'), f'{p["pages_count"]} pages' if p.get('pages_count') else '', f'{p["size_mb"]} MB' if p.get('size_mb') else '') if b]
                if bits:
                    parts.append(f'<div class="mut" style="margin:4px 0">{_esc(" · ".join(bits))}</div>')
                if p.get('excerpt'):
                    parts.append(f'<p class="mut" style="margin:6px 0">{_esc(p["excerpt"][:200])}</p>')

                btns = [f'<a class="btn pri" href="{_esc(primary_url)}">{primary_lbl}</a>']
                if pfmt == 'PDF' and dl:
                    btns.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/pdf/{_qpath(dl)}", base_params, mode="text"))}">Text Mode</a>')
                if href and pfmt in ('PDF', 'CBZ', 'ZIP'):
                    btns.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/page/{_qpath(href)}", base_params))}">HTML View</a>')
                if dl:
                    btns.append(f'<a class="btn" href="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(dl))}?dl=1">Download</a>')
                parts.append(f'<div>{" ".join(btns)}</div><div style="clear:both"></div></div>')

            parts.append(_render_pager(zbase, cur_p, page, total_pages, total))
            self._send_html(rec.title, ''.join(parts), crumbs=[(rec.title, None)], theme=theme, cur_path=zbase, cur_params=qs, head_only=head_only)

        def _render_luna_list_home(self, rec, qs, theme, base_params, head_only):
            m = rec.manifest or {}
            items = list(m.get('lessons') if rec.layout == 'luna-course' else (m.get('pages') or []))
            q = (qs.get('q') or '').strip()
            cat = (qs.get('cat') or '').strip()
            page = max(1, _query_number(qs.get('page')))

            filtered = []
            for it in items:
                if cat:
                    cats = it.get('categories') or ([it.get('module')] if it.get('module') else [])
                    if cat not in cats:
                        continue
                if q:
                    hay = f"{it.get('title', '')} {it.get('excerpt', '')} {it.get('module', '')}".lower()
                    if not all(tok in hay for tok in q.lower().split()):
                        continue
                filtered.append(it)

            total = len(filtered)
            total_pages = max(1, (total + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
            page = min(page, total_pages)
            slice_items = filtered[(page - 1) * ITEMS_PER_PAGE: page * ITEMS_PER_PAGE]

            zbase = f'/z/{rec.zid}/'
            cur_p = dict(base_params)
            if q:
                cur_p['q'] = q
            if cat:
                cur_p['cat'] = cat

            parts = [
                f'<h1>{_esc(rec.title)} <span class="badge">{len(items)} items</span></h1>',
                f'<div class="bar"><form method="GET" action="{_esc(zbase)}">',
                (f'<input type="hidden" name="theme" value="{_esc(theme)}">' if theme != 'dark' else ''),
                f'<input type="text" name="q" value="{_esc(q)}" placeholder="Search articles..." size="26"> ',
                '<button class="pri" type="submit">Search</button> ',
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/files/", base_params))}">All Files</a>',
                '</form></div>',
            ]
            for it in slice_items:
                href = it.get('href') or ''
                purl = _qs_update(f'/z/{rec.zid}/page/{_qpath(href)}', base_params)
                badge = it.get('kind') or it.get('module') or 'Page'
                parts.append(
                    f'<div class="card"><span class="badge">{_esc(badge)}</span> '
                    f'<a href="{_esc(purl)}" style="font-size:19px;font-weight:bold">{_esc(it.get("title") or href)}</a>'
                    + (f'<div class="mut" style="margin-top:4px">{_esc(it["excerpt"][:200])}</div>' if it.get('excerpt') else '')
                    + '</div>'
                )

            parts.append(_render_pager(zbase, cur_p, page, total_pages, total))
            self._send_html(rec.title, ''.join(parts), crumbs=[(rec.title, None)], theme=theme, cur_path=zbase, cur_params=qs, head_only=head_only)

        def _render_generic_home(self, rec, qs, theme, base_params, head_only):
            zbase = f'/z/{rec.zid}/'
            parts = [
                f'<h1>{_esc(rec.title)} <span class="badge">ZIM Archive</span></h1>',
                (f'<p class="mut">{_esc(rec.description)}</p>' if rec.description else ''),
                f'<div class="bar"><form method="GET" action="/z/{_esc(rec.zid)}/search">',
                (f'<input type="hidden" name="theme" value="{_esc(theme)}">' if theme != 'dark' else ''),
                '<input type="text" name="q" placeholder="Search inside this ZIM..." size="28"> ',
                '<button class="pri" type="submit">Search</button>',
                '</form></div>',
                '<div class="card"><h3>Quick Access (Non-JS)</h3><p>',
            ]
            if rec.main_path:
                parts.append(f'<a class="btn pri" href="{_esc(_qs_update(f"/z/{rec.zid}/page/{_qpath(rec.main_path)}", base_params))}">Open Main Page (Lite)</a> ')
                parts.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/page/{_qpath(rec.main_path)}", base_params, img="0"))}">Main Page (Text Only)</a> ')
            parts.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/files/", base_params))}">Browse All Files</a> ')
            parts.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/files/", base_params, type="video"))}">Videos</a> ')
            parts.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/files/", base_params, type="audio"))}">Music/Audio</a> ')
            parts.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/files/", base_params, type="pdf"))}">PDFs</a>')
            parts.append(f'</p><div class="mut">{rec.article_count} articles · {rec.entry_count} total entries · {_fmt_bytes(rec.size)}</div></div>')
            self._send_html(rec.title, ''.join(parts), crumbs=[(rec.title, None)], theme=theme, cur_path=zbase, cur_params=qs, head_only=head_only)

        # ---- Lilith Video / Audio Watch Page ----
        def _handle_lilith_watch(self, rec, vid_key, qs, theme, base_params, head_only):
            videos = list((rec.manifest or {}).get('videos') or [])
            idx = None
            for i, v in enumerate(videos):
                if str(v.get('id')) == vid_key or str(i) == vid_key:
                    idx = i
                    break
            if idx is None:
                self._send_html('Video Not Found', '<h2>Media not found</h2>', crumbs=[(rec.title, f'/z/{rec.zid}/')], theme=theme, status=404, head_only=head_only)
                return

            v = videos[idx]
            src = v.get('src') or ''
            raw_src = f'/z/{rec.zid}/raw/{_qpath(src)}'
            mime = _guess_mime(src)
            cur_watch_path = f'/z/{rec.zid}/watch/{urllib.parse.quote(str(v.get("id") or idx), safe="")}'
            tracks = _collect_sub_tracks(rec, v, media_path=src)
            track_tags, sub_bar_html, transcript_html = _build_subtitle_ui(rec, tracks, cur_watch_path, qs, base_params)

            if v.get('is_audio') or mime.startswith('audio/'):
                player_html = f'<div class="card"><audio controls preload="metadata"><source src="{_esc(raw_src)}" type="{_esc(mime)}">Audio not supported.</audio></div>'
                sub_bar_html = ''
            else:
                poster_attr = f' poster="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(v["thumb"]))}"' if v.get('thumb') else ''
                player_html = (
                    f'<div class="stage"><video controls preload="metadata"{poster_attr}>'
                    f'<source src="{_esc(raw_src)}" type="{_esc(mime)}">{track_tags}'
                    f'Your browser cannot play HTML5 video inline. Use the Direct Stream link below.</video></div>'
                )

            nav = []
            if idx > 0:
                prev_id = urllib.parse.quote(str(videos[idx - 1].get('id') or (idx - 1)), safe='')
                nav.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/watch/{prev_id}", base_params))}">&lsaquo; Prev</a>')
            nav.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/", base_params))}">All Media</a>')
            if idx + 1 < len(videos):
                next_id = urllib.parse.quote(str(videos[idx + 1].get('id') or (idx + 1)), safe='')
                nav.append(f'<a class="btn pri" href="{_esc(_qs_update(f"/z/{rec.zid}/watch/{next_id}", base_params))}">Next &rsaquo;</a>')

            bits = [b for b in (v.get('channel'), _fmt_dur(v.get('dur')), _fmt_bytes(v.get('size')) if v.get('size') else '') if b]
            parts = [
                f'<div style="margin-bottom:10px">{" ".join(nav)}</div>',
                player_html,
                sub_bar_html,
                '<div class="bar">',
                f'<a class="btn pri" href="{_esc(raw_src)}">Direct Media Stream</a> ',
                f'<a class="btn" href="{_esc(raw_src)}?dl=1">Download</a>',
                '</div>',
                f'<h1>{_esc(v.get("title") or vid_key)}</h1>',
                f'<div class="mut">{_esc(" · ".join(bits))}</div>',
                transcript_html,
            ]
            if v.get('desc'):
                parts.append(f'<div class="card"><pre class="txt">{_esc(v["desc"])}</pre></div>')

            # Render offline comments (pure HTML, capped to 30 per page for low RAM)
            if v.get('commentFile'):
                cent = _lookup_entry(rec.ensure_loaded(), v['commentFile'])
                if cent is not None:
                    try:
                        comments = cent.get_item()
                        crows = (json.loads(bytes(comments.content).decode('utf-8', 'replace'))
                                 if comments.size <= MAX_CATALOG_BYTES else [])
                        if isinstance(crows, list) and crows:
                            parts.append(f'<h3>Comments ({len(crows)})</h3>')
                            for c in crows[:30]:
                                parts.append(f'<div class="card"><b>{_esc(c.get("author") or "User")}</b><p style="margin:4px 0">{_esc(c.get("text") or "")}</p></div>')
                    except Exception:
                        pass

            self._send_html(
                v.get('title') or vid_key, ''.join(parts),
                crumbs=[(rec.title, _qs_update(f'/z/{rec.zid}/', base_params)), (v.get('title') or vid_key, None)],
                theme=theme, cur_path=f'/z/{rec.zid}/watch/{vid_key}', cur_params=qs, head_only=head_only,
            )

        # ---- Luna Cinema M6 Movie Player Page ----
        def _handle_luna_movie(self, rec, slug_key, qs, theme, base_params, head_only):
            movies = list((rec.manifest or {}).get('movies') or [])
            idx = None
            for i, mv in enumerate(movies):
                if str(mv.get('slug')) == slug_key or str(mv.get('id')) == slug_key or str(i) == slug_key:
                    idx = i
                    break
            if idx is None:
                self._send_html('Movie Not Found', '<h2>Movie not found</h2>', crumbs=[(rec.title, f'/z/{rec.zid}/')], theme=theme, status=404, head_only=head_only)
                return

            mv = movies[idx]
            src = mv.get('src') or ''
            raw_src = f'/z/{rec.zid}/raw/{_qpath(src)}'
            mime = mv.get('mime') or _guess_mime(src)
            poster_attr = f' poster="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(mv["thumb"]))}"' if mv.get('thumb') else ''
            cur_movie_path = f'/z/{rec.zid}/movie/{urllib.parse.quote(str(mv.get("slug") or mv.get("id") or idx), safe="")}'
            tracks = _collect_sub_tracks(rec, mv, media_path=src)
            track_tags, sub_bar_html, transcript_html = _build_subtitle_ui(rec, tracks, cur_movie_path, qs, base_params)
            nav = []
            if idx > 0:
                ps = urllib.parse.quote(str(movies[idx - 1].get('slug') or (idx - 1)), safe='')
                nav.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/movie/{ps}", base_params))}">&lsaquo; Prev Movie</a>')
            nav.append(f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/", base_params))}">All Movies</a>')
            if idx + 1 < len(movies):
                ns = urllib.parse.quote(str(movies[idx + 1].get('slug') or (idx + 1)), safe='')
                nav.append(f'<a class="btn pri" href="{_esc(_qs_update(f"/z/{rec.zid}/movie/{ns}", base_params))}">Next Movie &rsaquo;</a>')

            yr = f' ({mv["year"]})' if mv.get('year') else ''
            bits = [b for b in (mv.get('resolution'), mv.get('duration_str') or _fmt_dur(mv.get('duration_sec')), mv.get('director'), _fmt_bytes(mv.get('size')) if mv.get('size') else '') if b]
            parts = [
                f'<div style="margin-bottom:10px">{" ".join(nav)}</div>',
                f'<div class="stage"><video controls preload="metadata"{poster_attr}>'
                f'<source src="{_esc(raw_src)}" type="{_esc(mime)}">{track_tags}'
                f'Your browser cannot play HTML5 video inline. Use Direct Stream below.</video></div>',
                sub_bar_html,
                '<div class="bar">',
                f'<a class="btn pri" href="{_esc(raw_src)}">Direct Video Stream</a> ',
                f'<a class="btn" href="{_esc(raw_src)}?dl=1">Download</a>',
                '</div>',
                f'<h1>{_esc(mv.get("title") or slug_key)}{_esc(yr)}</h1>',
                f'<div class="mut">{_esc(" · ".join(bits))}</div>',
                (f'<div class="card"><p>{_esc(mv["synopsis"])}</p></div>' if mv.get('synopsis') else ''),
                transcript_html,
            ]
            self._send_html(
                mv.get('title') or slug_key, ''.join(parts),
                crumbs=[(rec.title, _qs_update(f'/z/{rec.zid}/', base_params)), (mv.get('title') or slug_key, None)],
                theme=theme, cur_path=f'/z/{rec.zid}/movie/{slug_key}', cur_params=qs, head_only=head_only,
            )

        # ---- Generic Video / Audio Media Player ----
        def _handle_generic_media(self, rec, mpath, qs, theme, base_params, head_only):
            entry = _lookup_entry(rec.ensure_loaded(), mpath)
            if entry is None:
                self._send_html('Media Not Found', '<h2>Media file not found</h2>', crumbs=[(rec.title, f'/z/{rec.zid}/')], theme=theme, status=404, head_only=head_only)
                return
            item = entry.get_item()
            mime = _guess_mime(entry.path, item.mimetype)
            raw_src = f'/z/{rec.zid}/raw/{_qpath(entry.path)}'
            cur_media_path = f'/z/{rec.zid}/media/{_qpath(entry.path)}'
            if mime.startswith('audio/'):
                tag = f'<div class="card"><audio controls preload="metadata"><source src="{_esc(raw_src)}" type="{_esc(mime)}"></audio></div>'
                sub_bar_html, transcript_html = '', ''
            else:
                tracks = _collect_sub_tracks(rec, None, media_path=entry.path)
                track_tags, sub_bar_html, transcript_html = _build_subtitle_ui(rec, tracks, cur_media_path, qs, base_params)
                tag = f'<div class="stage"><video controls preload="metadata"><source src="{_esc(raw_src)}" type="{_esc(mime)}">{track_tags}</video></div>'

            parts = [
                f'<div style="margin-bottom:10px"><a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/files/", base_params))}">&lsaquo; Back to Files</a></div>',
                tag,
                sub_bar_html,
                f'<div class="bar"><a class="btn pri" href="{_esc(raw_src)}">Direct Stream</a> <a class="btn" href="{_esc(raw_src)}?dl=1">Download ({_fmt_bytes(item.size)})</a></div>',
                f'<h1>{_esc(entry.title or os.path.basename(entry.path))}</h1>',
                f'<div class="mut">{_esc(entry.path)} · {_esc(mime)}</div>',
                transcript_html,
            ]
            self._send_html(entry.title or entry.path, ''.join(parts), crumbs=[(rec.title, _qs_update(f'/z/{rec.zid}/', base_params)), ('Media', None)], theme=theme, cur_path=f'/z/{rec.zid}/media/{_qpath(entry.path)}', cur_params=qs, head_only=head_only)

        # ---- Server-Rendered PDF Viewer (PyMuPDF -> 1 JPEG page at a time OR Text Mode) ----
        def _handle_pdf_viewer(self, rec, pdf_path, qs, theme, base_params, head_only):
            entry = _lookup_entry(rec.ensure_loaded(), pdf_path)
            if entry is None:
                self._send_html('PDF Not Found', '<h2>PDF not found in archive</h2>', crumbs=[(rec.title, f'/z/{rec.zid}/')], theme=theme, status=404, head_only=head_only)
                return

            mode = 'text' if qs.get('mode') == 'text' else 'img'
            page = max(1, _query_number(qs.get('page')))
            width = _query_number(qs.get('w'), 960)
            width = max(480, min(1600, width))

            item = entry.get_item()
            try:
                with _PDF_LOCK, item.content as view:
                    total_pages, page_text, can_render = _pdf_page_info(
                        view, page_num=page, extract_text=(mode == 'text'))
            except Exception as exc:
                self._send_html('PDF Render Error', f'<h2>Cannot read PDF</h2><p class="mut">{_esc(exc)}</p><p><a class="btn pri" href="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(entry.path))}?dl=1">Download PDF</a></p>', theme=theme, status=500, head_only=head_only)
                return

            if total_pages <= 0:
                self._send_html('Empty PDF', '<p>This PDF has 0 pages.</p>', theme=theme, head_only=head_only)
                return
            page = min(page, total_pages)
            if not can_render:
                mode = 'text'

            vbase = f'/z/{rec.zid}/pdf/{_qpath(entry.path)}'
            cur_p = dict(base_params, mode=mode, w=str(width))

            controls = [
                '<div class="bar">',
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/", base_params))}">&laquo; Library</a> ',
                (f'<a class="btn pri" href="{_esc(_qs_update(vbase, cur_p, page=page - 1))}">&lsaquo; Prev</a> ' if page > 1 else '<span class="btn mut">&lsaquo; Prev</span> '),
                f'<b>Page {page} / {total_pages}</b> ',
                (f'<a class="btn pri" href="{_esc(_qs_update(vbase, cur_p, page=page + 1))}">Next &rsaquo;</a> ' if page < total_pages else '<span class="btn mut">Next &rsaquo;</span> '),
                (f'<a class="btn{" on" if mode == "img" else ""}" href="{_esc(_qs_update(vbase, cur_p, mode="img", page=page))}">Page Image</a> '
                 if can_render else '<span class="mut">Page images require PyMuPDF.</span> '),
                f'<a class="btn{" on" if mode == "text" else ""}" href="{_esc(_qs_update(vbase, cur_p, mode="text", page=page))}">Text Mode</a> ',
                f'<a class="btn" href="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(entry.path))}?dl=1">Download PDF ({_fmt_bytes(item.size)})</a>',
                f'<form method="GET" action="{_esc(vbase)}" style="display:inline;margin-left:8px">',
                (f'<input type="hidden" name="theme" value="{_esc(theme)}">' if theme != 'dark' else ''),
                f'<input type="hidden" name="mode" value="{_esc(mode)}">',
                f'<input type="hidden" name="w" value="{width}">',
                f'Go: <input type="number" name="page" value="{page}" min="1" max="{total_pages}" style="width:72px"> ',
                '<button type="submit">Go</button></form>',
            ]
            if mode == 'img':
                controls.append(
                    '<div style="margin-top:8px">Size: '
                    f'<a class="btn{" on" if width == 640 else ""}" href="{_esc(_qs_update(vbase, cur_p, w=640, page=page))}">Small (640px)</a>'
                    f'<a class="btn{" on" if width == 960 else ""}" href="{_esc(_qs_update(vbase, cur_p, w=960, page=page))}">TV Normal (960px)</a>'
                    f'<a class="btn{" on" if width == 1280 else ""}" href="{_esc(_qs_update(vbase, cur_p, w=1280, page=page))}">Large (1280px)</a>'
                    '</div>'
                )
            controls.append('</div>')

            if mode == 'text':
                hint = 'switch to Page Image mode' if can_render else 'download the PDF to view it'
                text = page_text.strip() or f'No selectable text on this page — {hint}.'
                body_content = f'<div class="card"><pre class="txt">{_esc(text)}</pre></div>'
            else:
                img_url = f'/z/{rec.zid}/pdf-img/{_qpath(entry.path)}?page={page}&w={width}'
                next_href = _qs_update(vbase, cur_p, page=min(total_pages, page + 1))
                body_content = f'<a href="{_esc(next_href)}"><img class="pageimg" src="{_esc(img_url)}" alt="PDF Page {page}"></a>'

            html_out = f'<h2>{_esc(entry.title or os.path.basename(entry.path))}</h2>' + ''.join(controls) + body_content + ''.join(controls)
            self._send_html(
                f'{os.path.basename(entry.path)} p.{page}', html_out,
                crumbs=[(rec.title, _qs_update(f'/z/{rec.zid}/', base_params)), (os.path.basename(entry.path), None)],
                theme=theme, cur_path=vbase, cur_params=qs, head_only=head_only,
            )

        def _handle_pdf_image(self, rec, pdf_path, qs, head_only):
            entry = _lookup_entry(rec.ensure_loaded(), pdf_path)
            if entry is None:
                self._send_bytes(b'', 'image/jpeg', status=404, head_only=head_only)
                return
            page = max(1, _query_number(qs.get('page')))
            width = _query_number(qs.get('w'), 960)
            width = max(480, min(1600, width))

            cache_key = (rec.cache_token, entry.path, page, width)
            jpg = registry.pdf_cache.get(cache_key)
            if jpg is None:
                try:
                    with _PDF_LOCK:
                        # A request for this page may have completed while we were waiting.
                        jpg = registry.pdf_cache.get(cache_key)
                        if jpg is None:
                            item = entry.get_item()
                            with item.content as view:
                                jpg = _pdf_render_page_jpeg(
                                    view, page_num=page, target_width=width, low_memory=registry.low_memory)
                            if jpg is not None:
                                registry.pdf_cache.put(cache_key, jpg)
                except Exception:
                    jpg = None
                if jpg is None:
                    self._send_bytes(b'', 'image/jpeg', status=500, head_only=head_only)
                    return
            self._send_bytes(jpg, 'image/jpeg', extra_headers={'Cache-Control': 'no-cache'}, head_only=head_only)

        # ---- Server-Paginated Comic / CBZ Viewer (1 image per HTML request) ----
        def _handle_comic_viewer(self, rec, cbz_path, qs, theme, base_params, head_only):
            entry = _lookup_entry(rec.ensure_loaded(), cbz_path)
            if entry is None:
                self._send_html('Comic Not Found', '<h2>Comic archive not found</h2>', crumbs=[(rec.title, f'/z/{rec.zid}/')], theme=theme, status=404, head_only=head_only)
                return
            page = max(1, _query_number(qs.get('page')))
            try:
                item = entry.get_item()
                with item.content as view:
                    _, _, total = _comic_read_page(view, page_num=None)
            except Exception as exc:
                self._send_html('Comic Error', f'<p class="mut">{_esc(exc)}</p>', theme=theme, status=500, head_only=head_only)
                return
            if total == 0:
                self._send_html('Empty Comic', '<p>No image pages found inside archive.</p>', theme=theme, head_only=head_only)
                return
            page = min(page, total)
            cbase = f'/z/{rec.zid}/comic/{_qpath(entry.path)}'
            bar = (
                '<div class="bar">'
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/", base_params))}">&laquo; Library</a> '
                + (f'<a class="btn pri" href="{_esc(_qs_update(cbase, base_params, page=page - 1))}">&lsaquo; Prev</a> ' if page > 1 else '<span class="btn mut">&lsaquo; Prev</span> ')
                + f'<b>Page {page} / {total}</b> '
                + (f'<a class="btn pri" href="{_esc(_qs_update(cbase, base_params, page=page + 1))}">Next &rsaquo;</a> ' if page < total else '<span class="btn mut">Next &rsaquo;</span> ')
                + f'<a class="btn" href="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(entry.path))}?dl=1">Download CBZ</a>'
                + '</div>'
            )
            img_url = f'/z/{rec.zid}/comic-img/{_qpath(entry.path)}?page={page}'
            next_href = _qs_update(cbase, base_params, page=min(total, page + 1))
            body = f'<h2>{_esc(os.path.basename(entry.path))}</h2>{bar}<a href="{_esc(next_href)}"><img class="pageimg" src="{_esc(img_url)}" alt="Page {page}"></a>{bar}'
            self._send_html(f'{os.path.basename(entry.path)} p.{page}', body, crumbs=[(rec.title, _qs_update(f'/z/{rec.zid}/', base_params)), (os.path.basename(entry.path), None)], theme=theme, cur_path=cbase, cur_params=qs, head_only=head_only)

        def _handle_comic_image(self, rec, cbz_path, qs, head_only):
            entry = _lookup_entry(rec.ensure_loaded(), cbz_path)
            if entry is None:
                self._send_bytes(b'', 'image/jpeg', status=404, head_only=head_only)
                return
            page = max(1, _query_number(qs.get('page')))
            try:
                item = entry.get_item()
                with item.content as view:
                    data, mime, _ = _comic_read_page(view, page_num=page)
            except Exception:
                data, mime = None, None
            if not data:
                self._send_bytes(b'', 'image/jpeg', status=404, head_only=head_only)
                return
            self._send_bytes(data, mime or 'image/jpeg', extra_headers={'Cache-Control': 'public, max-age=3600'}, head_only=head_only)

        # ---- Sanitized Non-JS HTML Article / Web / EPUB Reader ----
        def _handle_page_reader(self, rec, ppath, qs, theme, base_params, head_only):
            entry = _lookup_entry(rec.ensure_loaded(), ppath)
            if entry is None:
                self._send_html('Page Not Found', f'<h2>Not found: {_esc(ppath)}</h2><p><a class="btn" href="/z/{_esc(rec.zid)}/">Back</a></p>', crumbs=[(rec.title, f'/z/{rec.zid}/')], theme=theme, status=404, head_only=head_only)
                return

            item = entry.get_item()
            kind = _classify_mime(entry.path, item.mimetype)
            if kind == 'pdf':
                self._handle_pdf_viewer(rec, entry.path, qs, theme, base_params, head_only)
                return
            if kind in ('video', 'audio'):
                self._handle_generic_media(rec, entry.path, qs, theme, base_params, head_only)
                return
            if kind != 'html':
                self._stream_zim_item(item, entry.path, download=False, head_only=head_only)
                return

            keep_images = qs.get('img') != '0'
            chunk = max(1, _query_number(qs.get('chunk')))
            with item.content as view:
                html_slice = bytes(view[:MAX_HTML_SANITIZE_BYTES])
            ptitle, clean_html, total_chunks = _sanitize_html_for_lite(
                html_slice, rec.zid, entry.path, keep_images=keep_images, theme=theme, chunk=chunk,
            )

            pbase = f'/z/{rec.zid}/page/{_qpath(entry.path)}'
            cur_p = dict(base_params)
            if not keep_images:
                cur_p['img'] = '0'

            bar = [
                '<div class="bar">',
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/", base_params))}">&laquo; Archive Home</a> ',
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/search", base_params))}">Search</a> ',
                f'<a class="btn{" on" if not keep_images else ""}" href="{_esc(_qs_update(pbase, cur_p, img=("1" if not keep_images else "0"), chunk=chunk))}">{"Show Images" if not keep_images else "Text Only"}</a> ',
                f'<a class="btn" href="/z/{_esc(rec.zid)}/raw/{_esc(_qpath(entry.path))}">Raw Original</a>',
                '</div>',
            ]
            chunk_nav = ''
            if total_chunks > 1:
                cparts = [f'<div class="pager">Section <b>{chunk} / {total_chunks}</b> &nbsp; ']
                if chunk > 1:
                    cparts.append(f'<a class="btn pri" href="{_esc(_qs_update(pbase, cur_p, chunk=chunk - 1))}">&lsaquo; Prev Section</a>')
                if chunk < total_chunks:
                    cparts.append(f'<a class="btn pri" href="{_esc(_qs_update(pbase, cur_p, chunk=chunk + 1))}">Next Section &rsaquo;</a>')
                cparts.append('</div>')
                chunk_nav = ''.join(cparts)

            body = ''.join(bar) + chunk_nav + f'<div class="article">{clean_html}</div>' + chunk_nav
            self._send_html(ptitle, body, crumbs=[(rec.title, _qs_update(f'/z/{rec.zid}/', base_params)), (ptitle, None)], theme=theme, cur_path=pbase, cur_params=qs, head_only=head_only)

        # ---- Universal Search (Catalog + libzim Fulltext/Title Search) ----
        def _handle_search(self, rec, qs, theme, base_params, head_only):
            q = (qs.get('q') or '').strip()
            page = max(1, _query_number(qs.get('page')))
            sbase = f'/z/{rec.zid}/search'

            parts = [
                f'<h1>Search: {_esc(rec.title)}</h1>',
                f'<div class="bar"><form method="GET" action="{_esc(sbase)}">',
                (f'<input type="hidden" name="theme" value="{_esc(theme)}">' if theme != 'dark' else ''),
                f'<input type="text" name="q" value="{_esc(q)}" placeholder="Type search keywords..." size="30"> ',
                '<button class="pri" type="submit">Search</button> ',
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/", base_params))}">Back</a>',
                '</form></div>',
            ]

            if q:
                hits = []
                arch = rec.ensure_loaded()
                # 1. Try libzim fulltext or title suggestion search
                try:
                    from libzim.search import Query, Searcher
                    if arch.has_fulltext_index:
                        res = Searcher(arch).search(Query().set_query(q))
                        total = res.getEstimatedMatches()
                        start = (page - 1) * ITEMS_PER_PAGE
                        for p in res.getResults(start, ITEMS_PER_PAGE):
                            ent = _lookup_entry(arch, p)
                            if ent:
                                hits.append((ent.title or ent.path, ent.path, _classify_mime(ent.path, ent.get_item().mimetype)))
                        total_pages = max(1, (total + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
                    else:
                        raise RuntimeError('no ftindex')
                except Exception:
                    # Fallback: substring scan on file index titles/paths
                    ql = q.lower()
                    all_matches = [
                        (f['title'], f['path'], f['kind'])
                        for f in rec.get_file_index()
                        if ql in f['title'].lower() or ql in f['path'].lower()
                    ]
                    total = len(all_matches)
                    total_pages = max(1, (total + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
                    page = min(page, total_pages)
                    hits = all_matches[(page - 1) * ITEMS_PER_PAGE: page * ITEMS_PER_PAGE]

                if not hits:
                    parts.append(f'<div class="card mut">No results for <b>{_esc(q)}</b>.</div>')
                else:
                    for title, path, kind in hits:
                        if kind == 'pdf':
                            url = _qs_update(f'/z/{rec.zid}/pdf/{_qpath(path)}', base_params)
                        elif kind in ('video', 'audio'):
                            url = _qs_update(f'/z/{rec.zid}/media/{_qpath(path)}', base_params)
                        elif kind == 'comic':
                            url = _qs_update(f'/z/{rec.zid}/comic/{_qpath(path)}', base_params)
                        elif kind == 'html':
                            url = _qs_update(f'/z/{rec.zid}/page/{_qpath(path)}', base_params)
                        else:
                            url = f'/z/{rec.zid}/raw/{_qpath(path)}'
                        parts.append(f'<div class="card"><span class="badge">{_esc(kind)}</span> <a href="{_esc(url)}" style="font-size:18px;font-weight:bold">{_esc(title)}</a><div class="mut">{_esc(path)}</div></div>')
                    parts.append(_render_pager(sbase, dict(base_params, q=q), page, total_pages, total))

            self._send_html(f'Search {rec.title}', ''.join(parts), crumbs=[(rec.title, _qs_update(f'/z/{rec.zid}/', base_params)), ('Search', None)], theme=theme, cur_path=sbase, cur_params=qs, head_only=head_only)

        # ---- Universal File Explorer ----
        def _handle_files(self, rec, qs, theme, base_params, head_only):
            ftype = (qs.get('type') or 'all').lower()
            q = (qs.get('q') or '').strip()
            page = max(1, _query_number(qs.get('page')))

            files = rec.get_file_index()
            if ftype != 'all':
                files = [f for f in files if f['kind'] == ftype]
            if q:
                ql = q.lower()
                files = [f for f in files if ql in f['path'].lower() or ql in f['title'].lower()]

            total = len(files)
            total_pages = max(1, (total + FILES_PER_PAGE - 1) // FILES_PER_PAGE)
            page = min(page, total_pages)
            slice_items = files[(page - 1) * FILES_PER_PAGE: page * FILES_PER_PAGE]

            fbase = f'/z/{rec.zid}/files/'
            cur_p = dict(base_params)
            if ftype != 'all':
                cur_p['type'] = ftype
            if q:
                cur_p['q'] = q

            parts = [
                f'<h1>Files: {_esc(rec.title)} <span class="badge">{total}</span></h1>',
                f'<div class="bar"><form method="GET" action="{_esc(fbase)}">',
                (f'<input type="hidden" name="theme" value="{_esc(theme)}">' if theme != 'dark' else ''),
                (f'<input type="hidden" name="type" value="{_esc(ftype)}">' if ftype != 'all' else ''),
                f'<input type="text" name="q" value="{_esc(q)}" placeholder="Filter filename/path..." size="24"> ',
                '<button class="pri" type="submit">Filter</button> ',
                f'<a class="btn" href="{_esc(_qs_update(f"/z/{rec.zid}/", base_params))}">Archive Home</a>',
                '</form></div>',
                '<div class="chips">',
            ]
            for key, label in (('all', 'All'), ('video', 'Video'), ('audio', 'Music/Audio'), ('pdf', 'PDF'), ('comic', 'Comics'), ('html', 'Pages'), ('image', 'Images'), ('other', 'Other')):
                parts.append(f'<a class="{"on" if ftype == key else ""}" href="{_esc(_qs_update(fbase, cur_p, type=(None if key == "all" else key), page=1))}">{label}</a>')
            parts.append('</div>')

            if not slice_items:
                parts.append('<div class="card mut">No matching files.</div>')
            else:
                parts.append('<table class="tbl"><tr><th>Type</th><th>File</th><th>Size</th><th>Action</th></tr>')
                for f in slice_items:
                    p = f['path']
                    k = f['kind']
                    if k == 'pdf':
                        open_url = _qs_update(f'/z/{rec.zid}/pdf/{_qpath(p)}', base_params)
                    elif k in ('video', 'audio'):
                        open_url = _qs_update(f'/z/{rec.zid}/media/{_qpath(p)}', base_params)
                    elif k == 'comic':
                        open_url = _qs_update(f'/z/{rec.zid}/comic/{_qpath(p)}', base_params)
                    elif k == 'html':
                        open_url = _qs_update(f'/z/{rec.zid}/page/{_qpath(p)}', base_params)
                    else:
                        open_url = f'/z/{rec.zid}/raw/{_qpath(p)}'
                    dl_url = f'/z/{rec.zid}/raw/{_qpath(p)}?dl=1'
                    parts.append(
                        f'<tr><td><span class="badge">{_esc(k)}</span></td>'
                        f'<td><a href="{_esc(open_url)}">{_esc(p)}</a></td>'
                        f'<td class="mut">{_fmt_bytes(f["size"])}</td>'
                        f'<td><a class="btn" href="{_esc(open_url)}">Open</a> <a class="btn" href="{_esc(dl_url)}">Save</a></td></tr>'
                    )
                parts.append('</table>')

            parts.append(_render_pager(fbase, cur_p, page, total_pages, total))
            self._send_html(f'Files — {rec.title}', ''.join(parts), crumbs=[(rec.title, _qs_update(f'/z/{rec.zid}/', base_params)), ('Files', None)], theme=theme, cur_path=fbase, cur_params=qs, head_only=head_only)

        # ---- M3U Playlist Generator (for Native TV / VLC / Kodi Media Players) ----
        def _handle_playlist(self, rec, head_only):
            host = self._safe_host_header()
            lines = ['#EXTM3U']
            if rec.layout == 'lilith' and rec.manifest:
                for v in (rec.manifest.get('videos') or []):
                    dur = int(round(float(v.get('dur') or -1))) if v.get('dur') else -1
                    title = str(v.get('title') or v.get('id') or 'Media').replace('\r', ' ').replace('\n', ' ')
                    lines.append(f'#EXTINF:{dur},{title}')
                    lines.append(f'http://{host}/z/{rec.zid}/raw/{_qpath(v.get("src", ""))}')
            elif rec.layout == 'luna-movies' and rec.manifest:
                for mv in (rec.manifest.get('movies') or []):
                    dur = int(round(float(mv.get('duration_sec') or -1))) if mv.get('duration_sec') else -1
                    title = str(mv.get('title') or mv.get('slug') or 'Movie').replace('\r', ' ').replace('\n', ' ')
                    lines.append(f'#EXTINF:{dur},{title}')
                    lines.append(f'http://{host}/z/{rec.zid}/raw/{_qpath(mv.get("src", ""))}')
            else:
                for f in rec.get_file_index():
                    if f['kind'] in ('video', 'audio'):
                        title = str(f['title'] or f['path']).replace('\r', ' ').replace('\n', ' ')
                        lines.append(f'#EXTINF:-1,{title}')
                        lines.append(f'http://{host}/z/{rec.zid}/raw/{_qpath(f["path"])}')
            payload = ('\n'.join(lines) + '\n').encode('utf-8')
            self._send_bytes(
                payload, 'audio/x-mpegurl; charset=utf-8',
                extra_headers={'Content-Disposition': f'inline; filename="{_safe_filename(rec.zid)}.m3u"'},
                head_only=head_only,
            )

        # ---- Clean Smart-TV-Compatible WebVTT Subtitle Endpoint ----
        def _handle_vtt(self, rec, vtt_sub, qs, head_only):
            entry = _lookup_entry(rec.ensure_loaded(), vtt_sub)
            if entry is None:
                self._send_bytes(b'Not Found', 'text/plain; charset=utf-8', status=404, head_only=head_only)
                return
            item = entry.get_item()
            if item.size > MAX_CATALOG_BYTES:
                self._send_bytes(b'Subtitle file too large', 'text/plain; charset=utf-8', status=413, head_only=head_only)
                return
            with item.content as view:
                cleaned = _clean_vtt_for_tv(bytes(view))
            extra = {'Cache-Control': 'public, max-age=3600'}
            if qs.get('dl') == '1':
                fn = _safe_filename(entry.path, 'subtitles.vtt')
                if not fn.lower().endswith('.vtt'):
                    fn = os.path.splitext(fn)[0] + '.vtt'
                extra['Content-Disposition'] = _attachment_header(fn)
            self._send_bytes(cleaned, 'text/vtt; charset=utf-8', extra_headers=extra, head_only=head_only)

        # ---- Raw Streaming Endpoint (HTTP 206 Range Support) ----
        def _handle_raw(self, rec, raw_sub, qs, head_only):
            entry = _lookup_entry(rec.ensure_loaded(), raw_sub)
            if entry is None:
                self._send_bytes(b'Not Found', 'text/plain; charset=utf-8', status=404, head_only=head_only)
                return
            self._stream_zim_item(entry.get_item(), entry.path, download=(qs.get('dl') == '1'), head_only=head_only)

    return TerraLiteHandler


class TerraLiteServer:
    """Lifecycle wrapper for Terra Lite HTTP server + libzim Archive cleanup."""

    def __init__(self, host='127.0.0.1', port=8444, *, extra_dirs=None, only_dir=None, kiwix_port=0, kiwix_proto='http'):
        self.host = host
        self.port = int(port)
        self.registry = ZimRegistry(extra_dirs=extra_dirs, only_dir=only_dir)
        self.kiwix_port = int(kiwix_port or 0)
        self.kiwix_proto = kiwix_proto or 'http'
        self._httpd = None
        self._thread = None

    def _kiwix_url_for_host(self, req_host):
        if not self.kiwix_port:
            return ''
        return f'{self.kiwix_proto}://{req_host}:{self.kiwix_port}/'

    def start(self, blocking=False):
        self.registry.refresh(force=True)
        handler_cls = make_lite_handler(self.registry, kiwix_url_fn=self._kiwix_url_for_host if self.kiwix_port else None)

        class _Server(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        bind_h = '0.0.0.0' if self.host in ('', '0.0.0.0', '*', 'ipv4', 'all') else self.host
        self._httpd = _Server((bind_h, self.port), handler_cls)
        self.port = self._httpd.server_port
        if blocking:
            try:
                self._httpd.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                self.stop()
        else:
            self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
            self._thread.start()
        return self.port

    def stop(self):
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        self.registry.close_all()


def main(argv=None, *, library_dir=None):
    cfg = C.load_config()
    ap = argparse.ArgumentParser(description='Terra Lite — Zero-JS, Low-RAM Web UI for Offline ZIM Archives')
    ap.add_argument('--host', default=os.environ.get('TERRA_HOST', cfg['host']))
    ap.add_argument('--port', type=int, default=int(os.environ.get('TERRA_LITE_PORT', cfg.get('lite_port', 8444))))
    ap.add_argument('--dir', action='append', default=[], help='Additional ZIM folder to watch & serve')
    ap.add_argument('--kiwix-port', type=int, default=0, help='Optional official kiwix-serve port for switch link')
    ap.add_argument('--kiwix-proto', default='http', choices=('http', 'https'))
    args = ap.parse_args(argv)

    srv = TerraLiteServer(
        host=args.host,
        port=args.port,
        extra_dirs=args.dir,
        only_dir=library_dir,
        kiwix_port=args.kiwix_port,
        kiwix_proto=args.kiwix_proto,
    )

    def _sig(*_a):
        threading.Thread(target=srv.stop, daemon=True).start()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _sig)
        except Exception:
            pass

    srv.registry.refresh(force=True)
    lan_ip = C.get_lan_ip()
    if sys.stdout is not None:
        print('================================================================', flush=True)
        print(f'  {APP_NAME} — {len(srv.registry.list_records())} ZIM(s) loaded', flush=True)
        print(f'  Local URL : http://127.0.0.1:{args.port}/', flush=True)
        if args.host not in ('localhost', '127.0.0.1'):
            print(f'  LAN URL   : http://{lan_ip}:{args.port}/', flush=True)
        print('  Mode      : 100% Zero-JS HTML (Video/Audio/PDF/Comics/Web)', flush=True)
        print('================================================================', flush=True)
    srv.start(blocking=True)


if __name__ == '__main__':
    main()

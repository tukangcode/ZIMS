"""
core/zim_builder.py — Unified libzim 4.x / 3.x ZIM packager for Luna.
Supports full-text indexing, 48x48 Pillow illustration generation, progress callbacks & cancel.
"""
import datetime
import gc
import html as html_mod
import io
import os
import re
import stat
import time

_TITLE_RE = re.compile(r'<title[^>]*>(.*?)</title>', re.I | re.S)


def _extract_html_title(full_path, fallback):
    try:
        with open(full_path, 'rb') as fh:
            head = fh.read(16384).decode('utf-8', errors='replace')
        m = _TITLE_RE.search(head)
        if m:
            t = re.sub(r'\s+', ' ', html_mod.unescape(m.group(1))).strip()
            if t:
                return t[:180]
    except Exception:
        pass
    return fallback


def _graceful_release_terra():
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

MIMES = {
    '.html': 'text/html; charset=utf-8',
    '.htm':  'text/html; charset=utf-8',
    '.css':  'text/css; charset=utf-8',
    '.js':   'application/javascript; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.jpg':  'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png':  'image/png',
    '.gif':  'image/gif',
    '.webp': 'image/webp',
    '.svg':  'image/svg+xml',
    '.ico':  'image/x-icon',
    '.woff': 'font/woff',
    '.woff2': 'font/woff2',
    '.ttf':  'font/ttf',
    '.pdf':  'application/pdf',
    '.epub': 'application/epub+zip',
    '.cbz':  'application/vnd.comicbook+zip',
    '.zip':  'application/zip',
    '.mp4':  'video/mp4',
    '.m4v':  'video/mp4',
    '.mkv':  'video/x-matroska',
    '.avi':  'video/x-msvideo',
    '.ts':   'video/mp2t',
    '.mov':  'video/quicktime',
    '.webm': 'video/webm',
    '.ogv':  'video/ogg',
    '.mp3':  'audio/mpeg',
    '.m4a':  'audio/mp4',
    '.flac': 'audio/flac',
    '.ogg':  'audio/ogg',
    '.opus': 'audio/opus',
    '.wav':  'audio/wav',
    '.vtt':  'text/vtt; charset=utf-8',
    '.txt':  'text/plain; charset=utf-8',
    '.xml':  'application/xml',
}


class JobCancelled(Exception):
    """Raised when user cancels an active Luna job."""


def ensure_inputs_outside_workspace(ws_dir, paths):
    """Prevent resetting or cleaning a workspace when any input source resides inside it."""
    from pathlib import Path
    root = Path(ws_dir)
    if root.is_symlink():
        raise ValueError('Workspace must be a directory, not a symbolic link')
    if not root.exists():
        return
    resolved = root.resolve()
    abs_root = root.absolute()
    for raw in (paths or ()):
        if not raw:
            continue
        p = Path(raw)
        if p.resolve().is_relative_to(resolved) or p.absolute().is_relative_to(abs_root):
            raise ValueError('Input file or folder is inside its output workspace. Choose a different archive slug.')


class DirectSource:
    """A local input, kept outside the workspace and read only while libzim needs it."""

    def __init__(self, path):
        self.path = os.path.abspath(path)
        info = os.stat(self.path)
        if not stat.S_ISREG(info.st_mode) or not info.st_size:
            raise ValueError(f'Expected a non-empty file: {os.path.basename(self.path)}')
        self.stamp = self._stamp(info)
        self.size = info.st_size
        self.error = None
        # Windows can report different metadata for a path and an open
        # handle. Compare each with its own snapshot, keeping the path
        # stamp (also used for resume) unchanged.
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
                # Never propagate Python exceptions across a libzim worker callback.
                try:
                    with open(source.path, 'rb') as stream:
                        source.check(os.fstat(stream.fileno()))
                        remaining = source.size
                        while remaining:
                            if stop_event is not None and stop_event.is_set():
                                return
                            block = stream.read(min(remaining, 1024 * 1024))
                            if not block:
                                raise OSError('Unexpected end of source file')
                            remaining -= len(block)
                            yield Blob(block)
                        source.check(os.fstat(stream.fileno()))
                except Exception as exc:
                    source.error = str(exc) or 'Source read failed'

        return Provider()


def _make_luna_illustration(ws_dir):
    """Build a crisp 48x48 PNG illustration using Pillow (from first archive image or Luna crescent)."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None

    # Try first image in assets/
    assets = os.path.join(ws_dir, 'assets')
    if os.path.isdir(assets):
        for f in sorted(os.listdir(assets)):
            if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
                try:
                    im = Image.open(os.path.join(assets, f)).convert('RGBA')
                    w, h = im.size
                    side = min(w, h)
                    im = im.crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))
                    im = im.resize((48, 48), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    im.save(buf, format='PNG')
                    return buf.getvalue()
                except Exception:
                    continue

    # Default sleek Luna crescent badge (48x48 PNG)
    im = Image.new('RGBA', (48, 48), (18, 22, 38, 255))
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle([2, 2, 45, 45], radius=12, fill=(32, 38, 68, 255), outline=(124, 108, 246, 255), width=2)
    dr.ellipse([11, 10, 36, 35], fill=(238, 224, 255, 255))
    dr.ellipse([19, 8, 41, 31], fill=(32, 38, 68, 255))
    buf = io.BytesIO()
    im.save(buf, format='PNG')
    return buf.getvalue()


_DIRECT_FILE_RE = re.compile(r'(?:videos|books|lessons|assets)/[a-z0-9_-]+[.][a-z0-9]+')


def package_workspace_to_zim(ws_dir, zim_path, title, name, language='eng',
                             description='', creator_name='', publisher='Luna',
                             main_path='index.html', enable_ftindex=True,
                             progress_cb=None, stop_event=None, *,
                             direct_videos=None, direct_files=None):
    """Package workspace files plus optional direct_videos / direct_files DirectSource entries."""
    from libzim.writer import Creator, FileProvider, Hint
    try:
        from hub.libzim_compat import ensure_large_zim_support
    except ImportError:
        import sys
        _repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        if _repo_root not in sys.path:
            sys.path.insert(0, _repo_root)
        from hub.libzim_compat import ensure_large_zim_support
    ensure_large_zim_support()

    if stop_event and stop_event.is_set():
        raise JobCancelled('Cancelled by user')

    files = []
    for root, dirs, fnames in os.walk(ws_dir):
        # Skip internal staging / sqlite files
        dirs[:] = sorted(d for d in dirs if not d.startswith('_') and d not in ('raw',))
        for fn in sorted(fnames):
            if fn.startswith('_') or fn.endswith(('.sqlite', '.db', '.tmp')):
                continue
            full = os.path.join(root, fn)
            if os.path.realpath(full) == os.path.realpath(zim_path):
                continue
            rel = os.path.relpath(full, ws_dir).replace('\\', '/')
            files.append((rel, full))

    direct_map = {}
    existing = {rel for rel, _ in files}
    for rel, source in sorted(dict(direct_videos or {}).items()):
        if (not re.fullmatch(r'videos/[a-z0-9_-]+[.][a-z0-9]+', rel)
                or not MIMES.get(os.path.splitext(rel)[1].lower(), '').startswith('video/')):
            raise ValueError(f'Invalid direct video entry: {rel}')
        if rel in existing or rel in direct_map:
            raise ValueError(f'Conflicting workspace video: {rel}')
        if os.path.realpath(source.path) == os.path.realpath(zim_path):
            raise ValueError('Output ZIM cannot replace a source video')
        source.check()
        direct_map[rel] = source
        files.append((rel, source.path))

    for rel, source in sorted(dict(direct_files or {}).items()):
        ext = os.path.splitext(rel)[1].lower()
        if not _DIRECT_FILE_RE.fullmatch(rel) or ext in ('.html', '.htm') or ext not in MIMES:
            raise ValueError(f'Invalid direct file entry: {rel}')
        if rel in existing or rel in direct_map:
            raise ValueError(f'Conflicting workspace file: {rel}')
        if os.path.realpath(source.path) == os.path.realpath(zim_path):
            raise ValueError('Output ZIM cannot replace a source file')
        source.check()
        direct_map[rel] = source
        files.append((rel, source.path))

    if not files:
        raise RuntimeError('No files found in workspace to package into ZIM.')

    if not any(rel == main_path for rel, _ in files):
        raise ValueError('Missing main page in workspace')
    parent = os.path.dirname(os.path.abspath(zim_path))
    os.makedirs(parent, exist_ok=True)
    import tempfile
    from libzim.reader import Archive
    # Keep the last known good ZIM until the new archive is closed and verified.
    with tempfile.TemporaryDirectory(dir=parent, prefix='.zmk-') as staging:
        pending = os.path.join(staging, 'output.zim')
        illu_bytes = _make_luna_illustration(ws_dir)
    
        class FileItem:
            def __init__(self, full, mime, rel, item_title, is_front):
                self._p = full
                self._m = mime
                self._path = rel
                self._t = item_title
                self._front = is_front
            def get_path(self): return self._path
            def get_mimetype(self): return self._m
            def get_title(self): return self._t
            def get_hints(self): return {Hint.FRONT_ARTICLE: self._front}
            def get_contentprovider(self):
                if self._path in direct_map:
                    return direct_map[self._path].provider(stop_event)
                return FileProvider(self._p)
            def get_filename(self): return self._p
    
        creator = Creator(pending)
        if os.environ.get('ZIMS_LOW_MEMORY') == '1':
            creator.config_nbworkers(1)
        creator.config_verbose(False)
        creator.config_clustersize(1024 * 1024)
        lang3 = (language or 'eng').strip()[:3] or 'eng'
        creator.config_indexing(bool(enable_ftindex), lang3)
    
        total = len(files)
        count = 0
        write_error = None
        try:
            with creator:
                if illu_bytes:
                    try:
                        creator.add_illustration(illu_bytes, 48)
                    except TypeError:
                        creator.add_illustration(48, illu_bytes)
                creator.add_metadata('Title', title or name)
                creator.add_metadata('Name', name)
                creator.add_metadata('Language', lang3)
                creator.add_metadata('Date', datetime.date.today().isoformat())
                creator.add_metadata('Publisher', publisher or 'Luna')
                if creator_name:
                    creator.add_metadata('Creator', creator_name)
                if description:
                    creator.add_metadata('Description', description)
                ft_tag = 'yes' if enable_ftindex else 'no'
                creator.add_metadata('Tags', f'_pictures:yes;_ftindex:{ft_tag}')

                for rel, full in files:
                    if stop_event and stop_event.is_set():
                        raise JobCancelled('Cancelled during ZIM packaging')
                    if rel in direct_map:
                        direct_map[rel].check()
                    ext = os.path.splitext(rel)[1].lower()
                    mime = MIMES.get(ext, 'application/octet-stream')
                    is_html = ext in ('.html', '.htm')
                    is_front = (rel == main_path) or (is_html and rel.startswith(('articles/', 'lessons/', 'wiki/', 'books/', 'site/', 'movies/')))
                    fallback_t = title if rel == main_path else os.path.splitext(os.path.basename(rel))[0].replace('_', ' ')
                    item_title = title if rel == main_path else (_extract_html_title(full, fallback_t) if is_html else fallback_t)
                    creator.add_item(FileItem(full, mime, rel, item_title, is_front))
                    count += 1
                    if progress_cb:
                        progress_cb(count, total)

                creator.set_mainpath(main_path)
        except RuntimeError as exc:
            # Native finalization may report a short feed after cancellation or a disk error.
            write_error = str(exc)
        finally:
            del creator
        if stop_event and stop_event.is_set():
            raise JobCancelled('Build cancelled')
        for rel, source in direct_map.items():
            if source.error:
                raise OSError(f'Could not read {rel}: {source.error}')
            source.check()
        if write_error is not None:
            raise RuntimeError(write_error)
        archive = Archive(pending)
        try:
            if not archive.has_main_entry or not archive.check():
                raise RuntimeError('Archive validation failed')
            for rel, source in direct_map.items():
                if archive.get_entry_by_path(rel).get_item().size != source.size:
                    raise RuntimeError(f'Incomplete direct entry: {rel}')
        finally:
            del archive
        if stop_event and stop_event.is_set():
            raise JobCancelled('Build cancelled')
        for source in direct_map.values():
            source.check()
        os.replace(pending, zim_path)

    return {'path': zim_path, 'items': count, 'size': os.path.getsize(zim_path)}

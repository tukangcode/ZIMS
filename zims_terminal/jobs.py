"""Headless adapters for the existing ZIMS engines. One build per process."""
from contextlib import contextmanager
import os
from pathlib import Path
import random
import re
import shutil
import signal
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit


def log(message):
    # Engine messages may include remote titles or URLs. Keep terminal controls out.
    print(''.join(c if c.isprintable() else ' ' for c in str(message)), file=sys.stderr, flush=True)


_last_report = (None, 0)


def progress(phase, percent, detail=''):
    global _last_report
    now = time.monotonic()
    if sys.stderr.isatty() or (os.environ.get('ZIMS_BUILD_LOG') and
                               (_last_report[0] != phase or now - _last_report[1] >= 2)):
        _last_report = (phase, now)
        log(f'{phase:>12} {percent:5.1f}%  {detail}')


@contextmanager
def engine_dirs(root, low_memory=False):
    previous = {key: os.environ.get(key) for key in ('LUNA_DATA_DIR', 'LILITH_DATA_DIR', 'ZIMS_LOW_MEMORY')}
    try:
        os.environ['LUNA_DATA_DIR'] = os.environ['LILITH_DATA_DIR'] = root
        os.environ['ZIMS_LOW_MEMORY'] = '1' if low_memory else '0'
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@contextmanager
def cancellable():
    stop = threading.Event()

    def interrupt(*_):
        if stop.is_set():
            raise KeyboardInterrupt
        stop.set()
        log('Cancelling...')

    previous = signal.signal(signal.SIGINT, interrupt)
    try:
        yield stop
    finally:
        signal.signal(signal.SIGINT, previous)
        if stop.is_set():
            raise KeyboardInterrupt


def verify(path):
    from hub.sneakernet import verify_zim
    result = verify_zim(str(path))
    if not result['ok']:
        raise ValueError(f'{path}: {result["error"]}')
    print(f'Verified: {path} ({result["size"]:,} bytes)')
    print('SHA-256:', result['sha256'])


def is_playlist_source(source):
    s = (source or '').strip()
    if re.fullmatch(r'(?:PL|UU|LL|FL|OLAK5uy_|RDCLAK5uy_)[\w-]{10,120}', s, re.ASCII):
        return not Path(s).expanduser().exists()
    if not s.startswith(('https://', 'http://')):
        return False
    u = urlsplit(s)
    host = (u.hostname or '').lower()
    if not (host in ('youtube.com', 'youtu.be', 'www.youtu.be', 'youtube-nocookie.com')
            or host.endswith(('.youtube.com', '.youtube-nocookie.com'))):
        return False
    from urllib.parse import parse_qs
    lid = (parse_qs(u.query).get('list') or [''])[0].strip()
    return bool(re.fullmatch(r'[A-Za-z0-9_-]{2,128}', lid))


def online(source):
    return source.startswith(('https://', 'http://', '@')) or is_playlist_source(source)


def default_output(kind, source):
    if kind == 'web' or (kind == 'media' and online(source)):
        name = source[1:] if source.startswith('@') else urlsplit(source).hostname
        name = re.sub(r'[^a-zA-Z0-9._-]+', '-', name or '').strip('.-')
    else:
        name = Path(source).expanduser().resolve().name
        if kind == 'warc':
            name = re.sub(r'(?i)\.(warc(\.gz)?|wacz)$', '', name)
    return Path((name or kind) + '.zim')


def documents(folder):
    from engines.m5_documents.documents import DOC_EXTS
    paths = {}
    for parent, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        for name in sorted(files):
            path = Path(parent) / name
            if path.suffix.lower() in DOC_EXTS:
                paths[path.relative_to(folder).as_posix()] = path
    return paths


def selected(items, picks):
    if not items:
        raise ValueError('No supported items found in the source')
    wanted = set(picks or [])
    missing = wanted.difference(items)
    if missing:
        raise ValueError('Missing selection: ' + ', '.join(sorted(missing)))
    return [value for key, value in items.items() if not wanted or key in wanted]


def media_items(source, limit, stop, *, tab='auto', page=1, from_video=False, all_playlist=False):
    from lilith import pipeline
    if online(source):
        if not shutil.which(pipeline.YTDLP):
            raise RuntimeError('Install yt-dlp to import online media')
        if all_playlist:
            log('Fetching all playlist videos...')
            data = pipeline.list_videos(source, scope='all', playlist_all=True, stop_event=stop)
        else:
            log(f'Fetching media list (tab {tab}, page {page})...')
            data = pipeline.list_videos(source, limit=limit or 10, mode=tab, page=page,
                                        from_video=from_video, stop_event=stop)
        for warning in data.get('warnings', []):
            log(warning)
        limit = None if (all_playlist or tab == 'both') else limit or 10
    else:
        if tab != 'auto' or page != 1 or from_video or all_playlist:
            raise ValueError('Channel, playlist and page settings require a URL or @channel')
        data = pipeline.scan_local_media_folder(str(Path(source).expanduser()))
    return {item['id']: item for item in data['videos'][:limit]}


def media_list(args, stop):
    return media_items(args.source, args.limit, stop, tab=args.tab, page=args.page,
                       from_video=args.from_video, all_playlist=getattr(args, 'all_playlist', False))


def list_items(args):
    with cancellable() as stop:
        if args.kind == 'web':
            from engines.m2_warc_mirror.warc_mirror import build_polite_mirror
            return build_polite_mirror(args.source, 'preview', 'Preview', preview_only=True,
                                       max_pages=args.max_pages, max_depth=args.depth, log=log, stop_event=stop)
        results = []
        for key, item in media_list(args, stop).items():
            duration = item.get('duration')
            length = '%d:%02d' % divmod(int(duration), 60) if duration else ''
            label = ' · '.join(v for v in (length, item['title'], item.get('channel'), item.get('source_tab')) if v)
            results.append((key, label))
        if not results:
            raise ValueError('No supported media found')
        return results


def build_media(args, name, title, stop):
    from lilith import pipeline
    if not shutil.which(pipeline.FFMPEG):
        raise RuntimeError('Install FFmpeg to build a media archive')
    videos = selected(media_list(args, stop), args.pick)
    settings = {}
    if args.quality:
        preset = pipeline.PRESETS[args.quality]
        settings = {k: preset[k] for k in ('maxh', 'fps', 'crf', 'preset', 'audio')}
        settings['speed_mode'] = 'encode'
    delay = max(0, min(120, int(getattr(args, 'delay', 0) or 0)))
    ws = pipeline.prepare_workspace(name)
    for i, item in enumerate(videos, 1):
        log(f'[{i}/{len(videos)}] {item["title"]}')
        res = pipeline.fetch_video(item['id'], ws, title=item['title'], source_url=item.get('url', ''),
                                   local_path=item.get('local_path', ''), audio_only=args.audio_only,
                                   duration_hint=item.get('duration'), progress_cb=progress,
                                   threads=1 if args.low_memory else 0,
                                   subs_enabled=args.subs, log=log, stop_event=stop, **settings)
        if delay > 0 and i < len(videos) and not item.get('local_path') and not (isinstance(res, dict) and res.get('skipped')):
            wait = delay + random.uniform(0.0, min(3.0, delay * 0.4))
            log(f'Waiting {wait:.1f}s before next download...')
            if stop.wait(wait):
                raise KeyboardInterrupt
    pipeline.build_manifest(ws, title, channel=videos[0].get('channel', ''), videos_spec=videos)
    project_settings = dict(preset='audio' if args.audio_only else args.quality or '720p',
                            speed_mode='fast_encode' if args.quality else 'smart_copy',
                            audio=settings.get('audio', pipeline.DEF_AUDIO))
    return pipeline.build_zim(str(Path(pipeline.OUT_DIR) / (name + '.zim')), ws, title, name,
                              project_videos=videos, project_settings=project_settings,
                              progress_cb=lambda i, n: progress('zim', 100 * i / n),
                              stop_event=stop)


def build_luna(args, name, title, stop):
    common = dict(slug=name, title=title, log=log, progress_cb=progress, stop_event=stop)
    if args.kind == 'web':
        from engines.m2_warc_mirror.warc_mirror import build_polite_mirror
        if not args.source.startswith(('http://', 'https://')) or not urlsplit(args.source).hostname:
            raise ValueError('Enter a valid HTTP(S) website URL')
        return build_polite_mirror(args.source, max_pages=args.max_pages, max_depth=args.depth,
                                   page_urls=args.pick, **common)
    source = Path(args.source).expanduser().resolve(strict=True)
    if args.kind == 'warc':
        from engines.m2_warc_mirror.warc_mirror import build_from_warc
        if not source.is_file() or not source.name.lower().endswith(('.warc', '.warc.gz', '.wacz')):
            raise ValueError('Select a .warc, .warc.gz or .wacz file')
        return build_from_warc(str(source), **common)
    if not source.is_dir():
        raise ValueError(f'Expected a folder: {source}')
    if args.kind == 'html':
        from engines.m1_html_stitcher.stitcher import run_stitcher
        return run_stitcher(folder_path=str(source), **common)
    from engines.m5_documents.documents import build_documents_library
    common.update(thumbnails=not args.low_memory, ui_theme=args.theme)
    if args.pick:
        paths = selected(documents(source), args.pick)
        files = [dict(name=p.name, path=str(p), category=str(p.relative_to(source).parent)
                      if p.parent != source else '') for p in paths]
        return build_documents_library(uploaded_files=files, **common)
    return build_documents_library(folder_path=str(source), **common)


def publish(staged, target, force):
    if force:
        os.replace(staged, target)
        return
    # Link a complete file exclusively. On Windows rename already refuses
    # an existing destination. FAT on Linux needs a name reservation instead.
    if os.name == 'nt':
        os.rename(staged, target)
        return
    link = getattr(os, 'link', None)  # Android Python can omit os.link.
    if link is not None:
        try:
            link(staged, target)
            return
        except FileExistsError:
            raise
        except OSError:
            pass
    with target.open('xb') as placeholder:
        reserved = os.fstat(placeholder.fileno())
    try:
        os.replace(staged, target)
    except BaseException:
        if target.exists() and os.path.samestat(reserved, target.stat()):
            target.unlink()
        raise


def ring_alarm(kind='done'):
    """Play a gentle system beep or terminal bell when a CLI/TUI build finishes or fails."""
    if os.environ.get('ZIMS_NO_ALARM') == '1':
        return
    if os.name == 'nt' and sys.stdout.isatty():
        try:
            import winsound
            tones = ((880, 140), (1175, 220)) if kind == 'done' else ((440, 180), (349, 260))
            for freq, ms in tones:
                winsound.Beep(freq, ms)
            return
        except Exception:
            pass
    try:
        if sys.stderr.isatty():
            sys.stderr.write('\a' if kind == 'done' else '\a\a')
            sys.stderr.flush()
    except OSError:
        pass


def build(args):
    if not args.source.strip():
        raise ValueError('A source is required')
    target = (args.output or default_output(args.kind, args.source)).expanduser().absolute()
    if target.suffix.lower() != '.zim' or target.is_symlink() or target.is_dir():
        raise ValueError('Output must be a regular .zim path')
    if target.exists() and not args.force:
        raise FileExistsError(f'{target} already exists. Choose another name or use --force.')
    title = (args.title or target.stem).strip()
    name = re.sub(r'[^a-z0-9]+', '_', target.stem.lower()).strip('_')[:48] or 'archive'
    target.parent.mkdir(parents=True, exist_ok=True)
    # Engines resolve their data directories at import time. Each invocation gets
    # a fresh workspace on the output volume, never the GUI's existing cache.
    with tempfile.TemporaryDirectory(prefix='.zims-', dir=target.parent) as tmp:
        with engine_dirs(tmp, args.low_memory), cancellable() as stop:
            builder = build_media if args.kind == 'media' else build_luna
            result = builder(args, name, title, stop)
            from hub.sneakernet import verify_zim
            check = verify_zim(result['path'], compute_sha256=False, stop_event=stop)
            if not check['ok']:
                raise RuntimeError('Verification failed: ' + check['error'])
        publish(result['path'], target, args.force)
    print(f'Built and verified: {target} ({check["size"]:,} bytes)')

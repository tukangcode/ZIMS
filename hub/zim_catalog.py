"""Recognize the player catalogs emitted by Lilith and Luna, without eval."""
import json
import re
from urllib.parse import urlsplit

from .zim_reader import lookup, portable_parts

MAX_CATALOG = 8 * 1024 * 1024
_ASSIGN = re.compile(r'window\.(LUNA_MANIFEST|MANIFEST)\s*=\s*')


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate JSON key')
        obj[key] = value
    return obj


def _candidate(archive, path, issue):
    entry = lookup(archive, path)
    if entry is None:
        return None
    try:
        if entry.is_redirect:
            raise ValueError('redirected catalog')
        item = entry.get_item()
        if item.size > MAX_CATALOG:
            raise ValueError('catalog exceeds 8 MiB')
        text = bytes(item.content).decode('utf-8-sig').strip()
        engine = 'lilith'
        if path == 'data.js':
            match = _ASSIGN.match(text)
            if not match:
                if 'window.MANIFEST' in text or 'window.LUNA_MANIFEST' in text:
                    raise ValueError('unsupported assignment')
                return None
            if match[1] == 'LUNA_MANIFEST':
                engine = 'luna'
            text = text[match.end():].removesuffix(';')
        obj = json.loads(text, object_pairs_hook=_unique)
        if not isinstance(obj, dict):
            raise ValueError('expected a JSON object')
        if path == 'manifest.json' and 'videos' not in obj:
            return None  # e.g. an unrelated PWA manifest
        # Reject nonfinite numbers and isolated surrogate code points as well.
        json.dumps(obj, ensure_ascii=False, allow_nan=False).encode('utf-8')
        return engine, obj
    except (ValueError, RecursionError, RuntimeError) as exc:
        issue(f'{path}: invalid catalog ({exc})')
        return None


def _layout(engine, obj):
    if (engine == 'lilith' and isinstance(obj.get('videos'), list)
            and ('chipOrder' in obj or 'template' in obj)):
        return 'lilith', 'videos'
    if engine == 'luna':
        if 'pages' in obj and 'lessons' in obj:
            return None
        if isinstance(obj.get('lessons'), list) and 'slug' in obj:
            return 'luna-course', 'lessons'
        pages = obj.get('pages')
        if isinstance(pages, list) and pages and all(isinstance(p, dict) for p in pages):
            if 'ui_theme' in obj and all('format' in p for p in pages):
                return 'luna-documents', 'pages'
            if all('orig_url' in p for p in pages):
                return 'luna-mirror', 'pages'
            if 'categories' in obj and all('slug' in p and 'backlinks_count' in p for p in pages):
                return 'luna-wiki', 'pages'
    return None


def _web_source(value):
    try:
        url = urlsplit(value) if isinstance(value, str) else None
        return bool(url and url.scheme in ('http', 'https') and url.hostname)
    except ValueError:
        return False


def _strings(values):
    return isinstance(values, list) and all(isinstance(v, str) for v in values)


def read_catalog(archive, report, issue):
    report.update(layout='generic', catalog_sources=[], records=0, source_urls=0)
    candidates = {}
    for path in ('manifest.json', 'data.js'):
        candidate = _candidate(archive, path, issue)
        if candidate:
            candidates[path] = candidate
    report['catalog_sources'] = list(candidates)
    if not candidates:
        return None
    engine, obj = next(iter(candidates.values()))
    if len(candidates) == 2:
        other_engine, other = candidates['data.js']
        if engine != other_engine or json.dumps(obj, sort_keys=True) != json.dumps(other, sort_keys=True):
            issue('Conflicting manifest.json and data.js. No catalog selected.')
            report['layout'] = 'ambiguous'
            return None
    detected = _layout(engine, obj)
    if not detected or not isinstance(obj.get('title'), str):
        issue('Unrecognized catalog schema')
        return None

    layout, collection = detected
    records = obj[collection]
    report.update(layout=layout, records=len(records))
    if not records:
        issue('Empty catalog')
    if layout == 'luna-wiki':
        report['producers'] = ['M1', 'M2 clean/Next.js', 'M3']
    if layout == 'lilith':
        if report['main'] != 'index.html':
            issue('Unexpected Lilith main target')
        if len(candidates) == 1:
            issue('Only one Lilith catalog copy is usable')
        if type(obj.get('count')) is not int or obj['count'] != len(records):
            issue('Video count mismatch')
        if not _strings(obj.get('chipOrder')) or not isinstance(obj.get('template'), str):
            issue('Invalid chipOrder or template')

    if layout == 'luna-documents' and not isinstance(obj['ui_theme'], str):
        issue('Invalid document theme')
    if layout in ('luna-wiki', 'luna-documents') and not _strings(obj.get('categories')):
        issue('Invalid categories')

    paths = set()
    ids = set()

    def reference(path, label, size=None):
        if not isinstance(path, str) or not path:
            issue(f'{label}: expected a path')
            return
        try:
            portable_parts(path)
        except ValueError as exc:
            issue(f'{label}: {exc}')
            return
        entry = lookup(archive, path)
        if entry is None:
            issue(f'{label}: missing {path}')
        elif entry.is_redirect:
            issue(f'{label}: redirected asset {path}')
        elif size is not None and entry.get_item().size != size:
            issue(f'{label}: size mismatch for {path}')

    for root in ('index.html', 'style.css', 'app.js', 'data.js'):
        reference(root, 'player')
    for i, row in enumerate(records):
        label = f'{collection}[{i}]'
        if not isinstance(row, dict):
            issue(f'{label}: expected an object')
            continue
        if not isinstance(row.get('title'), str):
            issue(f'{label}: invalid title')
        key = 'src' if layout == 'lilith' else 'href'
        path = row.get(key)
        if isinstance(path, str):
            if path in paths:
                issue(f'{label}: duplicate {key} {path}')
            paths.add(path)
        ident = None
        if layout != 'luna-mirror':
            ident = row.get('id' if layout == 'lilith' else 'slug')
            if not isinstance(ident, str) or not ident or '/' in ident or '\\' in ident:
                issue(f'{label}: invalid ID or slug')
                ident = None
            elif ident in ids:
                issue(f'{label}: duplicate ID or slug {ident}')
            else:
                ids.add(ident)
        if layout != 'lilith':
            reference(path, label)
            prefix = {'luna-course': 'lessons/', 'luna-mirror': 'site/'}.get(layout, 'articles/')
            if isinstance(path, str) and not path.startswith(prefix):
                issue(f'{label}: unexpected {prefix} path')
            if layout in ('luna-wiki', 'luna-documents') and ident and path != f'articles/{ident}.html':
                issue(f'{label}: article slug and path disagree')
            if layout == 'luna-course' and (row.get('kind') not in ('video', 'pdf', 'html')
                                            or not isinstance(row.get('module'), str)):
                issue(f'{label}: invalid lesson kind or module')
            if layout == 'luna-mirror':
                if _web_source(row['orig_url']):
                    report['source_urls'] += 1
                else:
                    issue(f'{label}: invalid original URL')
            if layout == 'luna-documents' and row.get('format') == 'PDF' and not row.get('download_href'):
                issue(f'{label}: missing PDF attachment path')
            for field in ('cover', 'download_href'):
                if row.get(field):
                    reference(row[field], f'{label}.{field}')
            continue

        size = row.get('size')
        if type(size) is not int or size < 0:
            issue(f'{label}: invalid media size')
            size = None
        reference(path, label, size)
        if ident:
            reference(f'v/{ident}.html', label)
            suffix = 'm4a' if row.get('is_audio') else 'mp4'
            if path != f'videos/{ident}.{suffix}':
                issue(f'{label}: media path does not match ID and type')
        if not _strings(row.get('tags')) or type(row.get('is_audio')) is not bool:
            issue(f'{label}: invalid tags or audio flag')
        if row.get('thumb'):
            reference(row['thumb'], f'{label}.thumb')
        if row.get('commentFile') or row.get('commentCount'):
            reference(row.get('commentFile'), f'{label}.commentFile')
        tracks = row.get('subTracks', [])
        if row.get('subs') and not tracks:
            issue(f'{label}: missing exact subtitle paths')
        if not isinstance(tracks, list):
            issue(f'{label}: invalid subTracks')
        else:
            for track in tracks:
                reference(track.get('file') if isinstance(track, dict) else None, f'{label}.subTracks')
    return obj

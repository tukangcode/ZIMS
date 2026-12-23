"""Restore the published Lilith library into an independent, editable workspace."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from hub import zim_project
from hub.zim_reader import extract, inspect_archive, open_archive, selection
from lilith import virtual as linked
from lilith import pipeline as P


def library_path(filename):
    """The HTTP interface accepts a library basename, never an arbitrary host path."""
    if (not isinstance(filename, str) or not filename.lower().endswith('.zim')
            or any(c in filename for c in ('/', '\\', ':', '\0'))):
        raise ValueError('Select a .zim from the Lilith library')
    root = Path(P.OUT_DIR).resolve()
    source = root / filename
    if source.is_symlink() or not source.is_file() or source.resolve().parent != root:
        raise ValueError('File is outside the Lilith library or missing')
    return source


def _project(archive):
    report, manifest = inspect_archive(archive, include_project=True)
    archive = None  # Never retain the open libzim handle in an exception traceback on Windows.
    if report['layout'] != 'lilith' or not manifest:
        raise ValueError('Expected a Lilith ZIM with an unambiguous player catalog')
    # A missing catalog copy is recoverable. Never ignore other structural problems.
    allowed = {'Only one Lilith catalog copy is usable', 'player: missing data.js'}
    problems = [msg for msg in report['issues'] if msg not in allowed]
    if problems or report['issue_count'] > len(report['issues']):
        raise ValueError('Cannot restore this catalog: ' + (problems or report['issues'])[0])
    if (not isinstance(manifest['template'], str) or manifest['template'] not in P.TEMPLATES
            or not isinstance(manifest.get('channel', ''), str)):
        raise ValueError('Unsupported Lilith template or channel')
    metadata = {k.lower(): v for k, v in report['metadata'].items()
                if k in ('Language', 'Creator', 'Publisher', 'Description', 'Tags')}
    return manifest, metadata, report.get('project'), report.get('input_hashes', {})


def _record(row):
    """Allow only expected cache assets. Never import URLs, file paths or engine options."""
    vid = row['id']
    if not re.fullmatch('[a-zA-Z0-9_-]{1,160}', vid) or row['size'] < 1000:
        raise ValueError(f'Unsupported ID or incomplete media for {vid!r}')
    for k in ('channel', 'desc', 'date'):
        if not isinstance(row.get(k, ''), str):
            raise ValueError(f'Invalid {k} for {vid}')
    for k in ('dur', 'views', 'commentCount'):
        value = row.get(k, 0)
        if type(value) is not int or value < 0:
            raise ValueError(f'Invalid {k} for {vid}')
    files = [row['src']]
    if row.get('thumb'):
        if row['thumb'] != f'thumbs/{vid}.jpg' or row['is_audio']:
            raise ValueError(f'Unexpected thumbnail for {vid}')
        files.append(row['thumb'])
    for track in row.get('subTracks', []):
        if not re.fullmatch(rf'subs/{re.escape(vid)}\.[\w.-]+\.vtt', track['file']):
            raise ValueError(f'Unexpected subtitle path for {vid}')
        files.append(track['file'])
    if row.get('commentFile'):
        if row['commentFile'] != f'comments/{vid}.json':
            raise ValueError(f'Unexpected comment file for {vid}')
        files.append(row['commentFile'])
    if len(files) != len(set(files)):
        raise ValueError(f'Duplicate asset for {vid}')
    spec = dict(id=vid, title=row['title'], tags=row['tags'], duration=row.get('dur', 0),
                channel=row.get('channel', ''), desc=row.get('desc', ''))
    return spec, files


def _publish(workspace, source):
    stem = P.slugify(source.stem)[:46].rstrip('_')
    for i in range(1, 10001):
        slug = stem + ('_edit' if i == 1 else f'_edit_{i}')
        target = Path(P.WORKSPACES) / slug
        output = Path(P.OUT_DIR) / (slug + '.zim')
        if os.path.lexists(target) or os.path.lexists(output):
            continue
        try:
            workspace.rename(target)
            return slug
        except OSError:
            if not os.path.lexists(target):
                raise
    raise FileExistsError('No free workspace name')


def restore(source, stop_event=None, progress=None, *, virtual=False, destination=None):
    source = Path(source).expanduser().resolve(strict=True)
    before = linked.stamp(source)
    archive = open_archive(source)

    def check():
        if stop_event and stop_event.is_set():
            raise P.BuildCancelled('Recovery cancelled')

    check()
    manifest, metadata, project, inputs = _project(archive)
    if not archive.has_checksum or not archive.check():
        raise ValueError('Missing or invalid archive checksum')
    picks, specs, records = [], [], {}
    for row in manifest['videos']:
        check()
        spec, files = _record(row)
        specs.append(spec)
        picks.extend(files)
        records[row['id']] = dict(files=files, thumb=row.get('thumb', ''), size=row['size'])
        if row.get('commentFile') and archive.get_entry_by_path(row['commentFile']).get_item().size > 2**20:
            raise ValueError('Oversized comment file')

    hashes = {}
    base, linked_bytes = None, 0
    if virtual:
        selection(archive, picks)
        base, linked_bytes = linked.link(source, archive, records, hashes, check, progress)
        picks = [key for key in picks if not key.startswith('videos/')]
    parent = Path(P.WORKSPACES) if destination is None else destination.parent
    parent.mkdir(parents=True, exist_ok=True)

    def copied(path, data, done, total):
        check()
        digest = hashlib.sha256()
        for offset in range(0, len(data), 1024 * 1024):
            check()
            digest.update(data[offset:offset + 1024 * 1024])
        hashes[path] = digest.hexdigest()
        if progress and not virtual:
            progress(done, total)

    with tempfile.TemporaryDirectory(prefix='.recover-', dir=parent) as tmp:
        ws = Path(tmp) / 'project'
        if picks:
            _, size = extract(archive, picks, ws, on_copy=copied, check_cancel=check)
        else:
            ws.mkdir(mode=0o700)
            size = 0
        if project:
            for row, record in zip(manifest['videos'], project['items']):
                if hashes[row['src']] != record['sha256']:
                    raise ValueError(f"Media checksum mismatch for {row['id']}")
            zim_project.save_state(ws, zim_project.encode(project))
        for folder in ('videos', 'meta', 'subs', 'thumbs', 'src'):
            (ws / folder).mkdir(exist_ok=True)
        for row in manifest['videos']:
            check()
            vid = row['id']
            info = dict(upload_date=row.get('date', ''), view_count=row.get('views', 0))
            if vid in inputs:
                info['input_sha256'] = inputs[vid]
            rel = f'meta/{vid}.json'
            content = json.dumps(info).encode()
            (ws / rel).write_bytes(content)
            hashes[rel] = hashlib.sha256(content).hexdigest()
            records[vid]['files'].append(rel)
            if row.get('commentFile'):
                src = ws / row['commentFile']
                items = json.loads(src.read_bytes())
                if (not isinstance(items, list) or len(items) != row.get('commentCount') or len(items) > 100
                        or not all(isinstance(c, dict) and isinstance(c.get('text'), str) and c['text']
                                   and isinstance(c.get('author'), str) and len(c['text']) <= 2000
                                   and len(c['author']) <= 120 for c in items)):
                    raise ValueError(f'Invalid archived comments for {vid}')
                dst = 'meta/' + vid + '.comments.json'
                src.rename(ws / dst)
                hashes[dst] = hashes.pop(row['commentFile'])
                records[vid]['files'].remove(row['commentFile'])
                records[vid]['files'].append(dst)
        P.save_workspace_plan(ws, manifest['title'], manifest.get('channel', ''), specs,
                              manifest['chipOrder'], metadata, manifest['template'])
        if linked.stamp(source) != before:
            raise ValueError('Original ZIM changed during recovery')
        state = dict(source=source.name, records=records, hashes=hashes)
        if virtual:
            state['virtual'] = base
        (ws / '_recovery.json').write_text(json.dumps(state), encoding='utf8')
        check()
        if destination is None:
            slug = _publish(ws, source)
        else:
            if os.path.lexists(destination):
                raise FileExistsError('Staging workspace already exists')
            ws.rename(destination)
            slug = destination.name
    return dict(slug=slug, videos=len(specs), size=size, source=source.name,
                virtual=virtual, linked_bytes=linked_bytes,
                revision=project['revision'] if project else None)


def validate_selection(ws, videos, payload, stop_event, *, checks=None):
    """Use the workspace record as authority, never a client-supplied cache path."""
    state = P.load_recovery(ws)
    expected = payload.get('recovered_slug')
    if expected and (not state or expected != Path(ws).name):
        raise ValueError('Reload the recovered workspace before building')
    if not state:
        return {}

    def check_cancel():
        if stop_event.is_set():
            raise P.BuildCancelled('Build cancelled')

    checks = checks or zim_project.FileChecks()
    records = state['records']
    if 'virtual' in state:
        linked.source_path(state['virtual'])
    if payload.get('template') and payload['template'] not in P.TEMPLATES:
        raise ValueError('Unsupported Lilith template')
    stored = {key.casefold(): key for key in records}
    seen = set()
    for video in videos:
        vid = video['id']
        if not re.fullmatch('[a-zA-Z0-9_-]{1,160}', vid) or vid.casefold() in seen:
            raise ValueError('Invalid or duplicate media ID')
        seen.add(vid.casefold())
        if stored.get(vid.casefold(), vid) != vid:
            raise ValueError(f'Conflicting media ID {vid}')
        if vid not in records:
            continue
        if video.get('url') or video.get('local_path'):
            raise ValueError(f'{vid} already belongs to the restored archive')
        for rel in records[vid]['files']:
            file = Path(ws) / rel
            if 'virtual' in state and rel == records[vid]['files'][0]:
                if os.path.lexists(file):
                    raise ValueError(f'A local file conflicts with linked media: {rel}')
                continue
            if not file.is_file() or not file.resolve().is_relative_to(Path(ws).resolve()):
                raise ValueError(f'Missing recovered asset {rel}. Restore from the original ZIM again.')
            if checks.digest(file, check_cancel) != state['hashes'][rel]:
                raise ValueError(f'Recovered asset changed: {rel}')
    return records

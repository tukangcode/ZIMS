"""Compare an explicit source with a Lilith publication and build a separate revision."""
from dataclasses import dataclass
import gc
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading

from hub import zim_project
from hub.zim_reader import open_archive
from lilith import pipeline as P, recovery, virtual

STATUSES = ('new', 'changed', 'title', 'duplicate', 'unchanged', 'unverified')


def _check(stop):
    if stop.is_set():
        raise P.BuildCancelled('Update cancelled')


@dataclass
class Plan:
    archive: Path
    stamp: tuple
    candidates: list
    report: dict
    checks: zim_project.FileChecks


def _compare(old, packaged, inputs, candidates, checks, stop):
    """Prefer exact ID matches over a renamed file, regardless of directory order."""
    seen = set()
    names = {key.casefold(): key for key in old}
    digests = {sha: key for key, sha in packaged.items()}
    digests.update({sha: key for key, sha in inputs.items()})
    rows = [None] * len(candidates)
    for i in sorted(range(len(candidates)), key=lambda i: candidates[i]['id'] not in old):
        _check(stop)
        video = candidates[i]
        key = video['id']
        if not isinstance(key, str) or not re.fullmatch('[a-zA-Z0-9_-]{1,160}', key):
            raise ValueError('Invalid media ID in source')
        if names.setdefault(key.casefold(), key) != key:
            raise ValueError(f'Conflicting case in media ID {key}')
        prior = old.get(key)
        row = dict(id=key, title=video.get('title') or key, status='new')
        if key in seen:
            row.update(status='duplicate', match=key)
        elif video.get('local_path'):
            sha = checks.digest(video['local_path'], lambda: _check(stop))
            row['sha256'] = sha
            if prior and sha in (inputs.get(key), packaged.get(key)):
                row['status'] = 'unchanged'
            elif sha in digests:
                row.update(status='duplicate', match=digests[sha])
            elif prior:
                row['status'] = 'changed' if key in inputs else 'unverified'
            digests.setdefault(sha, key)
        elif prior:
            # A channel listing proves identity and may reveal a new title.
            # It does not prove the remote stream is byte-identical.
            row['status'] = 'unchanged'
            if video.get('title') and video['title'] != prior['title']:
                row.update(status='title', previous=prior['title'])
        seen.add(key)
        rows[i] = row
    return rows


def scan(archive_path, source, stop=None, *, limit=None, page=1, tab='auto', from_video=False, all_playlist=False):
    """A dry run never extracts media, downloads streams, or publishes anything."""
    stop = stop or threading.Event()
    _check(stop)
    path = Path(archive_path).expanduser().resolve(strict=True)
    before = virtual.stamp(path)
    archive = open_archive(path)
    try:
        catalog, _, project, inputs = recovery._project(archive)
        if not archive.has_checksum or not archive.check():
            raise ValueError('Missing or invalid archive checksum')
        source = source.strip()
        if not source:
            raise ValueError('Enter a media folder, channel or URL')
        online = source.startswith(('https://', 'http://', '@')) or bool(
            re.fullmatch(r'(?:PL|UU|LL|FL|OLAK5uy_|RDCLAK5uy_)[\w-]{10,120}', source, re.ASCII)
            and not Path(source).expanduser().exists())
        if online:
            if all_playlist:
                listing = P.list_videos(source, scope='all', playlist_all=True, stop_event=stop)
            else:
                listing = P.list_videos(source, limit=limit or 50, page=page, mode=tab,
                                        from_video=from_video, stop_event=stop)
            candidates = listing['videos']
        else:
            if page != 1 or tab != 'auto' or from_video or all_playlist:
                raise ValueError('Page, channel and playlist options require an online source')
            listing = P.scan_local_media_folder(str(Path(source).expanduser()))
            candidates = listing['videos'][:limit]
        if not candidates:
            raise ValueError('No media found in this source')
        old = {v['id']: v for v in catalog['videos']}
        packaged = {r['id']: r['sha256'] for r in (project or {}).get('items', [])}
        if not project and not online:
            # Legacy archives have no stored digests. Only hash plausible byte matches.
            sizes = {Path(v['local_path']).stat().st_size for v in candidates}
            matches = {v['id']: dict(files=[v['src']], size=v['size'])
                       for v in old.values() if v['size'] in sizes}
            if matches:
                hashes = {}
                virtual.link(path, archive, matches, hashes, lambda: _check(stop), None)
                packaged = {k: hashes[v['files'][0]] for k, v in matches.items()}
        checks = zim_project.FileChecks()
        rows = _compare(old, packaged, inputs, candidates, checks, stop)
        counts = {status: sum(row['status'] == status for row in rows) for status in STATUSES}
        snapshot = [archive.checksum, str(archive.uuid), source, rows]
        token = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
        checks.check_unchanged()
        if virtual.stamp(path) != before:
            raise ValueError('Archive changed while scanning')
        report = dict(existing=len(old), counts=counts, items=rows, online=online, token=token,
                      revision=project['revision'] if project else None, warnings=listing.get('warnings', []))
        return Plan(path, before, candidates, report, checks)
    finally:
        # Release the libzim file handle immediately so Windows does not keep the .zim locked.
        archive = None
        gc.collect()


def _encoding(settings, audio_only):
    base = P.PRESETS.get(settings.get('preset'), P.PRESETS['720p'])
    return dict(audio_only=audio_only, speed_mode=settings.get('speed_mode', 'smart_copy'),
                audio=settings.get('audio', base['audio']), crf=str(settings.get('crf', base['crf'])),
                preset=settings.get('ff_preset', base['preset']),
                maxh=0 if audio_only else settings.get('maxh', base['maxh'] or 720),
                fps=settings.get('fps', base['fps'] or 30))


def _target(path, output):
    if output is not None:
        target = Path(output).expanduser().absolute()
        if target.suffix.lower() != '.zim' or os.path.lexists(target):
            raise ValueError('Choose a new .zim output. Existing files are never replaced.')
        return target
    for i in range(1, 10001):
        suffix = '_updated' if i == 1 else f'_updated_{i}'
        target = path.with_name(path.stem + suffix + '.zim')
        if not os.path.lexists(target):
            return target
    raise FileExistsError('Choose another output location')


def apply(plan, *, output=None, replace_changed=False, replace_unverified=False,
          refresh_titles=False, stop=None, log=lambda message: None, progress=None):
    """Use a private linked workspace. Only the selected edition survives publication."""
    from zims_terminal.jobs import publish

    stop = stop or threading.Event()
    wanted = {'new'}
    if replace_changed:
        wanted.add('changed')
    if replace_unverified:
        wanted.add('unverified')
    if refresh_titles:
        wanted.add('title')
    edits = [(row['status'], candidate) for row, candidate in zip(plan.report['items'], plan.candidates)
             if row['status'] in wanted]

    def check():
        _check(stop)
        if virtual.stamp(plan.archive) != plan.stamp:
            raise ValueError('Archive changed since preview. Scan again.')
        plan.checks.check_unchanged()

    check()
    if not edits:
        return None
    target = _target(plan.archive, output)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.zims-update-', dir=target.parent) as tmp:
        ws = Path(tmp) / 'workspace'
        log('Checking original media and linking retained entries')
        recovery.restore(plan.archive, stop, virtual=True, destination=ws)
        saved = P.load_workspace_plan(ws)
        state = P.load_recovery(ws)
        project = zim_project.load_state(ws) or {}
        settings = project.get('settings', {})
        records = state['records']
        audio = {key: row['files'][0].endswith('.m4a') for key, row in records.items()}
        default_audio = settings.get('preset') == 'audio' or (
            not settings.get('preset') and all(audio.values()))
        videos = {v['id']: v for v in saved['videos']}
        total = len(edits)
        for i, (status, candidate) in enumerate(edits, 1):
            _check(stop)
            key = candidate['id']
            if progress:
                progress(i - 1, total)
            if status == 'title':
                videos[key]['title'] = candidate['title']
                continue
            video = dict(candidate)
            if status != 'new':
                # Drop the old overlay only inside this private workspace. Captions,
                # comments and posters belonging to replaced bytes can become stale.
                removed = records.pop(key)
                for rel in removed['files'][1:]:
                    (ws / rel).unlink()
                old = videos[key]
                video.update(title=old['title'], tags=old['tags'], channel=old['channel'])
            log(f'[{i}/{total}] {status} · {key}')
            local = video.get('local_path', '')
            audio_file = Path(local).suffix.lower() in ('.m4a', '.wav', '.mp3', '.opus')
            audio_only = audio.get(key, default_audio or audio_file)
            P.fetch_video(key, str(ws), title=video.get('title', ''), duration_hint=video.get('duration'),
                          source_url=video.get('url', ''), local_path=local,
                          stop_event=stop, log=log, source_checks=plan.checks,
                          **_encoding(settings, audio_only))
            videos[key] = video
        check()
        marker = ws / '_recovery.json'
        if records:
            marker.write_text(json.dumps(state), encoding='utf8')
        else:
            marker.unlink()
        rows = list(videos.values())
        checks = zim_project.FileChecks()
        recovery.validate_selection(ws, rows, {}, stop, checks=checks)
        manifest = P.build_manifest(ws, saved['title'], saved['channel'], rows, saved['chipOrder'],
                                    saved['template'])
        if [v['id'] for v in manifest['videos']] != list(videos):
            raise ValueError('Incomplete update. No archive published.')
        if progress:
            progress(total, total)
        meta = saved['metadata']
        log('Streaming the new edition and checking its integrity')
        result = P.build_zim(str(Path(tmp) / 'edition.zim'), ws, saved['title'], target.stem,
                             language=meta.get('language', 'eng'), description=meta.get('description', ''),
                             creator_name=meta.get('creator', ''), publisher=meta.get('publisher', ''),
                             tags=meta.get('tags', ''), project_videos=rows, checks=checks, stop_event=stop)
        check()
        publish(result['path'], target, False)
    return dict(result, path=str(target), filename=target.name, videos=len(rows),
                categories=len(manifest['chipOrder']), updated=total)

"""Versioned Lilith project metadata. The player manifest remains the catalog."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

KEY = 'ZIMSProject'
SOURCES = 'ZIMSSources'
SCHEMA = 1
LAYOUT_VERSION = 1
MAX_BYTES = 8 * 1024 * 1024
STATE = '_project.json'
_FIELDS = {'schema', 'generator', 'engine', 'engine_version', 'layout_version',
           'project_id', 'revision', 'revision_id',
           'parent_revision', 'template', 'catalog_sha256', 'settings', 'items'}
_CHOICES = {
    'preset': ('audio', '360p', '480p', '720p', 'custom'),
    'speed_mode': ('smart_copy', 'fast_encode', 'compress'),
    'audio': ('64k', '96k', '128k', '160k'),
    'ff_preset': ('ultrafast', 'superfast', 'veryfast', 'fast', 'medium', 'slow'),
}
_RANGES = {'maxh': (240, 2160), 'fps': (15, 60), 'crf': (18, 45)}


class UnsupportedSchema(ValueError):
    pass


def safe_settings(raw):
    """Only encoder controls, never arbitrary fields or network/cleanup switches."""
    settings = {key: raw[key] for key, choices in _CHOICES.items() if raw.get(key) in choices}
    for key, (low, high) in _RANGES.items():
        value = raw.get(key)
        if isinstance(value, str) and re.fullmatch('[0-9]{1,4}', value):
            value = int(value)
        if type(value) is int and low <= value <= high:
            settings[key] = value
    return settings


def _catalog_digest(manifest):
    canonical = json.dumps(manifest, ensure_ascii=False, separators=(',', ':'), sort_keys=True,
                           allow_nan=False).encode('utf-8')
    return hashlib.sha256(canonical).hexdigest()


def _hex(value, length):
    return isinstance(value, str) and len(value) == length and bool(re.fullmatch('[0-9a-f]+', value))


def _validate(obj, manifest=None):
    if not isinstance(obj, dict) or type(obj.get('schema')) is not int:
        raise ValueError('Missing project schema')
    if obj['schema'] != SCHEMA:
        raise UnsupportedSchema('Unsupported ZIMSProject schema')
    if type(obj.get('layout_version')) is not int:
        raise ValueError('Missing player layout version')
    if obj['layout_version'] != LAYOUT_VERSION:
        raise UnsupportedSchema('Unsupported Lilith player layout version')
    if (set(obj) != _FIELDS or obj['engine'] != 'lilith' or obj['generator'] != 'ZIMS'
            or not isinstance(obj['engine_version'], str)
            or not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){2}', obj['engine_version'])
            or obj['template'] not in ('youtube', 'classic', 'minimal')
            or not _hex(obj['project_id'], 32) or not _hex(obj['revision_id'], 32)
            or type(obj['revision']) is not int or not 1 <= obj['revision'] <= 2**53 - 1
            or not _hex(obj['catalog_sha256'], 64)):
        raise ValueError('Invalid project identity')
    parent = obj['parent_revision']
    if ((obj['revision'] == 1 and parent is not None)
            or (obj['revision'] > 1 and (not _hex(parent, 32) or parent == obj['revision_id']))):
        raise ValueError('Invalid project parent')
    settings = obj['settings']
    if (not isinstance(settings, dict) or safe_settings(settings) != settings
            or any(type(settings[k]) is not int for k in _RANGES.keys() & settings.keys())):
        raise ValueError('Invalid encoder settings')
    if not isinstance(obj['items'], list) or not obj['items']:
        raise ValueError('Expected an ordered media list')
    seen = set()
    for row in obj['items']:
        if (not isinstance(row, dict) or set(row) != {'id', 'source', 'sha256'}
                or not isinstance(row['id'], str) or not re.fullmatch('[a-zA-Z0-9_-]{1,160}', row['id'])
                or row['id'] in seen or not _hex(row['sha256'], 64)
                or row['source'] not in ('youtube', 'external', 'local', 'unknown')
                or (row['source'] == 'youtube' and len(row['id']) != 11)):
            raise ValueError('Invalid project item')
        seen.add(row['id'])
    if manifest is not None:
        if (obj['catalog_sha256'] != _catalog_digest(manifest)
                or obj['template'] != manifest.get('template')
                or len(obj['items']) != len(manifest['videos'])):
            raise ValueError('Project and player catalog disagree')
        for record, video in zip(obj['items'], manifest['videos']):
            if not isinstance(video, dict) or record['id'] != video.get('id'):
                raise ValueError('Project and player item order disagree')


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Duplicate project key')
    return obj


def _decode(data, manifest=None):
    if len(data) > MAX_BYTES:
        raise ValueError('Project metadata exceeds 8 MiB')
    obj = json.loads(data.decode('utf-8'), object_pairs_hook=_unique)
    _validate(obj, manifest)
    return obj


def summary(project):
    return {k: v for k, v in project.items() if k != 'items'}


def read(archive, manifest):
    item = archive.get_metadata_item(KEY)
    if item.size > MAX_BYTES or item.mimetype.partition(';')[0] != 'application/json':
        raise ValueError('Invalid project size or MIME type')
    if not isinstance(manifest, dict) or not isinstance(manifest.get('videos'), list):
        raise ValueError('No matching Lilith catalog')
    return _decode(bytes(item.content), manifest)


def source_hashes(ws, project):
    """Local inputs can differ from the packaged bytes even after a lossless remux."""
    hashes = {}
    for row in project['items']:
        if row['source'] != 'local':
            continue
        path = Path(ws) / 'meta' / (row['id'] + '.json')
        if path.is_file():
            info = json.loads(path.read_bytes())
            if _hex(info.get('input_sha256'), 64):
                hashes[row['id']] = info['input_sha256']
    return hashes


def encode_sources(project, hashes):
    # Keep the strict v1 ZIMSProject record readable by pre-update clients.
    return encode(dict(schema=1, revision_id=project['revision_id'], sha256=hashes))


def read_sources(archive, project):
    if SOURCES not in archive.metadata_keys:
        return {}
    item = archive.get_metadata_item(SOURCES)
    if (not project or item.size > MAX_BYTES
            or item.mimetype.partition(';')[0] != 'application/json'):
        raise ValueError('Expected bounded JSON and an embedded project')
    obj = json.loads(bytes(item.content).decode('utf-8'), object_pairs_hook=_unique)
    if (not isinstance(obj, dict) or set(obj) != {'schema', 'revision_id', 'sha256'}
            or type(obj['schema']) is not int or obj['schema'] != 1
            or obj['revision_id'] != project['revision_id'] or not isinstance(obj['sha256'], dict)):
        raise ValueError('Invalid source revision or schema')
    local = {row['id'] for row in project['items'] if row['source'] == 'local'}
    if any(k not in local or not _hex(v, 64) for k, v in obj['sha256'].items()):
        raise ValueError('Invalid local source fingerprint')
    return obj['sha256']


def load_state(ws):
    path = Path(ws) / STATE
    if not path.is_file():
        return None
    with path.open('rb') as f:
        return _decode(f.read(MAX_BYTES + 1))


def save_state(ws, data):
    """Save lineage separately from categories.json, which is rewritten during builds."""
    with tempfile.TemporaryDirectory(dir=ws, prefix='.project-') as tmp:
        path = Path(tmp) / STATE
        path.write_bytes(data)
        os.replace(path, Path(ws) / STATE)


def encode(project):
    data = json.dumps(project, separators=(',', ':'), allow_nan=False).encode('utf-8')
    if len(data) > MAX_BYTES:
        raise ValueError('Project metadata exceeds 8 MiB')
    return data


class FileChecks:
    """Share verified digests across recovery validation and packaging in one job."""
    def __init__(self):
        self._verified = {}

    @staticmethod
    def _stamp(path):
        st = path.stat()
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns

    def digest(self, path, check_cancel):
        check_cancel()
        path = Path(path)
        stamp = self._stamp(path)
        if path in self._verified:
            previous, sha = self._verified[path]
            if stamp != previous:
                raise ValueError(f'File changed during build: {path.name}')
            return sha
        digest = hashlib.sha256()
        with path.open('rb') as f:
            while block := f.read(1024 * 1024):
                check_cancel()
                digest.update(block)
        sha = digest.hexdigest()
        self._verified[path] = stamp, sha
        return sha

    def check_unchanged(self):
        for path, (stamp, _) in self._verified.items():
            if self._stamp(path) != stamp:
                raise ValueError(f'File changed during build: {path.name}')


def create(ws, manifest, files, sources, settings, check_cancel, *, engine_version, checks, linked):
    previous = load_state(ws) or {}
    old = {row['id']: row for row in previous.get('items', [])}
    media = {key: path for key, path in files if key.startswith('videos/')}
    items = []
    for row in manifest['videos']:
        key = row['id']
        if row['src'] not in media:
            raise ValueError(f'Missing media for {key}')
        # Linked media is verified while streaming into the staged archive.
        region = linked.get(row['src'])
        sha = region.sha256 if region else checks.digest(media[row['src']], check_cancel)
        source = sources.get(key, 'unknown')
        if source == 'unknown' and old.get(key, {}).get('sha256') == sha:
            source = old[key]['source']
        items.append(dict(id=key, source=source, sha256=sha))
    project = dict(schema=SCHEMA, generator='ZIMS', engine='lilith',
                   engine_version=engine_version, layout_version=LAYOUT_VERSION,
                   project_id=previous.get('project_id') or uuid.uuid4().hex,
                   revision=previous.get('revision', 0) + 1, revision_id=uuid.uuid4().hex,
                   parent_revision=previous.get('revision_id'), template=manifest['template'],
                   catalog_sha256=_catalog_digest(manifest), items=items,
                   settings=safe_settings(settings) if settings is not None else previous.get('settings', {}))
    _validate(project, manifest)
    return project

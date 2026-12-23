"""Read-only media ranges for linked Lilith workspaces. No offsets come from a workspace."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from pathlib import Path
import struct

from hub.zim_reader import lookup, open_archive, portable_parts

BLOCK = 1024 * 1024


def identity(archive, source):
    if archive.is_multipart:
        raise ValueError('Virtual editing needs a single ZIM file. Use full recovery for split archives.')
    return dict(path=str(source), size=archive.filesize, uuid=str(archive.uuid), checksum=archive.checksum)


def stamp(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def source_path(base):
    path = Path(base['path'])
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError('Original ZIM unavailable. Restore it at its original location.')
    if path.stat().st_size != base['size']:
        raise ValueError('Original ZIM changed. Open it as a new workspace.')
    return path


@dataclass
class Region:
    path: Path
    offset: int
    size: int
    sha256: str = ''
    verified: bool = False
    error: str = ''

    def chunks(self):
        with self.path.open('rb') as stream:
            stream.seek(self.offset)
            remaining = self.size
            while remaining:
                block = stream.read(min(remaining, BLOCK))
                if not block:
                    raise OSError('Incomplete media in original ZIM')
                remaining -= len(block)
                yield block

    def provider(self, stop_event):
        # libzim consumes providers on worker threads. Check the result after
        # Creator closes, without raising a digest mismatch across the C++ boundary.
        from libzim.writer import Blob, ContentProvider
        region = self

        class Provider(ContentProvider):
            def get_size(self):
                return region.size

            def gen_blob(self):
                # Exceptions escaping a Python feed callback can crash the native
                # worker. End the feed and report the failure on the calling thread.
                try:
                    digest = hashlib.sha256()
                    for block in region.chunks():
                        if stop_event and stop_event.is_set():
                            return
                        digest.update(block)
                        yield Blob(block)
                    region.verified = digest.hexdigest() == region.sha256
                except Exception as exc:
                    region.error = str(exc) or 'Media read failed'

        return Provider()


@contextmanager
def writing(creator, regions, check_cancel):
    """Translate an interrupted native write after all worker callbacks return."""
    try:
        with creator:
            yield
    finally:
        check_cancel()
        for rel, region in regions.items():
            if region.error:
                raise OSError(f'Could not stream {rel}: {region.error}') from None


class Ranges:
    """Resolve only ZIM v6 C-namespace items in uncompressed clusters.

    The Python reader exposes a whole Item.content view. Use its exact path,
    directory index and size to cross-check bounded reads from the same file.
    Compressed content, unknown layouts and redirects never use this shortcut.
    """
    def __init__(self, archive, stream):
        self.archive = archive
        self.stream = stream
        self.limit = archive.filesize
        magic, major, _, _, self.entries, self.clusters, self.paths, _, self.table, _, _, _, end = (
            self.read(0, '<IHH16sIIQQQQIIQ'))
        if (magic != 0x044D495A or major != 6 or end + 16 != self.limit
                or self.paths + 8 * self.entries > end or self.table + 8 * self.clusters > end):
            raise ValueError('Unsupported ZIM layout. Use full recovery.')
        self.limit = end

    def read(self, offset, fmt):
        n = struct.calcsize(fmt)
        if offset < 0 or offset + n > self.limit:
            raise ValueError('Invalid ZIM offset')
        self.stream.seek(offset)
        data = self.stream.read(n)
        if len(data) != n:
            raise ValueError('Truncated ZIM structure')
        return struct.unpack(fmt, data)

    def media(self, rel, size):
        portable_parts(rel)
        entry = lookup(self.archive, rel)
        if not rel.startswith('videos/') or not entry or entry.is_redirect:
            raise ValueError(f'Invalid linked media: {rel}')
        item = entry.get_item()
        index = getattr(item, '_index', -1)
        if not 0 <= index < self.entries or item.size != size:
            raise ValueError(f'Invalid linked media index or size: {rel}')
        directory, = self.read(self.paths + index * 8, '<Q')
        mime, _, namespace, _, cluster, blob = self.read(directory, '<HBBIII')
        name = rel.encode('utf-8') + b'\0'
        if (namespace != ord('C') or mime >= 0xfffd or cluster >= self.clusters
                or self.read(directory + 16, f'{len(name)}s')[0] != name):
            raise ValueError(f'Unsupported linked media entry: {rel}')
        position, = self.read(self.table + 8 * cluster, '<Q')
        flags, = self.read(position, '<B')
        if flags not in (1, 17):
            raise ValueError('Virtual editing requires uncompressed media. Use full recovery.')
        # The first offset gives the size of the offset table including the end marker.
        fmt = 'Q' if flags == 17 else 'I'
        width = struct.calcsize('<' + fmt)
        start = position + 1
        first, = self.read(start, '<' + fmt)
        if first % width or (blob + 2) * width > first:
            raise ValueError('Invalid media offset table')
        lo, hi = self.read(start + blob * width, '<' + fmt * 2)
        if lo < first or hi - lo != size or start + hi > self.limit:
            raise ValueError(f'Invalid media range: {rel}')
        return Region(Path(self.stream.name), start + lo, size)


def link(source, archive, records, hashes, check, progress):
    """Verify the base media once without extracting MP4 or M4A into the workspace."""
    base = identity(archive, source)
    total = sum(row['size'] for row in records.values())
    done = 0
    with source.open('rb') as stream:
        ranges = Ranges(archive, stream)
        for row in records.values():
            rel = row['files'][0]
            digest = hashlib.sha256()
            for block in ranges.media(rel, row['size']).chunks():
                check()
                digest.update(block)
                done += len(block)
                if progress:
                    progress(done, total)
            hashes[rel] = digest.hexdigest()
    return base, total


def selected(state, manifest, target, check):
    """Reopen a verified base and resolve selected IDs afresh for this build."""
    base = state['virtual']
    source = source_path(base)
    if target.resolve() == source or (target.exists() and target.samefile(source)):
        raise ValueError('Output cannot replace the original ZIM')
    before = stamp(source)
    output_stamp = stamp(target) if target.exists() else None
    archive = open_archive(source)
    if identity(archive, source) != base or not archive.has_checksum or not archive.check():
        raise ValueError('Original ZIM changed or failed checksum verification')
    regions = {}
    with source.open('rb') as stream:
        ranges = Ranges(archive, stream)
        for row in manifest['videos']:
            check()
            record = state['records'].get(row['id'])
            if not record:
                continue
            rel = row['src']
            if rel != record['files'][0] or row['size'] != record['size']:
                raise ValueError('Linked media changed in workspace')
            region = ranges.media(rel, row['size'])
            region.sha256 = state['hashes'][rel]
            regions[rel] = region

    def verify():
        if target.is_symlink() or (stamp(target) if target.exists() else None) != output_stamp:
            raise ValueError('Output changed during repack')
        if stamp(source) != before:
            raise ValueError('Original ZIM changed during build')
        for rel, region in regions.items():
            if not region.verified:
                raise ValueError(f'Linked media checksum mismatch: {rel}')

    return regions, verify

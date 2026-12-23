"""Read ZIM contents without executing bundled code or touching the original."""
from pathlib import Path
import re
import shutil
import unicodedata


def open_archive(path):
    from libzim.reader import Archive
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError('Select a ZIM file')
    return Archive(str(path))


def entries(archive, prefix=''):
    if prefix and hasattr(archive, 'find_by_path'):
        yield from archive.find_by_path(prefix)
        return
    if hasattr(archive, 'iter_by_path'):
        source = archive.iter_by_path()
    else:
        source = (archive.get_entry_by_id(i) for i in range(archive.entry_count))
    for entry in source:
        if entry.path.startswith(prefix):
            yield entry


def inventory(archive, prefix=''):
    """Yield one record at a time. Do not dereference or read media bodies."""
    for entry in entries(archive, prefix):
        row = dict(path=entry.path, title=entry.title, redirect=None, mime=None, size=None)
        if entry.is_redirect:
            row['redirect'] = entry.get_redirect_entry().path
        else:
            item = entry.get_item()
            row.update(mime=item.mimetype, size=item.size)
        yield row


def lookup(archive, path):
    # libzim accepts some legacy aliases. Require the path the user actually saw.
    try:
        entry = archive.get_entry_by_path(path)
    except KeyError:
        return None
    return entry if entry.path == path else None


def inspect_archive(archive, check_links=False, *, include_project=False):
    """Return a JSON-compatible summary and a separate optional recovered catalog."""
    from . import zim_project
    from .zim_catalog import read_catalog

    report = dict(entries=archive.entry_count, articles=archive.article_count,
                  metadata={}, metadata_keys=sorted(archive.metadata_keys),
                  title_index=archive.has_title_index, fulltext_index=archive.has_fulltext_index,
                  main=None, illustrations=[], issues=[], issue_count=0, links_checked=False)

    def issue(message):
        report['issue_count'] += 1
        if len(report['issues']) < 50:
            report['issues'].append(message[:500])

    if archive.has_main_entry:
        try:
            report['main'] = archive.main_entry.get_item().path
        except (KeyError, RuntimeError):
            issue('Main entry cannot be resolved')
    else:
        issue('No main entry')
    for key in ('Name', 'Title', 'Language', 'Creator', 'Publisher', 'Description', 'Date', 'Tags'):
        if key in report['metadata_keys']:
            item = archive.get_metadata_item(key)
            if item.size <= 65536:
                report['metadata'][key] = bytes(item.content).decode('utf-8', 'replace')
            else:
                issue(f'Skipped oversized metadata field {key}')
    for image in archive.get_illustrations_info():
        report['illustrations'].append(dict(width=image.width, height=image.height, scale=image.scale))

    manifest = read_catalog(archive, report, issue)
    if zim_project.KEY in report['metadata_keys']:
        try:
            if report['layout'] != 'lilith':
                raise ValueError('No matching Lilith catalog')
            project = zim_project.read(archive, manifest)
        except zim_project.UnsupportedSchema as exc:
            report['project_status'] = 'unsupported'
            issue(str(exc))
        except (ValueError, KeyError, RuntimeError, RecursionError) as exc:
            report['project_status'] = 'invalid'
            issue(f'Invalid ZIMSProject: {exc}')
        else:
            report['project_status'] = 'embedded'
            report['project'] = project if include_project else zim_project.summary(project)
    elif report['layout'] == 'lilith':
        report['project_status'] = 'legacy'

    if zim_project.SOURCES in report['metadata_keys']:
        try:
            hashes = zim_project.read_sources(archive, project if report.get('project_status') == 'embedded' else None)
        except (ValueError, KeyError, RuntimeError, RecursionError) as exc:
            issue(f'Invalid ZIMSSources: {exc}')
        else:
            report['local_fingerprints'] = len(hashes)
            if include_project:
                report['input_hashes'] = hashes

    if check_links:
        from .zim_assets import check_assets
        report['links_checked'] = True
        report['documents_scanned'] = check_assets(archive, issue)
    report['recovery'] = ('inventory-only' if manifest is None else
                          'review' if report['issue_count'] else 'catalog')
    report['reusable'] = {
        'lilith': 'Packaged media and player records. Original sources need relinking.',
        'luna-mirror': 'Mirrored pages and recorded page URLs. Crawl history is unavailable.',
        'luna-wiki': 'Rendered articles. The original importer is uncertain.',
        'luna-course': 'Published lessons and attachments. Course source may be incomplete.',
        'luna-documents': 'Rendered documents and attached PDFs. Check original downloads separately.',
    }.get(report['layout'], 'Individual files. No reliable project catalog.')
    return report, manifest


_DEVICE = re.compile(r'^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)$', re.I)


def portable_parts(path):
    """Fail closed across POSIX, Windows and case-insensitive shared storage."""
    if len(path) > 4096 or path.count('/') >= 128:
        raise ValueError('Archive path is too long or too deeply nested')
    parts = path.split('/')
    for part in parts:
        if (not part or part.endswith((' ', '.')) or not part.isprintable()
                or any(c in part for c in '\\:*?"<>|')
                or _DEVICE.fullmatch(part.split('.')[0].rstrip())):
            raise ValueError(f'Unsafe or non-portable archive path {path!r}')
    return parts


def selection(archive, picks):
    """Validate an entire portable selection, including items left inside a virtual base."""
    files = {}
    names = {}
    for pick in dict.fromkeys(picks):
        folder = pick.endswith('/')
        portable_parts(pick[:-1] if folder else pick)
        matches = entries(archive, pick) if folder else [lookup(archive, pick)]
        found = False
        for entry in matches:
            if entry is None:
                break
            found = True
            path = entry.path
            if path in files:
                continue
            if entry.is_redirect:
                raise ValueError(f'{path!r} redirects to {entry.get_redirect_entry().path!r}. Select the target.')
            parts = portable_parts(path)
            # Check intermediate components as well as the final filename.
            for i in range(1, len(parts) + 1):
                name = '/'.join(parts[:i])
                key = unicodedata.normalize('NFC', name).casefold()
                kind = (name, i == len(parts))
                if names.setdefault(key, kind) != kind:
                    raise ValueError(f'Conflicting archive paths at {name!r}')
            files[path] = entry.get_item().size
        if not found:
            raise ValueError(f'No exact match for {pick!r}')
    if not files:
        raise ValueError('Select at least one file or folder')
    return files


def extract(archive, picks, output, *, on_copy=None, check_cancel=None):
    """Extract selected files only, under a new, exclusively created directory."""
    output = Path(output).expanduser().absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'Destination already exists: {output}')
    files = selection(archive, picks)
    total = sum(files.values())
    if total > shutil.disk_usage(output.parent).free:
        raise OSError(f'Not enough free space for {total:,} bytes')
    output.mkdir(mode=0o700)
    try:
        base = output.resolve(strict=True)
        done = 0
        for path, size in files.items():
            if check_cancel:
                check_cancel()
            dest = output.joinpath(*path.split('/'))
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.parent.resolve(strict=True).is_relative_to(base):
                raise ValueError('Output directory changed during extraction')
            item = archive.get_entry_by_path(path).get_item()
            # libzim exposes a view of one item. Avoid a second full bytes copy.
            with dest.open('xb') as stream, item.content as data:
                if data.nbytes != size:
                    raise OSError(f'Incomplete data for {path!r}')
                for offset in range(0, size, 1024 * 1024):
                    if check_cancel:
                        check_cancel()
                    chunk = data[offset:offset + 1024 * 1024]
                    if stream.write(chunk) != chunk.nbytes:
                        raise OSError(f'Incomplete write for {path!r}')
                done += size
                if on_copy:
                    on_copy(path, data, done, total)
    except BaseException:
        shutil.rmtree(output, ignore_errors=True)
        raise
    return len(files), total

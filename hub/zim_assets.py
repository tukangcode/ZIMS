"""Optional static dependency checks. Never run scripts or request URLs."""
import re
from urllib.parse import quote, unquote, urljoin, urlsplit

from .zim_reader import entries, lookup

MAX_DOCUMENT = 2 * 1024 * 1024
_CSS = re.compile(r"""(?:url\(\s*['"]?|@import\s+['"])([^'"()\s]+)""", re.I)


def _references(text, base, css):
    if css:
        for match in _CSS.finditer(text):
            yield base, match[1]
        return
    from lxml import html
    from lxml.etree import ParserError
    if not text.strip():
        return
    try:
        root = html.fromstring(text, parser=html.HTMLParser(no_network=True))
    except ParserError as exc:
        raise ValueError('unreadable HTML') from exc
    base_tag = root.find('.//base[@href]')
    if base_tag is not None:
        base = urljoin(base, base_tag.get('href'))
    for node, attr, link, _ in root.iterlinks():
        if node.tag != 'base' and attr not in ('action', 'formaction'):
            yield base, link
    for node in root.iter('img', 'source'):
        srcset = node.get('srcset', '')
        if 'data:' not in srcset.lower():
            for candidate in srcset.split(','):
                if candidate.strip():
                    yield base, candidate.split()[0]
    for node in root.iter('video'):
        if node.get('poster'):
            yield base, node.get('poster')


def check_assets(archive, issue):
    scanned = 0
    for entry in entries(archive):
        if entry.is_redirect:
            continue
        item = entry.get_item()
        mime = item.mimetype.partition(';')[0].lower()
        if mime not in ('text/html', 'application/xhtml+xml', 'text/css'):
            continue
        if item.size > MAX_DOCUMENT:
            issue(f'{entry.path}: skipped document over 2 MiB')
            continue
        base = 'https://archive.invalid/' + quote(entry.path)
        try:
            text = bytes(item.content).decode('utf-8')
            for origin, link in _references(text, base, mime == 'text/css'):
                link = link.strip()
                if not link or link.startswith(('#', '//')):
                    continue
                try:
                    if urlsplit(link).scheme:
                        continue
                    url = urlsplit(urljoin(origin, link))
                except ValueError:
                    issue(f'{entry.path}: malformed link')
                    continue
                if url.netloc != 'archive.invalid':
                    continue
                path = unquote(url.path.lstrip('/'))
                if path.endswith('/') or not path:
                    path += 'index.html'
                if lookup(archive, path) is None:
                    issue(f'{entry.path}: missing {path}')
            scanned += 1
        except (ValueError, RuntimeError) as exc:
            issue(f'{entry.path}: incomplete link scan ({exc})')
    return scanned

"""
engines/m2_warc_mirror/warc_mirror.py — Method 2:
  2A) Convert existing .warc / .warc.gz / .wacz -> Kiwix-ready .zim
  2B) Crawl website politely -> Save standard ISO 28500 .warc.gz -> Convert WARC to .zim
      -> Optionally delete WARC & workspace cache right after ZIM finishes (SSD saver!)
"""
import datetime
import gzip
import hashlib
import json
import os
import posixpath
import re
import shutil
import urllib.error
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections import deque

from lxml import etree, html as LH

from core.ai_engine import ai_stitch_and_organize
from core.config import OUT_DIR, TEMPLATES_DIR, WORKSPACES, slugify
from core.crawl_net import CrawlClient, ChallengeError, canonical_url, decode_body, is_challenge
from core.html_cleaner import crosslink_pages, parse_document
from core.nextjs_extractor import extract_nextjs_info, render_lesson_with_image
from core.zim_builder import JobCancelled, package_workspace_to_zim
from engines.m1_html_stitcher.stitcher import render_wiki_article_html

CAPTCHA_HINTS = (
    'cf-turnstile', 'g-recaptcha', 'h-captcha',
    'just a moment...', 'verify you are human', 'attention required! | cloudflare',
)


def _url_to_relpath(url, content_type=''):
    u = urllib.parse.urlparse(url)
    host = re.sub(r'[^a-zA-Z0-9.-]', '_', (u.hostname or 'site').lower())
    path = urllib.parse.unquote(u.path or '/')
    if not path or path.endswith('/'):
        path = path + 'index.html'
    parts = [re.sub(r'[^a-zA-Z0-9._-]', '_', p) for p in path.lstrip('/').split('/') if p and p not in ('.', '..')]
    if not parts:
        parts = ['index.html']
    last = parts[-1]
    ext = os.path.splitext(last)[1].lower()
    ct = (content_type or '').split(';')[0].strip().lower()
    if not ext:
        if 'html' in ct:
            parts[-1] = last + '.html'
        elif 'css' in ct:
            parts[-1] = last + '.css'
        elif 'javascript' in ct:
            parts[-1] = last + '.js'
        elif 'png' in ct:
            parts[-1] = last + '.png'
        elif 'jpeg' in ct:
            parts[-1] = last + '.jpg'
        elif 'webp' in ct:
            parts[-1] = last + '.webp'
        elif 'svg' in ct:
            parts[-1] = last + '.svg'
        else:
            parts[-1] = last + '.html'
    if u.query:
        qh = hashlib.sha1(u.query.encode('utf-8')).hexdigest()[:8]
        stem, e2 = os.path.splitext(parts[-1])
        parts[-1] = f'{stem}_{qh}{e2}'
    return 'site/' + host + '/' + '/'.join(parts)


_CSS_URL_RE = re.compile(r'url\(\s*([\'"]?)([^)\'"]+)\1\s*\)', re.I)


def _lookup_rel(url_to_rel, absu):
    for key in (absu, absu.rstrip('/'), canonical_url(absu), canonical_url(absu).rstrip('/')):
        if key in url_to_rel:
            return url_to_rel[key]
    return None


def _rewrite_css_urls(css_bytes, css_url, css_rel, url_to_rel):
    text = decode_body(css_bytes, 'text/css')
    css_dir = posixpath.dirname(css_rel)

    def _sub(m):
        quote = m.group(1) or ''
        raw_u = m.group(2).strip()
        if not raw_u or raw_u.startswith(('data:', '#')):
            return m.group(0)
        absu = urllib.parse.urljoin(css_url, raw_u).split('#')[0]
        target_rel = _lookup_rel(url_to_rel, absu)
        if target_rel:
            return f'url({quote}{posixpath.relpath(target_rel, css_dir)}{quote})'
        return m.group(0)

    return _CSS_URL_RE.sub(_sub, text).encode('utf-8')


def _rewrite_links(html_bytes, page_url, page_rel, url_to_rel):
    text = decode_body(html_bytes, 'text/html')
    try:
        doc = LH.fromstring(text)
    except Exception:
        return html_bytes, '', ''

    title_nodes = doc.xpath('//title')
    title = re.sub(r'\s+', ' ', title_nodes[0].text_content()).strip()[:140] if title_nodes else ''
    plain = re.sub(r'\s+', ' ', doc.text_content() or '').strip()[:260]

    page_dir = posixpath.dirname(page_rel)
    for el in doc.xpath('//*[@href or @src or @data-src or @srcset]'):
        # Promote lazy-loaded data-src when src is missing or placeholder
        dsrc = (el.get('data-src') or '').strip()
        if dsrc and not dsrc.startswith(('data:', '#')):
            absu = urllib.parse.urljoin(page_url, dsrc).split('#')[0]
            target_rel = _lookup_rel(url_to_rel, absu)
            if target_rel:
                el.set('src', posixpath.relpath(target_rel, page_dir))
                el.attrib.pop('data-src', None)
        for attr in ('href', 'src'):
            val = (el.get(attr) or '').strip()
            if not val or val.startswith(('#', 'data:', 'mailto:', 'javascript:')):
                continue
            absu = urllib.parse.urljoin(page_url, val).split('#')[0]
            target_rel = _lookup_rel(url_to_rel, absu)
            if target_rel:
                el.set(attr, posixpath.relpath(target_rel, page_dir))
        srcset = (el.get('srcset') or '').strip()
        if srcset:
            new_parts = []
            for item in srcset.split(','):
                bits = item.strip().split()
                if not bits:
                    continue
                absu = urllib.parse.urljoin(page_url, bits[0]).split('#')[0]
                t_rel = _lookup_rel(url_to_rel, absu)
                if t_rel:
                    bits[0] = posixpath.relpath(t_rel, page_dir)
                new_parts.append(' '.join(bits))
            if new_parts:
                el.set('srcset', ', '.join(new_parts))

    out = etree.tostring(doc, encoding='unicode', method='html').encode('utf-8')
    return out, title, plain


# ---------------- Standard WARC 1.0 Writer (Pure Stdlib, Multi-Member .warc.gz) ----------------
def _warc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _append_warc_record(warc_gz_path, warc_headers, payload_bytes):
    """Append one standard gzip-compressed WARC/1.0 record (ISO 28500 compliant)."""
    lines = ['WARC/1.0']
    for k, v in warc_headers:
        lines.append(f'{k}: {v}')
    lines.append(f'Content-Length: {len(payload_bytes)}')
    raw_record = ('\r\n'.join(lines) + '\r\n\r\n').encode('utf-8') + payload_bytes + b'\r\n\r\n'
    with gzip.open(warc_gz_path, 'ab', compresslevel=6) as gf:
        gf.write(raw_record)


def _write_warcinfo(warc_gz_path, software='Luna Web Archive Studio 1.0'):
    info_body = f'software: {software}\r\nformat: WARC File Format 1.0\r\n'.encode('utf-8')
    _append_warc_record(warc_gz_path, [
        ('WARC-Type', 'warcinfo'),
        ('WARC-Date', _warc_now()),
        ('WARC-Record-ID', f'<urn:uuid:{uuid.uuid4()}>'),
        ('Content-Type', 'application/warc-fields'),
    ], info_body)


_STATUS_TEXT = {200: 'OK', 201: 'Created', 203: 'Non-Authoritative Information', 204: 'No Content',
                206: 'Partial Content', 301: 'Moved Permanently', 302: 'Found', 304: 'Not Modified'}


def _write_warc_response(warc_gz_path, url, status_code, content_type, body_bytes):
    http_hdr = (
        f'HTTP/1.1 {status_code} {_STATUS_TEXT.get(status_code, "OK")}\r\n'
        f'Content-Type: {content_type or "application/octet-stream"}\r\n'
        f'Content-Length: {len(body_bytes)}\r\n\r\n'
    ).encode('latin-1', errors='replace')
    payload = http_hdr + body_bytes
    _append_warc_record(warc_gz_path, [
        ('WARC-Type', 'response'),
        ('WARC-Target-URI', url),
        ('WARC-Date', _warc_now()),
        ('WARC-Record-ID', f'<urn:uuid:{uuid.uuid4()}>'),
        ('Content-Type', 'application/http; msgtype=response'),
    ], payload)


# ---------------- Standard WARC / WARC.GZ / WACZ Reader ----------------
def _iter_warc_records(stream):
    while True:
        line = stream.readline()
        if not line:
            break
        if not line.startswith(b'WARC/'):
            continue
        hdrs = {}
        while True:
            hl = stream.readline()
            if not hl or hl in (b'\r\n', b'\n'):
                break
            if b':' in hl:
                k, _, v = hl.partition(b':')
                hdrs[k.decode('latin-1').strip().lower()] = v.decode('latin-1').strip()
        clen = int(hdrs.get('content-length') or 0)
        payload = stream.read(clen) if clen > 0 else b''
        yield hdrs, payload


def _unchunk_http_body(body):
    out = bytearray()
    i, n = 0, len(body)
    while i < n:
        crlf = body.find(b'\r\n', i)
        if crlf < 0:
            break
        size_hex = body[i:crlf].split(b';', 1)[0].strip()
        try:
            sz = int(size_hex, 16)
        except ValueError:
            return body
        if sz == 0:
            break
        start = crlf + 2
        out.extend(body[start:start + sz])
        i = start + sz + 2
    return bytes(out) if out else body


def _decode_http_body(body, http_headers):
    te = (http_headers.get('transfer-encoding') or '').lower()
    if 'chunked' in te:
        body = _unchunk_http_body(body)
    ce = (http_headers.get('content-encoding') or '').lower()
    if 'gzip' in ce or (ce == '' and body[:2] == b'\x1f\x8b' and 'html' in (http_headers.get('content-type') or '').lower()):
        try:
            body = gzip.decompress(body)
        except Exception:
            pass
    elif 'deflate' in ce:
        try:
            body = zlib.decompress(body)
        except Exception:
            try:
                body = zlib.decompress(body, -zlib.MAX_WBITS)
            except Exception:
                pass
    return body


def _extract_warc_stream(raw_stream, ws, url_to_rel, html_records, css_records=None):
    saved = 0
    for hdrs, payload in _iter_warc_records(raw_stream):
        if hdrs.get('warc-type') != 'response':
            continue
        url = (hdrs.get('warc-target-uri') or '').strip('<> ').split('#')[0]
        if not url.startswith(('http://', 'https://')):
            continue
        sep = b'\r\n\r\n' if b'\r\n\r\n' in payload else b'\n\n'
        if sep not in payload:
            continue
        h_raw, _, body = payload.partition(sep)
        h_lines = h_raw.decode('latin-1', errors='replace').splitlines()
        if not h_lines or ' 200' not in h_lines[0]:
            continue
        http_hdrs = {}
        for hl in h_lines[1:]:
            if ':' in hl:
                hk, _, hv = hl.partition(':')
                http_hdrs[hk.strip().lower()] = hv.strip()
        ct = http_hdrs.get('content-type', '')
        body = _decode_http_body(body, http_hdrs)
        rel = _url_to_relpath(url, ct)
        dst = os.path.join(ws, *rel.split('/'))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'wb') as fh:
            fh.write(body)
        url_to_rel[url] = rel
        url_to_rel[url.rstrip('/')] = rel
        url_to_rel[canonical_url(url)] = rel
        url_to_rel[canonical_url(url).rstrip('/')] = rel
        if 'html' in ct.lower():
            html_records.append((url, rel, dst))
        elif css_records is not None and ('css' in ct.lower() or rel.lower().endswith('.css')):
            css_records.append((url, rel, dst))
        saved += 1
    return saved


def _dir_size(path):
    if not path or not os.path.exists(path):
        return 0
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for r, _, fs in os.walk(path):
        for f in fs:
            try:
                total += os.path.getsize(os.path.join(r, f))
            except OSError:
                pass
    return total


def _normalize_prefix_path(start_url, prefix_filter='', lock_to_start_path=True):
    """Resolve strict URL path prefix (e.g. '/recipe' from 'https://example.com/recipe' or '/recipe')."""
    pu = urllib.parse.urlparse(start_url)
    pf = (prefix_filter or '').strip()
    if pf:
        if pf.startswith(('http://', 'https://')):
            path_prefix = urllib.parse.urlparse(pf).path or '/'
        else:
            path_prefix = '/' + pf.lstrip('/')
    elif lock_to_start_path:
        p = pu.path or '/'
        if '.' in posixpath.basename(p) and p != '/':
            p = posixpath.dirname(p)
        path_prefix = p or '/'
    else:
        path_prefix = '/'
    if path_prefix != '/':
        path_prefix = path_prefix.rstrip('/')
    return path_prefix


def _url_matches_prefix(url, host, path_prefix):
    """Exact path-boundary check: '/recipe' matches '/recipe' and '/recipe/...', NOT '/recipes-shop'."""
    u = urllib.parse.urlparse(url)
    if (u.hostname or '').lower() != (host or '').lower():
        return False
    if path_prefix == '/':
        return True
    p = u.path or '/'
    return p == path_prefix or p.startswith(path_prefix + '/')


def _build_clean_wiki_from_warc(ws, slug, title, html_records, url_to_rel, use_ai=False, ai_cfg=None,
                                language='eng', description='', enable_ftindex=True, delete_warc_cache=True,
                                log=print, progress_cb=None, stop_event=None, _pct_base=55.0, _pct_span=45.0):
    """Convert crawled WARC HTML pages into clean reader-mode articles with AI categorization & cross-links."""
    art_dir = os.path.join(ws, 'articles')
    assets_dir = os.path.join(ws, 'assets')
    os.makedirs(art_dir, exist_ok=True)
    os.makedirs(assets_dir, exist_ok=True)

    # Copy downloaded image assets from ws/site/... into ws/assets/ and build remap
    asset_remap = {}
    for orig_u, rel in url_to_rel.items():
        ext = os.path.splitext(rel)[1].lower()
        if ext in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.avif'):
            src_f = os.path.join(ws, *rel.split('/'))
            if os.path.isfile(src_f):
                dst_name = f'web_{hashlib.sha1(orig_u.encode()).hexdigest()[:14]}{ext}'
                dst_f = os.path.join(assets_dir, dst_name)
                if not os.path.exists(dst_f):
                    shutil.copy2(src_f, dst_f)
                asset_remap[orig_u] = '../assets/' + dst_name
                asset_remap[orig_u.rstrip('/')] = '../assets/' + dst_name

    pages = []
    used_slugs = set()
    for url, rel, dst in html_records:
        raw = open(dst, 'rb').read()
        parsed = parse_document(raw, os.path.basename(rel), assets_dir, reader_mode=True, rel_asset_prefix='../assets/')
        # Rewrite <img src> inside cleaned body_html to our localized ../assets/ copies
        try:
            root = LH.fromstring(f'<div>{parsed["body_html"]}</div>')
            for img in root.xpath('.//img[@src]'):
                sv = (img.get('src') or '').strip()
                if sv.startswith('../assets/'):
                    continue
                absu = urllib.parse.urljoin(url, sv).split('#')[0]
                mapped = asset_remap.get(absu) or asset_remap.get(absu.rstrip('/'))
                if mapped:
                    img.set('src', mapped)
                    img.attrib.pop('srcset', None)
            parsed['body_html'] = ''.join(etree.tostring(c, encoding='unicode', method='html') for c in root)
        except Exception:
            pass

        s0 = slugify(parsed['title'] or os.path.splitext(os.path.basename(rel))[0], 56)
        pslug = s0
        n = 2
        while pslug in used_slugs:
            pslug = f'{s0}_{n}'
            n += 1
        used_slugs.add(pslug)
        pages.append({
            'slug': pslug,
            'source_name': os.path.basename(rel),
            'title': parsed['title'],
            'body_html': parsed['body_html'],
            'headings': parsed['headings'],
            'excerpt': parsed['excerpt'],
            'plain_text': parsed['plain_text'],
            'orig_url': url,
            'categories': [],
            'summary': '',
            'related': [],
            'backlinks': [],
        })

    # Remove raw mirrored ws/site/ so ZIM only packs clean articles + localized assets
    site_dir = os.path.join(ws, 'site')
    if os.path.isdir(site_dir):
        shutil.rmtree(site_dir, ignore_errors=True)

    categories = []
    if use_ai and pages:
        if progress_cb:
            progress_cb('ai', round(_pct_base + _pct_span * 0.4, 1), '✨ AI categorizing & linking pages…')
        try:
            ai_res = ai_stitch_and_organize(
                [{'slug': p['slug'], 'title': p['title'], 'excerpt': p['excerpt'],
                  'headings': [h['text'] if isinstance(h, dict) else str(h) for h in p['headings']]} for p in pages],
                ai_cfg=ai_cfg, mode='wiki', log=log,
            )
            categories = list(ai_res.get('categories') or [])
            pmap = ai_res.get('pages') or {}
            for p in pages:
                info = pmap.get(p['slug'])
                if not info:
                    continue
                if info.get('categories'):
                    p['categories'] = info['categories']
                if info.get('summary'):
                    p['summary'] = info['summary']
                if info.get('related'):
                    p['related'] = info['related']
            log(f'✨ AI organized {len(pmap)} pages into {len(categories)} categories')
        except Exception as e:
            log(f'[WARN] AI organize skipped: {e}')

    crosslink_pages(pages, auto_link_mentions=True)
    page_map = {p['slug']: p for p in pages}
    for p in pages:
        with open(os.path.join(art_dir, p['slug'] + '.html'), 'w', encoding='utf-8') as fh:
            fh.write(render_wiki_article_html(p, page_map, title or slug))

    tdir = os.path.join(TEMPLATES_DIR, 'wiki_reader')
    for f in ('index.html', 'style.css', 'app.js'):
        shutil.copy(os.path.join(tdir, f), os.path.join(ws, f))

    manifest = {
        'title': title or slug,
        'subtitle': f'{len(pages)} archived pages',
        'categories': categories,
        'pages': [
            {
                'slug': p['slug'], 'href': f'articles/{p["slug"]}.html',
                'title': p['title'], 'summary': p['summary'], 'excerpt': p['excerpt'],
                'categories': p['categories'],
                'headings': [h['text'] if isinstance(h, dict) else str(h) for h in p['headings'][:10]],
                'backlinks_count': len(p['backlinks']),
            }
            for p in pages
        ],
    }
    with open(os.path.join(ws, 'data.js'), 'w', encoding='utf-8') as fh:
        fh.write('window.LUNA_MANIFEST=' + json.dumps(manifest, ensure_ascii=False, separators=(',', ':')) + ';\n')

    zim_path = os.path.join(OUT_DIR, slug + '.zim')
    log(f'Packaging Clean Wiki ZIM -> {slug}.zim…')
    res = package_workspace_to_zim(
        ws, zim_path, title=title or slug, name=slug,
        language=language, description=description or f'Offline archive: {title} ({len(pages)} pages)',
        enable_ftindex=enable_ftindex,
        progress_cb=lambda i, n: progress_cb('zim', round(_pct_base + _pct_span * (0.65 + 0.35 * i / max(1, n)), 1), f'ZIM {i}/{n}') if progress_cb else None,
        stop_event=stop_event,
    )
    freed = 0
    if delete_warc_cache:
        freed += _dir_size(ws)
        shutil.rmtree(ws, ignore_errors=True)
        log(f'🧹 Cleaned extracted workspace cache (freed {freed / 1048576:.2f} MiB)')

    res.update({'filename': slug + '.zim', 'pages': len(pages), 'categories': len(categories),
                'freed_bytes': freed, 'method': 'm2_crawl_warc_clean_wiki'})
    return res


# ---------------- Method 2A: Convert WARC / WARC.GZ / WACZ -> ZIM ----------------
def _inject_offline_bar(html_bytes, page_rel):
    """Inject a compact floating 'Archive Index' button on mirrored pages pointing to root index.html."""
    page_dir = posixpath.dirname(page_rel)
    idx_rel = posixpath.relpath('index.html', page_dir)
    pill = (
        f'<a href="{idx_rel}" title="Open Offline Archive Index &amp; Search" '
        'style="position:fixed;right:14px;bottom:14px;z-index:2147483647;'
        'padding:7px 12px;border-radius:999px;background:rgba(15,23,42,.92);color:#e2e8f0;'
        'border:1px solid rgba(56,189,248,.6);font:600 12px/1 -apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;'
        'text-decoration:none;box-shadow:0 6px 20px rgba(0,0,0,.35)">🔍 Archive Index</a>'
    ).encode('utf-8')
    low = html_bytes.lower()
    pos = low.rfind(b'</body>')
    if pos >= 0:
        return html_bytes[:pos] + pill + html_bytes[pos:]
    return html_bytes + pill


def _build_from_warc_impl(warc_path, slug, title, language='eng', description='', enable_ftindex=True,
                    delete_warc_cache=True, clean_content=False, use_ai=False, ai_cfg=None,
                    start_page_mode='index', start_url='',
                    log=print, progress_cb=None, stop_event=None,
                    _pct_base=0.0, _pct_span=100.0):
    """Method 2A: Convert .warc, .warc.gz, or .wacz into a searchable Kiwix ZIM."""
    if not warc_path or not os.path.exists(warc_path):
        raise RuntimeError(f'WARC/WACZ file not found: {warc_path}')

    slug = slugify(slug or title or os.path.splitext(os.path.basename(warc_path))[0])
    ws = os.path.join(WORKSPACES, slug)
    if os.path.isdir(ws):
        shutil.rmtree(ws)
    os.makedirs(ws, exist_ok=True)

    url_to_rel = {}
    html_records = []
    css_records = []
    ext = warc_path.lower()
    log(f'Converting WARC -> ZIM: reading {os.path.basename(warc_path)}…')
    if progress_cb:
        progress_cb('warc_extract', round(_pct_base + _pct_span * 0.2, 1), 'Extracting WARC records…')

    total_saved = 0
    if ext.endswith('.wacz') or ext.endswith('.zip'):
        with zipfile.ZipFile(warc_path, 'r') as zf:
            warc_names = [n for n in zf.namelist() if n.lower().endswith(('.warc', '.warc.gz'))]
            if not warc_names:
                raise RuntimeError('No .warc or .warc.gz archive found inside WACZ/ZIP.')
            for wn in warc_names:
                if stop_event and stop_event.is_set():
                    raise JobCancelled('Cancelled')
                with zf.open(wn) as raw_f:
                    if wn.lower().endswith('.gz'):
                        with gzip.GzipFile(fileobj=raw_f) as gf:
                            total_saved += _extract_warc_stream(gf, ws, url_to_rel, html_records, css_records)
                    else:
                        total_saved += _extract_warc_stream(raw_f, ws, url_to_rel, html_records, css_records)
    elif ext.endswith('.gz'):
        with gzip.open(warc_path, 'rb') as gf:
            total_saved += _extract_warc_stream(gf, ws, url_to_rel, html_records, css_records)
    else:
        with open(warc_path, 'rb') as fh:
            total_saved += _extract_warc_stream(fh, ws, url_to_rel, html_records, css_records)

    log(f'Extracted {total_saved} resources ({len(html_records)} HTML pages) from WARC')
    if not html_records:
        raise RuntimeError('No HTTP 200 HTML pages found in WARC/WACZ.')

    if clean_content:
        return _build_clean_wiki_from_warc(
            ws, slug, title, html_records, url_to_rel, use_ai=use_ai, ai_cfg=ai_cfg,
            language=language, description=description, enable_ftindex=enable_ftindex,
            delete_warc_cache=delete_warc_cache, log=log, progress_cb=progress_cb,
            stop_event=stop_event, _pct_base=_pct_base, _pct_span=_pct_span,
        )

    if progress_cb:
        progress_cb('rewriting', round(_pct_base + _pct_span * 0.5, 1), 'Rewriting offline links & search index…')

    for url, rel, dst in css_records:
        try:
            with open(dst, 'rb') as fh:
                raw_c = fh.read()
            with open(dst, 'wb') as fh:
                fh.write(_rewrite_css_urls(raw_c, url, rel, url_to_rel))
        except Exception:
            pass

    pages_meta = []
    inject_bar = (start_page_mode == 'homepage')
    for url, rel, dst in html_records:
        with open(dst, 'rb') as fh:
            raw = fh.read()
        rewritten, ptitle, excerpt = _rewrite_links(raw, url, rel, url_to_rel)
        if inject_bar:
            rewritten = _inject_offline_bar(rewritten, rel)
        with open(dst, 'wb') as fh:
            fh.write(rewritten)
        pages_meta.append({
            'href': rel, 'orig_url': url,
            'title': ptitle or os.path.basename(rel), 'excerpt': excerpt,
        })

    tdir = os.path.join(TEMPLATES_DIR, 'classic_web')
    for f in ('index.html', 'style.css', 'app.js'):
        shutil.copy(os.path.join(tdir, f), os.path.join(ws, f))

    manifest = {
        'title': title or slug,
        'subtitle': f'{len(pages_meta)} archived pages',
        'pages': pages_meta,
    }
    with open(os.path.join(ws, 'data.js'), 'w', encoding='utf-8') as fh:
        fh.write('window.LUNA_MANIFEST=' + json.dumps(manifest, ensure_ascii=False, separators=(',', ':')) + ';\n')

    main_path = 'index.html'
    if start_page_mode == 'homepage':
        su = (start_url or '').split('#')[0]
        cand = url_to_rel.get(su) or url_to_rel.get(su.rstrip('/')) or (html_records[0][1] if html_records else '')
        if cand:
            main_path = cand

    zim_path = os.path.join(OUT_DIR, slug + '.zim')
    log(f'Packaging ZIM -> {slug}.zim (main_path={main_path})…')
    res = package_workspace_to_zim(
        ws, zim_path, title=title or slug, name=slug,
        language=language, description=description or f'Offline web archive: {title} ({len(pages_meta)} pages)',
        main_path=main_path, enable_ftindex=enable_ftindex,
        progress_cb=lambda i, n: progress_cb('zim', round(_pct_base + _pct_span * (0.6 + 0.4 * i / max(1, n)), 1), f'ZIM {i}/{n}') if progress_cb else None,
        stop_event=stop_event,
    )

    freed = 0
    if delete_warc_cache:
        freed += _dir_size(ws)
        shutil.rmtree(ws, ignore_errors=True)
        log(f'🧹 Cleaned extracted workspace cache (freed {freed / 1048576:.2f} MiB)')

    res.update({
        'filename': slug + '.zim',
        'pages': len(pages_meta),
        'resources': total_saved,
        'freed_bytes': freed,
        'method': 'm2_warc',
    })
    return res


def build_from_warc(warc_path, slug, title, language='eng', description='', enable_ftindex=True,
                    delete_warc_cache=True, clean_content=False, use_ai=False, ai_cfg=None,
                    start_page_mode='index', start_url='',
                    log=print, progress_cb=None, stop_event=None,
                    _pct_base=0.0, _pct_span=100.0):
    """Method 2A wrapper: cleans staging workspace on cancel/failure, preserves finished ZIM."""
    ws_slug = slugify(slug or title or os.path.splitext(os.path.basename(warc_path or 'archive'))[0])
    ws = os.path.join(WORKSPACES, ws_slug)
    try:
        return _build_from_warc_impl(
            warc_path, slug, title, language=language, description=description,
            enable_ftindex=enable_ftindex, delete_warc_cache=delete_warc_cache,
            clean_content=clean_content, use_ai=use_ai, ai_cfg=ai_cfg,
            start_page_mode=start_page_mode, start_url=start_url,
            log=log, progress_cb=progress_cb, stop_event=stop_event,
            _pct_base=_pct_base, _pct_span=_pct_span,
        )
    except BaseException:
        shutil.rmtree(ws, ignore_errors=True)
        raise


def _build_nextjs_wiki_from_modules(mods, final_url, slug, title, client,
                                    use_ai=False, ai_cfg=None,
                                    language='eng', description='', enable_ftindex=True,
                                    delete_warc_cache=True, warc_gz_path=None,
                                    log=print, progress_cb=None, stop_event=None):
    """Build all embedded Next.js curriculum chapters & lessons into Wiki Reader ZIM."""
    ws = os.path.join(WORKSPACES, slug)
    if os.path.isdir(ws):
        shutil.rmtree(ws)
    art_dir = os.path.join(ws, 'articles')
    assets_dir = os.path.join(ws, 'assets')
    os.makedirs(art_dir, exist_ok=True)
    os.makedirs(assets_dir, exist_ok=True)

    pages = []
    categories = []
    used_slugs = set()
    img_cache = {}
    total_emb = sum(len(m['lessons']) for m in mods)
    idx = 0

    for mod in mods:
        mod_name = mod['module']
        if mod_name not in categories:
            categories.append(mod_name)
        mod_img_rel = ''
        img_u = mod.get('image') or ''
        if img_u:
            abs_img = urllib.parse.urljoin(final_url, img_u)
            if abs_img not in img_cache:
                try:
                    ir = client.fetch(abs_img, timeout=10, max_bytes=4 * 1024 * 1024,
                                      referer=final_url, asset=True)
                    idata = ir.body
                    iext = os.path.splitext(urllib.parse.urlparse(abs_img).path)[1].lower()
                    if iext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg'):
                        iext = '.png'
                    iname = f'mod_{hashlib.sha1(abs_img.encode()).hexdigest()[:12]}{iext}'
                    with open(os.path.join(assets_dir, iname), 'wb') as ifh:
                        ifh.write(idata)
                    img_cache[abs_img] = '../assets/' + iname
                except Exception:
                    img_cache[abs_img] = ''
            mod_img_rel = img_cache.get(abs_img, '')

        for l_pos, l in enumerate(mod['lessons']):
            if stop_event and stop_event.is_set():
                raise JobCancelled('Cancelled')
            idx += 1
            s0 = slugify(l['slug'], 56)
            pslug = s0
            n = 2
            while pslug in used_slugs:
                pslug = f'{s0}_{n}'
                n += 1
            used_slugs.add(pslug)
            body_html = render_lesson_with_image(l, img_rel=(mod_img_rel if l_pos == 0 else ''))
            pages.append({
                'slug': pslug,
                'source_name': l['title'],
                'title': l['title'],
                'body_html': body_html,
                'headings': [{'id': 'exercise', 'level': 3, 'text': 'Exercise'}] if l.get('exercise_html') else [],
                'excerpt': l.get('excerpt', ''),
                'plain_text': l.get('plain_text', ''),
                'orig_url': final_url,
                'categories': [mod_name],
                'summary': '',
                'related': [],
                'backlinks': [],
            })
            if progress_cb and (idx % 15 == 0 or idx == total_emb):
                progress_cb('parsing', round(55.0 * idx / max(1, total_emb), 1), f'Extracted {idx}/{total_emb} lessons')

    if use_ai and pages:
        if progress_cb:
            progress_cb('ai', 65.0, '✨ AI summarizing & linking Next.js lessons…')
        try:
            ai_res = ai_stitch_and_organize(
                [{'slug': p['slug'], 'title': p['title'], 'excerpt': p['excerpt'], 'headings': []} for p in pages],
                ai_cfg=ai_cfg, mode='wiki', log=log,
            )
            pmap = ai_res.get('pages') or {}
            for p in pages:
                info = pmap.get(p['slug'])
                if not info:
                    continue
                if info.get('summary'):
                    p['summary'] = info['summary']
                if info.get('related'):
                    p['related'] = info['related']
        except Exception as e:
            log(f'[WARN] AI organize skipped: {e}')

    crosslink_pages(pages, auto_link_mentions=True)
    page_map = {p['slug']: p for p in pages}
    for p in pages:
        with open(os.path.join(art_dir, p['slug'] + '.html'), 'w', encoding='utf-8') as fh:
            fh.write(render_wiki_article_html(p, page_map, title or slug))

    tdir = os.path.join(TEMPLATES_DIR, 'wiki_reader')
    for f in ('index.html', 'style.css', 'app.js'):
        shutil.copy(os.path.join(tdir, f), os.path.join(ws, f))

    manifest = {
        'title': title or slug,
        'subtitle': f'{len(pages)} lessons · {len(categories)} chapters',
        'categories': categories,
        'pages': [
            {
                'slug': p['slug'], 'href': f'articles/{p["slug"]}.html',
                'title': p['title'], 'summary': p['summary'], 'excerpt': p['excerpt'],
                'categories': p['categories'],
                'headings': [h['text'] for h in p['headings'][:10]],
                'backlinks_count': len(p['backlinks']),
            }
            for p in pages
        ],
    }
    with open(os.path.join(ws, 'data.js'), 'w', encoding='utf-8') as fh:
        fh.write('window.LUNA_MANIFEST=' + json.dumps(manifest, ensure_ascii=False, separators=(',', ':')) + ';\n')

    zim_path = os.path.join(OUT_DIR, slug + '.zim')
    log(f'Packaging Next.js Wiki ZIM -> {slug}.zim ({len(pages)} articles, {len(categories)} chapters)…')
    res = package_workspace_to_zim(
        ws, zim_path, title=title or slug, name=slug,
        language=language, description=description or f'Offline archive: {title} ({len(pages)} lessons)',
        enable_ftindex=enable_ftindex,
        progress_cb=lambda i, n: progress_cb('zim', round(70.0 + 30.0 * i / max(1, n), 1), f'ZIM {i}/{n}') if progress_cb else None,
        stop_event=stop_event,
    )

    freed = 0
    if delete_warc_cache:
        freed += _dir_size(ws)
        shutil.rmtree(ws, ignore_errors=True)
        if warc_gz_path and os.path.exists(warc_gz_path):
            freed += os.path.getsize(warc_gz_path)
            os.remove(warc_gz_path)
        log(f'🧹 Cleaned WARC & workspace cache (freed {freed / 1048576:.2f} MiB)')
        res['warc_kept'] = False
    elif warc_gz_path and os.path.exists(warc_gz_path):
        keep_dst = os.path.join(OUT_DIR, f'{slug}.warc.gz')
        shutil.move(warc_gz_path, keep_dst)
        res['warc_kept'] = True
        res['warc_path'] = keep_dst

    res.update({
        'filename': slug + '.zim', 'pages': len(pages), 'categories': len(categories),
        'freed_bytes': freed, 'method': 'm2_nextjs_wiki',
    })
    return res


# ---------------- Method 2B: Crawl -> Save .warc.gz -> Convert to ZIM -> Delete WARC Cache ----------------
def build_polite_mirror(start_url, slug, title, max_pages=40, max_depth=2,
                        prefix_filter='', lock_to_start_path=True,
                        clean_content=False, use_ai=False, ai_cfg=None,
                        language='eng', description='', enable_ftindex=True,
                        delete_warc_cache=True, log=print, progress_cb=None, stop_event=None, challenge_handler=None,
                        preview_only=False, page_urls=None):
    """
    Method 2B:
      1. Politely crawl ONLY URLs matching the strict path prefix (e.g. example.com/recipe and /recipe/*),
         plus images/CSS referenced by those pages (stops on CAPTCHA/403/429).
      2. Record all HTML + assets into a standard ISO 28500 `.warc.gz` cache file.
      3. Convert that `.warc.gz` into a Kiwix-ready `.zim` (Mirrored layout OR Clean Content + AI Wiki Reader).
      4. Delete temporary `.warc.gz` & workspace cache when delete_warc_cache=True (default).
    """
    start_url = (start_url or '').strip()
    if not start_url.startswith(('http://', 'https://')):
        raise ValueError('Start URL must begin with http:// or https://')

    parsed_start = urllib.parse.urlparse(start_url)
    host = parsed_start.hostname
    path_prefix = _normalize_prefix_path(start_url, prefix_filter, lock_to_start_path=lock_to_start_path)

    seed_url = canonical_url(start_url)
    max_pages = max(1, min(100 if preview_only else 5000, int(max_pages or 40)))
    max_depth = max(0, min(8, int(2 if max_depth is None else max_depth)))
    seeds = [seed_url]
    if page_urls is not None:
        # A reviewed list replaces the crawl queue, even if it omits the start page.
        seeds = list(dict.fromkeys(canonical_url(url) for url in page_urls))
        if not seeds or len(seeds) > max_pages:
            raise ValueError('Choose between 1 and max-pages pages.')
        origin = urllib.parse.urlsplit(seed_url)[:2]
        for url in seeds:
            if urllib.parse.urlsplit(url)[:2] != origin or not _url_matches_prefix(url, host, path_prefix):
                raise ValueError('Selected pages must share the starting origin and path prefix. Use the final URL after redirects.')
        max_depth = 0

    client = CrawlClient(stop_event=stop_event, log=log, challenge_handler=challenge_handler)
    ccfg = client.cfg
    delay = client.delay
    timeout = client.timeout
    slug = slugify(slug or title or host)
    warc_cache_dir = os.path.join(WORKSPACES, '_warc_cache')
    warc_gz_path = os.path.join(warc_cache_dir, f'{slug}.warc.gz')
    if not preview_only:
        os.makedirs(warc_cache_dir, exist_ok=True)
        if os.path.exists(warc_gz_path):
            os.remove(warc_gz_path)
        _write_warcinfo(warc_gz_path)

    preview = []
    q = deque((url, 0) for url in seeds)
    queued = set(seeds)
    visited = set()
    assets_fetched = set()
    page_count = 0
    asset_count = 0
    skipped_out_of_prefix = 0
    first_page = True

    if preview_only:
        log(f'Checking HTML only (up to {max_pages} pages, depth {max_depth})')
    else:
        log(f'Method 2B (Crawl → WARC → ZIM): {start_url} | strict prefix="{path_prefix}" | max_pages={max_pages}, max_depth={max_depth} | challenge={client.challenge_plugin.name} | proxies={len(client.proxies)}')

    stage = 'crawl'
    try:
        while q and page_count < max_pages:
            if preview_only and len(visited) >= 2 * max_pages:
                break
            if stop_event and stop_event.is_set():
                raise JobCancelled('Cancelled')
            url, depth = q.popleft()
            if url in visited:
                continue
            visited.add(url)

            try:
                fres = client.fetch(url, timeout=timeout, max_bytes=15 * 1024 * 1024)
                final_url = canonical_url(fres.final_url or url)
                ct = fres.content_type or 'text/html'
                body = fres.body
                body_text = fres.text or decode_body(body, ct, fres.headers)
            except ChallengeError as e:
                if page_count == 0:
                    raise RuntimeError(
                        f'Anti-bot wall on {url} ({e.hint}) — Resolve access with the site operator or import an authorized WARC capture.'
                    ) from e
                log(f'[WARN] {e} — stopping crawl; packaging the {page_count} page(s) already in the WARC.')
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 or (e.code == 403 and page_count == 0):
                    if page_count == 0:
                        raise RuntimeError(
                            f'HTTP {e.code} on {url} — the site refused the crawl. Check permissions or try again later.'
                        ) from e
                    log(f'[WARN] HTTP {e.code} on {url} — rate limited; packaging the {page_count} page(s) already in the WARC.')
                    break
                log(f'[WARN] HTTP {e.code}: {url} — skipping this URL')
                continue
            except JobCancelled:
                raise
            except Exception as e:
                log(f'[WARN] Fetch failed {url}: {e}')
                continue

            if page_urls is not None and final_url != url:
                raise ValueError(f'Selected page redirected. Review the page list again: {url}')
            if preview_only and not first_page and not _url_matches_prefix(final_url, host, path_prefix):
                continue
            visited.add(final_url)
            if 'html' not in ct.lower():
                continue
            if is_challenge(200, fres.headers, body_text):
                log(f'[WARN] CAPTCHA/anti-bot detected at {url} — stopping politely and packaging fetched pages.')
                break

            if first_page:
                first_page = False
                if final_url.split('#')[0] != url.split('#')[0] and not (prefix_filter or '').strip():
                    fpu = urllib.parse.urlparse(final_url)
                    host = fpu.hostname
                    path_prefix = _normalize_prefix_path(final_url, prefix_filter, lock_to_start_path=lock_to_start_path)
                    log(f'Redirected -> {final_url} (updated prefix="{path_prefix}")')

                nx = extract_nextjs_info(body_text) if page_urls is None else {}
                if not preview_only and nx.get('course_modules'):
                    mods = nx['course_modules']
                    total_emb = sum(len(m['lessons']) for m in mods)
                    log(f'✨ Detected Next.js SPA with embedded curriculum ({len(mods)} chapters, {total_emb} lessons) — extracting full structured content!')
                    _write_warc_response(warc_gz_path, final_url, 200, ct, body)
                    res = _build_nextjs_wiki_from_modules(
                        mods, final_url, slug, title or host, client,
                        use_ai=use_ai, ai_cfg=ai_cfg,
                        language=language, description=description, enable_ftindex=enable_ftindex,
                        delete_warc_cache=delete_warc_cache, warc_gz_path=warc_gz_path,
                        log=log, progress_cb=progress_cb, stop_event=stop_event,
                    )
                    return res
                if nx.get('hrefs') and depth < max_depth:
                    for hv in nx['hrefs']:
                        nu = canonical_url(urllib.parse.urljoin(final_url, hv))
                        if nu not in visited and nu not in queued and _url_matches_prefix(nu, host, path_prefix):
                            queued.add(nu)
                            q.append((nu, depth + 1))

            if preview_only:
                preview.append((final_url, ''))
            else:
                _write_warc_response(warc_gz_path, final_url, 200, ct, body)
            page_count += 1
            log(f'{"HTML" if preview_only else "✓ WARC"} [{page_count}/{max_pages}] {final_url}')
            if progress_cb:
                progress_cb('warc_crawl', round(55.0 * page_count / max_pages, 1), f'Crawling to WARC ({page_count}/{max_pages})')

            try:
                doc = LH.fromstring(body_text)
                if preview_only:
                    preview[-1] = (final_url, ' '.join(doc.findtext('.//title', '').split())[:240])

                def _fetch_asset(au, max_asset_bytes=8 * 1024 * 1024, follow_css=True, referer=''):
                    nonlocal asset_count
                    if stop_event and stop_event.is_set():
                        raise JobCancelled('Cancelled')
                    au = canonical_url(au)
                    if au in assets_fetched or not au.startswith(('http://', 'https://')):
                        return None, ''
                    assets_fetched.add(au)
                    try:
                        ar = client.fetch(au, timeout=12, max_bytes=max_asset_bytes, referer=referer, asset=True)
                        adata = ar.body
                        act = ar.content_type or 'application/octet-stream'
                        if page_urls is not None and 'html' in act.lower():
                            return None, ''
                        target = canonical_url(ar.final_url or au)
                        _write_warc_response(warc_gz_path, target, 200, act, adata)
                        assets_fetched.add(target)
                        asset_count += 1
                        if follow_css and ('css' in act.lower() or target.lower().endswith('.css')):
                            for m in _CSS_URL_RE.finditer(decode_body(adata, 'text/css')):
                                cu = m.group(2).strip()
                                if cu and not cu.startswith(('data:', '#')):
                                    _fetch_asset(urllib.parse.urljoin(target, cu), max_asset_bytes=4 * 1024 * 1024,
                                                 follow_css=False, referer=target)
                        return adata, act
                    except JobCancelled:
                        raise
                    except Exception:
                        return None, ''

                for asset_el in ([] if preview_only else doc.xpath('//link[(@rel="stylesheet" or contains(@rel,"icon")) and @href] | //img[@src or @data-src] | //source[@src or @srcset] | //script[@src]')):
                    attr = 'href' if asset_el.tag == 'link' else ('data-src' if (asset_el.get('data-src') and not asset_el.get('src')) else 'src')
                    av = (asset_el.get(attr) or '').strip()
                    if not av or av.startswith(('data:', '#')):
                        continue
                    _fetch_asset(urllib.parse.urljoin(final_url, av), referer=final_url)
                    ss = (asset_el.get('srcset') or '').strip()
                    if ss:
                        for item in ss.split(','):
                            bits = item.strip().split()
                            if bits and not bits[0].startswith(('data:', '#')):
                                _fetch_asset(urllib.parse.urljoin(final_url, bits[0]), referer=final_url)

                if depth < max_depth:
                    for a in doc.xpath('//a[@href]'):
                        hv = (a.get('href') or '').strip()
                        if not hv or hv.startswith(('#', 'mailto:', 'javascript:')):
                            continue
                        nu = canonical_url(urllib.parse.urljoin(final_url, hv))
                        pu = urllib.parse.urlparse(nu)
                        if nu in visited or nu in queued:
                            continue
                        if not _url_matches_prefix(nu, host, path_prefix):
                            skipped_out_of_prefix += 1
                            continue
                        if not re.search(r'\.(pdf|zip|mp4|mp3|jpg|jpeg|png|gif|webp|exe|dmg)$', pu.path, re.I):
                            queued.add(nu)
                            q.append((nu, depth + 1))
            except JobCancelled:
                raise
            except Exception:
                pass

            if delay > 0 and q and page_count < max_pages:
                client.sleep(delay)

        if page_urls is not None and page_count != len(seeds):
            raise RuntimeError('Some selected pages are unavailable. Check the page list and try again.')
        if preview_only:
            if not preview:
                raise RuntimeError('No HTML pages found. Check the starting URL and site access.')
            return preview
        if page_count == 0:
            raise RuntimeError('No pages could be crawled into WARC from this URL.')

        warc_size = os.path.getsize(warc_gz_path)
        log(f'WARC recorded: {slug}.warc.gz ({warc_size / 1048576:.2f} MiB · {page_count} pages + {asset_count} assets · skipped {skipped_out_of_prefix} outside prefix)')

        # Stage 2: Convert recorded .warc.gz -> .zim
        stage = 'packaging'
        res = build_from_warc(
            warc_gz_path, slug=slug, title=title or host,
            language=language, description=description, enable_ftindex=enable_ftindex,
            delete_warc_cache=delete_warc_cache,
            clean_content=clean_content, use_ai=use_ai, ai_cfg=ai_cfg,
            log=log, progress_cb=progress_cb, stop_event=stop_event,
            _pct_base=55.0, _pct_span=45.0,
        )

        # Stage 3: Delete WARC cache (or move to out/ if user opted to keep it)
        if delete_warc_cache:
            if os.path.exists(warc_gz_path):
                os.remove(warc_gz_path)
                res['freed_bytes'] = res.get('freed_bytes', 0) + warc_size
                log(f'🧹 Deleted WARC cache {slug}.warc.gz (freed {warc_size / 1048576:.2f} MiB)')
            res['warc_kept'] = False
        else:
            keep_dst = os.path.join(OUT_DIR, f'{slug}.warc.gz')
            shutil.move(warc_gz_path, keep_dst)
            log(f'Kept WARC archive -> {keep_dst}')
            res['warc_kept'] = True
            res['warc_path'] = keep_dst

        res['method'] = 'm2_crawl_warc_zim'
        return res
    except BaseException:
        if preview_only:
            raise
        # Half-written WARC during the crawl = useless. But once the crawl is
        # finished, keep the WARC so a cancel during packaging loses nothing.
        if os.path.exists(warc_gz_path):
            if stage == 'packaging':
                try:
                    kept = os.path.join(OUT_DIR, f'{slug}.warc.gz')
                    shutil.move(warc_gz_path, kept)
                    log(f'💾 Kept completed WARC -> {kept} (re-convert later with Method 2A)')
                except OSError:
                    pass
            else:
                try:
                    os.remove(warc_gz_path)
                except OSError:
                    pass
        shutil.rmtree(os.path.join(WORKSPACES, slug), ignore_errors=True)
        raise


# ---------------- Method 2C: Full Website Mirror (Entire Site -> WARC -> ZIM) ----------------
DEFAULT_EXCLUDES = (
    '/login', '/signin', '/sign-in', '/signup', '/sign-up', '/register', '/logout',
    '/cart', '/checkout', '/wp-admin', '/wp-login', '/cgi-bin', '/account', '/my-account',
    '/search?', '/feed/', '/xmlrpc.php',
)
_TRACKING_PARAMS = {
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content', 'utm_id',
    'fbclid', 'gclid', 'yclid', 'mc_cid', 'mc_eid', '_ga', '_gl', 'share', 'replytocom',
}


def _strip_tracking_query(url):
    """Canonicalize URL by removing fragments and common analytics/tracking query parameters."""
    u = urllib.parse.urlparse((url or '').split('#', 1)[0])
    if not u.query:
        return urllib.parse.urlunparse((u.scheme, u.netloc, u.path or '/', u.params, '', ''))
    pairs = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    clean_pairs = [(k, v) for k, v in pairs if k.lower() not in _TRACKING_PARAMS and not k.lower().startswith('utm_')]
    new_q = urllib.parse.urlencode(clean_pairs)
    return urllib.parse.urlunparse((u.scheme, u.netloc, u.path or '/', u.params, new_q, ''))


def _base_domain(host):
    h = (host or '').strip().lower()
    return h[4:] if h.startswith('www.') else h


def _host_in_scope(candidate_host, root_host, include_subdomains=False):
    ch = (candidate_host or '').strip().lower()
    rh = (root_host or '').strip().lower()
    if not ch or not rh:
        return False
    if ch == rh:
        return True
    cb, rb = _base_domain(ch), _base_domain(rh)
    if cb == rb:
        return True
    if include_subdomains and ch.endswith('.' + rb):
        return True
    return False


def _parse_exclude_patterns(raw_excludes):
    if isinstance(raw_excludes, (list, tuple)):
        items = [str(x).strip().lower() for x in raw_excludes if str(x).strip()]
    else:
        raw = str(raw_excludes or '').replace(',', '\n')
        items = [ln.strip().lower() for ln in raw.splitlines() if ln.strip()]
    return items


def _is_excluded_url(url, exclude_patterns):
    if not exclude_patterns:
        return False
    u = urllib.parse.urlparse(url)
    target = ((u.path or '/') + ('?' + u.query if u.query else '')).lower()
    full_low = url.lower()
    for pat in exclude_patterns:
        if pat in target or pat in full_low:
            return True
    return False


def _discover_sitemap_urls(client, start_url, root_host, include_subdomains, exclude_patterns,
                           robots_sitemaps=None, max_urls=2000, timeout=12, log=print, stop_event=None):
    """Auto-discover page URLs from robots.txt Sitemap directives and /sitemap.xml (+ 1-level sitemapindex)."""
    pu = urllib.parse.urlparse(start_url)
    seeds = list(robots_sitemaps or [])
    default_sm = f'{pu.scheme}://{pu.netloc}/sitemap.xml'
    if default_sm not in seeds:
        seeds.append(default_sm)

    urls = []
    seen_u = set()
    visited_sm = set()
    sm_queue = deque(seeds[:15])
    fetched_sm = 0

    while sm_queue and fetched_sm < 25 and len(urls) < max_urls:
        if stop_event and stop_event.is_set():
            raise JobCancelled('Cancelled')
        sm_url = sm_queue.popleft()
        if sm_url in visited_sm:
            continue
        visited_sm.add(sm_url)
        fetched_sm += 1
        try:
            r = client.fetch(sm_url, timeout=timeout, max_bytes=10 * 1024 * 1024)
            raw = r.body
        except JobCancelled:
            raise
        except Exception:
            continue
        if sm_url.lower().endswith('.gz') or raw[:2] == b'\x1f\x8b':
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        try:
            root = ET.fromstring(raw)
        except Exception:
            continue

        root_tag = root.tag.split('}')[-1].lower()
        if root_tag == 'sitemapindex':
            for el in root.iter():
                if el.tag.split('}')[-1].lower() == 'loc' and el.text:
                    sub_u = el.text.strip()
                    if sub_u.startswith(('http://', 'https://')) and sub_u not in visited_sm:
                        sm_queue.append(sub_u)
        elif root_tag == 'urlset':
            for el in root.iter():
                if el.tag.split('}')[-1].lower() == 'loc' and el.text:
                    nu = _strip_tracking_query(el.text.strip())
                    if not nu.startswith(('http://', 'https://')) or nu in seen_u:
                        continue
                    if not _host_in_scope(urllib.parse.urlparse(nu).hostname, root_host, include_subdomains):
                        continue
                    if _is_excluded_url(nu, exclude_patterns):
                        continue
                    seen_u.add(nu)
                    urls.append(nu)
                    if len(urls) >= max_urls:
                        break
    if urls:
        log(f'🗺 Sitemap discovered {len(urls)} in-scope page URL(s)')
    return urls


def build_full_site_mirror(start_url, slug, title,
                           max_pages=500, max_depth=6, max_size_mb=500,
                           include_subdomains=False, use_sitemap=True,
                           include_pdfs=True, exclude_patterns='',
                           start_page_mode='homepage',
                           clean_content=False, use_ai=False, ai_cfg=None,
                           language='eng', description='', enable_ftindex=True,
                           delete_warc_cache=True, log=print, progress_cb=None, stop_event=None, challenge_handler=None):
    """
    Method 2C — Full Website Mirror (Entire Site -> ISO WARC -> Offline ZIM):
      - Crawls the entire domain (optionally including subdomains), NOT restricted to a subpath prefix.
      - Auto-discovers URLs from robots.txt Sitemap directives & /sitemap.xml (+ sitemapindex).
      - Applies anti-trap exclusions (/login, /cart, /wp-admin, tracking query params) & custom excludes.
      - Enforces Max Size (MB) safety cap so local disks / VPS SSDs never overflow.
      - Captures HTML, CSS (+ CSS url() fonts/images), images, icons, scripts, and optionally linked PDFs.
      - Opens directly to the mirrored Original Homepage (with a floating Archive Index pill) or Archive Index.
    """
    start_url = (start_url or '').strip()
    if not start_url.startswith(('http://', 'https://')):
        raise ValueError('Start Website URL must begin with http:// or https://')

    norm_start = _strip_tracking_query(start_url)
    parsed_start = urllib.parse.urlparse(norm_start)
    host = (parsed_start.hostname or '').lower()

    client = CrawlClient(stop_event=stop_event, log=log, challenge_handler=challenge_handler)
    ccfg = client.cfg
    delay = client.delay
    timeout = client.timeout
    robots_sitemaps = client.discover_robots_sitemaps(parsed_start.scheme,parsed_start.netloc) if use_sitemap else []
    if robots_sitemaps:
        log(f'Discovered {len(robots_sitemaps)} sitemap hint(s) from robots.txt')

    excl = _parse_exclude_patterns(exclude_patterns) if str(exclude_patterns or '').strip() else list(DEFAULT_EXCLUDES)
    max_pages = max(1, min(10000, int(max_pages or 500)))
    max_depth = max(0, min(15, int(6 if max_depth is None else max_depth)))
    max_bytes = max(0, int(max_size_mb or 0)) * 1024 * 1024

    slug = slugify(slug or title or _base_domain(host))
    warc_cache_dir = os.path.join(WORKSPACES, '_warc_cache')
    os.makedirs(warc_cache_dir, exist_ok=True)
    warc_gz_path = os.path.join(warc_cache_dir, f'{slug}.warc.gz')
    if os.path.exists(warc_gz_path):
        os.remove(warc_gz_path)
    _write_warcinfo(warc_gz_path, software='Luna Web Archive Studio 2.0 (Full-Site Mirror 2C)')

    q = deque([(canonical_url(norm_start), 0)])
    queued = {canonical_url(norm_start)}
    visited = set()
    assets_fetched = set()

    if use_sitemap and max_depth > 0:
        sm_urls = _discover_sitemap_urls(
            client, norm_start, host, include_subdomains, excl,
            robots_sitemaps=robots_sitemaps, max_urls=min(max_pages * 2, 5000),
            timeout=min(timeout, 12), log=log, stop_event=stop_event,
        )
        for su in sm_urls:
            su = canonical_url(su)
            if su not in queued:
                queued.add(su)
                q.append((su, 1))

    page_count = 0
    asset_count = 0
    pdf_count = 0
    skipped_excl = 0
    bytes_fetched = 0
    first_page = True
    root_final_url = norm_start

    scope_lbl = f'*.{_base_domain(host)}' if include_subdomains else host
    cap_lbl = f'{max_size_mb} MB' if max_bytes > 0 else 'unlimited'
    log(f'Method 2C (Full Website Mirror): {norm_start} | scope={scope_lbl} | max_pages={max_pages}, max_depth={max_depth}, max_size={cap_lbl}')

    stage = 'crawl'

    def _fetch_asset(au, max_asset_bytes=12 * 1024 * 1024, referer=''):
        nonlocal asset_count, bytes_fetched
        if stop_event and stop_event.is_set():
            raise JobCancelled('Cancelled')
        au = canonical_url(au)
        if au in assets_fetched or not au.startswith(('http://', 'https://')):
            return None, ''
        if max_bytes > 0 and bytes_fetched >= max_bytes:
            return None, ''
        assets_fetched.add(au)
        try:
            ar = client.fetch(au, timeout=12, max_bytes=max_asset_bytes, referer=referer, asset=True)
            adata = ar.body
            act = ar.content_type or 'application/octet-stream'
            target = canonical_url(ar.final_url or au)
            _write_warc_response(warc_gz_path, target, 200, act, adata)
            assets_fetched.add(target)
            asset_count += 1
            bytes_fetched += len(adata)
            return adata, act
        except JobCancelled:
            raise
        except Exception:
            return None, ''

    try:
        while q and page_count < max_pages:
            if stop_event and stop_event.is_set():
                raise JobCancelled('Cancelled')
            if max_bytes > 0 and bytes_fetched >= max_bytes:
                log(f'⏹ Reached Max Size limit ({max_size_mb} MB) — packaging {page_count} archived pages into ZIM.')
                break

            url, depth = q.popleft()
            if url in visited:
                continue
            if _is_excluded_url(url, excl):
                skipped_excl += 1
                continue
            visited.add(url)

            try:
                fres = client.fetch(url, timeout=timeout, max_bytes=15 * 1024 * 1024)
                final_url = canonical_url(_strip_tracking_query(fres.final_url or url))
                ct = fres.content_type or 'text/html'
                body = fres.body
                body_text = fres.text or decode_body(body, ct, fres.headers)
            except ChallengeError as e:
                if page_count == 0:
                    raise RuntimeError(
                        f'Anti-bot wall on {url} ({e.hint}) — Resolve access with the site operator or import an authorized WARC capture.'
                    ) from e
                log(f'[WARN] {e} — stopping crawl; packaging the {page_count} page(s) already archived.')
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 or (e.code == 403 and page_count == 0):
                    if page_count == 0:
                        raise RuntimeError(
                            f'HTTP {e.code} on {url} — the site refused the crawl. Check permissions or try again later.'
                        ) from e
                    log(f'[WARN] HTTP {e.code} on {url} — rate limited; packaging the {page_count} page(s) already archived.')
                    break
                log(f'[WARN] HTTP {e.code}: {url} — skipping this URL')
                continue
            except JobCancelled:
                raise
            except Exception as e:
                log(f'[WARN] Fetch failed {url}: {e}')
                continue

            visited.add(final_url)
            queued.add(final_url)
            if 'html' not in ct.lower():
                continue
            if is_challenge(200, fres.headers, body_text):
                log(f'[WARN] CAPTCHA/anti-bot detected at {url} — stopping politely and packaging fetched pages.')
                break

            if first_page:
                first_page = False
                root_final_url = final_url
                fhost = (urllib.parse.urlparse(final_url).hostname or '').lower()
                if fhost and fhost != host:
                    host = fhost
                    log(f'Redirected root -> {final_url} (scope host={host})')

            _write_warc_response(warc_gz_path, final_url, 200, ct, body)
            page_count += 1
            bytes_fetched += len(body)
            log(f'✓ [{page_count}/{max_pages} · {bytes_fetched / 1048576:.1f} MB] {final_url}')
            if progress_cb:
                progress_cb('warc_crawl', round(55.0 * page_count / max_pages, 1),
                            f'Full-Site Mirror ({page_count}/{max_pages} pages · {bytes_fetched / 1048576:.1f} MB)')

            try:
                doc = LH.fromstring(body_text)
                # 1. Fetch stylesheets (+ CSS url() fonts/backgrounds), icons, images, scripts
                for asset_el in doc.xpath('//link[(@rel="stylesheet" or contains(@rel,"icon")) and @href] | //img[@src or @data-src] | //source[@src or @srcset] | //script[@src]'):
                    attr = 'href' if asset_el.tag == 'link' else ('data-src' if (asset_el.get('data-src') and not asset_el.get('src')) else 'src')
                    av = (asset_el.get(attr) or '').strip()
                    if av and not av.startswith(('data:', '#')):
                        au = urllib.parse.urljoin(final_url, av).split('#')[0]
                        adata, act = _fetch_asset(au, referer=final_url)
                        # Follow 1-level CSS url(...) references for offline fonts & background images!
                        if adata and ('css' in act.lower() or au.lower().endswith('.css')):
                            for m in _CSS_URL_RE.finditer(adata.decode('utf-8', errors='replace')):
                                cu = m.group(2).strip()
                                if cu and not cu.startswith(('data:', '#')):
                                    _fetch_asset(urllib.parse.urljoin(au, cu).split('#')[0],
                                                 max_asset_bytes=4 * 1024 * 1024, referer=au)
                    # Also grab first srcset image if present
                    ss = (asset_el.get('srcset') or '').strip()
                    if ss:
                        first_ss = ss.split(',', 1)[0].strip().split()[0]
                        if first_ss and not first_ss.startswith(('data:', '#')):
                            _fetch_asset(urllib.parse.urljoin(final_url, first_ss).split('#')[0], referer=final_url)

                # 2. Discover internal site links + optionally download linked PDFs!
                for a in doc.xpath('//a[@href]'):
                    hv = (a.get('href') or '').strip()
                    if not hv or hv.startswith(('#', 'mailto:', 'javascript:', 'tel:')):
                        continue
                    nu = _strip_tracking_query(urllib.parse.urljoin(final_url, hv))
                    nu = canonical_url(nu)
                    if not nu.startswith(('http://', 'https://')):
                        continue
                    pu = urllib.parse.urlparse(nu)
                    if not _host_in_scope(pu.hostname, host, include_subdomains):
                        continue
                    if include_pdfs and depth < max_depth and pu.path.lower().endswith('.pdf'):
                        pdata, _ = _fetch_asset(nu, max_asset_bytes=25 * 1024 * 1024, referer=final_url)
                        if pdata:
                            pdf_count += 1
                        continue
                    if depth < max_depth and nu not in visited and nu not in queued:
                        if _is_excluded_url(nu, excl):
                            skipped_excl += 1
                            continue
                        if not re.search(r'\.(pdf|zip|tar|gz|mp4|webm|mp3|jpg|jpeg|png|gif|webp|svg|exe|dmg|iso)$', pu.path, re.I):
                            queued.add(nu)
                            q.append((nu, depth + 1))
            except Exception:
                pass

            if delay > 0 and q and page_count < max_pages:
                client.sleep(delay)

        if page_count == 0:
            raise RuntimeError('No pages could be archived from this website.')

        warc_size = os.path.getsize(warc_gz_path)
        log(f'Full-Site WARC ready: {slug}.warc.gz ({warc_size / 1048576:.2f} MiB · {page_count} pages + {asset_count} assets + {pdf_count} PDFs · skipped {skipped_excl} excluded)')

        # Stage 2: Convert WARC -> ZIM (with Original Homepage or Archive Index start page!)
        stage = 'packaging'
        res = build_from_warc(
            warc_gz_path, slug=slug, title=title or host,
            language=language, description=description or f'Full website archive of {host} ({page_count} pages)',
            enable_ftindex=enable_ftindex,
            delete_warc_cache=delete_warc_cache,
            clean_content=clean_content, use_ai=use_ai, ai_cfg=ai_cfg,
            start_page_mode=start_page_mode, start_url=root_final_url,
            log=log, progress_cb=progress_cb, stop_event=stop_event,
            _pct_base=55.0, _pct_span=45.0,
        )

        if delete_warc_cache:
            if os.path.exists(warc_gz_path):
                os.remove(warc_gz_path)
                res['freed_bytes'] = res.get('freed_bytes', 0) + warc_size
            res['warc_kept'] = False
        else:
            keep_dst = os.path.join(OUT_DIR, f'{slug}.warc.gz')
            shutil.move(warc_gz_path, keep_dst)
            res['warc_kept'] = True
            res['warc_path'] = keep_dst

        res.update({'method': 'm2c_full_site_mirror', 'pdfs': pdf_count, 'start_page_mode': start_page_mode})
        return res
    except BaseException:
        # Half-written WARC mid-crawl = useless; a complete WARC is kept so a
        # cancel during packaging never destroys archived work.
        if os.path.exists(warc_gz_path):
            if stage == 'packaging':
                try:
                    kept = os.path.join(OUT_DIR, f'{slug}.warc.gz')
                    shutil.move(warc_gz_path, kept)
                    log(f'💾 Kept completed WARC -> {kept} (re-convert later with Method 2A)')
                except OSError:
                    pass
            else:
                try:
                    os.remove(warc_gz_path)
                except OSError:
                    pass
        shutil.rmtree(os.path.join(WORKSPACES, slug), ignore_errors=True)
        raise

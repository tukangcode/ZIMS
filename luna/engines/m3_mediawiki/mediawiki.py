"""
engines/m3_mediawiki/mediawiki.py — Method 3: MediaWiki Archiver.
  3A) Official MediaWiki XML Dump Importer (.xml / .xml.bz2 / .xml.gz from Special:Export or dumps)
  3B) Official MediaWiki Action API (api.php) with category filter, polite throttling & maxlag.
      Never bypasses CAPTCHAs — pauses gracefully if a wiki returns HTTP 403/429/CAPTCHA.
"""
import bz2
import gzip
import hashlib
import html as html_mod
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET

from lxml import etree, html as LH

from core.config import OUT_DIR, TEMPLATES_DIR, WORKSPACES, build_opener, clamp_float, slugify
from core.html_cleaner import crosslink_pages
from core.zim_builder import JobCancelled, ensure_inputs_outside_workspace, package_workspace_to_zim
from engines.m1_html_stitcher.stitcher import render_wiki_article_html

CAPTCHA_MARKERS = ('cf-turnstile', 'g-recaptcha', 'h-captcha', 'verify you are human', 'just a moment')


# ---------------- 3A: Wikitext -> Clean HTML + XML Dump Importer ----------------
def wikitext_to_html(wikitext, title_to_slug):
    """Lightweight MediaWiki wikitext -> HTML converter + [[Category:...]] & heading extractor."""
    text = (wikitext or '').replace('\r\n', '\n')
    cats = []

    def _cap_cat(m):
        c = m.group(1).split('|', 1)[0].strip()
        if c and c not in cats:
            cats.append(c)
        return ''

    text = re.sub(r'\[\[\s*Category\s*:\s*([^\]]+)\]\]', _cap_cat, text, flags=re.I)
    # Remove simple templates {{...}} & HTML comments
    text = re.sub(r'<!--[\s\S]*?-->', '', text)
    for _ in range(3):
        text = re.sub(r'\{\{[^{}]*\}\}', '', text)
    # Strip [[File:...]] / [[Image:...]] tags cleanly
    text = re.sub(r'\[\[\s*(?:File|Image)\s*:[^\]]+\]\]', '', text, flags=re.I)

    # Clean <ref>...</ref> inline citations neatly
    text = re.sub(r'<ref[^>]*>[\s\S]*?</ref>', '', text, flags=re.I)
    text = re.sub(r'<ref[^>]*/\s*>', '', text, flags=re.I)

    def _wikilink(m):
        inner = m.group(1)
        if '|' in inner:
            target, label = inner.split('|', 1)
        else:
            target, label = inner, inner
        target_clean = target.split('#', 1)[0].strip()
        slug = title_to_slug.get(target_clean.lower())
        if slug:
            return f'<a class="luna-xref" href="{html_mod.escape(slug)}.html">{html_mod.escape(label.strip())}</a>'
        return html_mod.escape(label.strip())

    def _extlink(m):
        href = m.group(1)
        lbl = (m.group(2) or href).strip()
        return f'<a href="{html_mod.escape(href)}" rel="noopener">{html_mod.escape(lbl)}</a>'

    out, headings = [], []
    in_ul, in_ol, in_table, in_tr = False, False, False, False

    def _close_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            out.append('</ul>')
            in_ul = False
        if in_ol:
            out.append('</ol>')
            in_ol = False

    for raw_ln in text.split('\n'):
        ln = raw_ln.strip()
        if not ln:
            _close_lists()
            continue
        # Basic MediaWiki tables {| ... |}
        if ln.startswith('{|'):
            _close_lists()
            out.append('<table class="wikitable">')
            in_table, in_tr = True, False
            continue
        if in_table:
            if ln.startswith('|}'):
                if in_tr:
                    out.append('</tr>')
                out.append('</table>')
                in_table, in_tr = False, False
                continue
            if ln.startswith('|-'):
                if in_tr:
                    out.append('</tr>')
                out.append('<tr>')
                in_tr = True
                continue
            if ln.startswith('!'):
                if not in_tr:
                    out.append('<tr>')
                    in_tr = True
                cells = re.split(r'\s*!!\s*', ln[1:])
                for cell in cells:
                    c_txt = cell.split('|', 1)[-1].strip() if '|' in cell else cell.strip()
                    out.append(f'<th>{html_mod.escape(c_txt)}</th>')
                continue
            if ln.startswith('|') and not ln.startswith('|+'):
                if not in_tr:
                    out.append('<tr>')
                    in_tr = True
                cells = re.split(r'\s*\|\|\s*', ln[1:])
                for cell in cells:
                    c_txt = cell.split('|', 1)[-1].strip() if '|' in cell else cell.strip()
                    ec = re.sub(r'\[\[([^\]]+)\]\]', _wikilink, html_mod.escape(c_txt))
                    out.append(f'<td>{ec}</td>')
                continue
            continue

        hm = re.match(r'^(={2,5})\s*(.+?)\s*\1$', ln)
        if hm:
            _close_lists()
            lvl = min(4, len(hm.group(1)))
            htxt = re.sub(r"'{2,5}", '', hm.group(2)).strip()
            hid = slugify(htxt, 40)
            headings.append({'id': hid, 'level': lvl, 'text': htxt[:100]})
            out.append(f'<h{lvl} id="{html_mod.escape(hid)}">{html_mod.escape(htxt)}</h{lvl}>')
            continue

        esc_ln = html_mod.escape(ln)
        esc_ln = re.sub(r'\[\[([^\]]+)\]\]', _wikilink, esc_ln)
        esc_ln = re.sub(r'\[(https?://[^\s\]]+)(?:\s+([^\]]+))?\]', _extlink, esc_ln)
        esc_ln = re.sub(r"'''([^']+)'''", r'<strong>\1</strong>', esc_ln)
        esc_ln = re.sub(r"''([^']+)''", r'<em>\1</em>', esc_ln)

        if ln.startswith('*'):
            if in_ol:
                out.append('</ol>')
                in_ol = False
            if not in_ul:
                out.append('<ul>')
                in_ul = True
            out.append('<li>' + esc_ln.lstrip('* ') + '</li>')
        elif ln.startswith('#'):
            if in_ul:
                out.append('</ul>')
                in_ul = False
            if not in_ol:
                out.append('<ol>')
                in_ol = True
            out.append('<li>' + esc_ln.lstrip('# ') + '</li>')
        else:
            _close_lists()
            out.append(f'<p>{esc_ln}</p>')

    _close_lists()
    if in_table:
        if in_tr:
            out.append('</tr>')
        out.append('</table>')
    html_out = '\n'.join(out)
    plain = re.sub(r'<[^>]+>', ' ', html_out)
    plain = re.sub(r'\s+', ' ', plain).strip()
    return html_out, cats, headings, plain


def _open_xml_stream(path):
    low = path.lower()
    if low.endswith('.bz2'):
        return bz2.open(path, 'rb')
    if low.endswith('.gz'):
        return gzip.open(path, 'rb')
    return open(path, 'rb')


def build_from_xml_dump(xml_path, slug, title, max_pages=500, language='eng', description='',
                        enable_ftindex=True, log=print, progress_cb=None, stop_event=None,
                        cleanup_workspace=False):
    """Method 3A: Import official MediaWiki XML dump (.xml/.xml.bz2/.xml.gz) -> ZIM (zero network)."""
    if not xml_path or not os.path.exists(xml_path):
        raise RuntimeError(f'XML dump not found: {xml_path}')

    max_pages = max(1, min(10000, int(max_pages or 500)))
    log(f'Method 3A (MediaWiki XML Dump): scanning {os.path.basename(xml_path)} (limit {max_pages})…')
    if progress_cb:
        progress_cb('parsing', 10.0, 'Streaming MediaWiki XML dump…')

    raw_pages = []
    with _open_xml_stream(xml_path) as fh:
        for _, elem in ET.iterparse(fh, events=('end',)):
            if stop_event and stop_event.is_set():
                raise JobCancelled('Cancelled')
            tag = elem.tag.split('}')[-1]
            if tag == 'page':
                ns = ''
                ptitle = ''
                wtext = ''
                is_redirect = False
                for child in elem:
                    ctag = child.tag.split('}')[-1]
                    if ctag == 'title':
                        ptitle = (child.text or '').strip()
                    elif ctag == 'ns':
                        ns = (child.text or '').strip()
                    elif ctag == 'redirect':
                        is_redirect = True
                    elif ctag == 'revision':
                        for rc in child:
                            if rc.tag.split('}')[-1] == 'text':
                                wtext = rc.text or ''
                elem.clear()
                if ns in ('', '0') and ptitle and wtext and not is_redirect:
                    raw_pages.append((ptitle, wtext))
                    if len(raw_pages) >= max_pages:
                        break

    if not raw_pages:
        raise RuntimeError('No MediaWiki articles (namespace 0) found in XML dump.')

    slug = slugify(slug or title or 'mediawiki_archive')
    ws = os.path.join(WORKSPACES, slug)
    ensure_inputs_outside_workspace(ws, [xml_path])
    if os.path.isdir(ws):
        shutil.rmtree(ws)
    os.makedirs(os.path.join(ws, 'articles'), exist_ok=True)
    os.makedirs(os.path.join(ws, 'assets'), exist_ok=True)

    title_to_slug = {}
    used = set()
    for ptitle, _ in raw_pages:
        s0 = slugify(ptitle, 60)
        s = s0
        n = 2
        while s in used:
            s = f'{s0}_{n}'
            n += 1
        used.add(s)
        title_to_slug[ptitle.lower()] = s

    pages, all_cats = [], []
    for idx, (ptitle, wtext) in enumerate(raw_pages, 1):
        if stop_event and stop_event.is_set():
            raise JobCancelled('Cancelled')
        body_html, cats, headings, plain = wikitext_to_html(wtext, title_to_slug)
        for c in cats:
            if c not in all_cats:
                all_cats.append(c)
        pages.append({
            'slug': title_to_slug[ptitle.lower()],
            'source_name': ptitle,
            'title': ptitle,
            'body_html': body_html,
            'headings': headings,
            'excerpt': plain[:300],
            'plain_text': plain[:8000],
            'categories': cats[:4],
            'summary': '',
            'related': [],
            'backlinks': [],
        })
        if progress_cb and (idx % 20 == 0 or idx == len(raw_pages)):
            progress_cb('parsing', round(10.0 + 55.0 * idx / len(raw_pages), 1), f'Converted {idx}/{len(raw_pages)} wiki pages')

    log(f'Converted {len(pages)} MediaWiki articles ({len(all_cats)} categories)')
    return _package_wiki_pages(ws, slug, title or slug, pages, all_cats[:40], language, description,
                               enable_ftindex, 'm3_mediawiki_xml', log, progress_cb, stop_event,
                               cleanup_workspace=cleanup_workspace)


# ---------------- 3B: Official MediaWiki Action API (api.php) ----------------
def probe_wiki(site_url):
    """Auto-detect official MediaWiki api.php endpoint & fetch site info + top categories."""
    base = (site_url or '').strip().rstrip('/')
    if not base.startswith(('http://', 'https://')):
        raise ValueError('Wiki URL must start with http:// or https://')
    opener, ccfg = build_opener()
    timeout = int(ccfg.get('timeout_sec', 20))

    candidates = [base] if base.endswith('api.php') else [base + '/w/api.php', base + '/api.php']
    last_err = ''
    for api_url in candidates:
        q = api_url + '?action=query&meta=siteinfo&list=allcategories&aclimit=40&format=json'
        try:
            with opener.open(q, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
                if any(m in raw[:4000].lower() for m in CAPTCHA_MARKERS):
                    raise RuntimeError('Site presented a CAPTCHA/anti-bot page. Use Special:Export XML dump (Method 3A) or saved HTMLs (Method 1) instead.')
                d = json.loads(raw)
                gen = (d.get('query') or {}).get('general') or {}
                cats = [c.get('*') or c.get('category') for c in ((d.get('query') or {}).get('allcategories') or [])]
                return {
                    'api_url': api_url,
                    'sitename': gen.get('sitename') or base,
                    'mainpage': gen.get('mainpage') or 'Main Page',
                    'lang': gen.get('lang') or 'en',
                    'categories': [c for c in cats if c],
                }
        except Exception as e:
            last_err = str(e)
    raise RuntimeError(f'Could not connect to MediaWiki api.php: {last_err}')


def list_wiki_pages(api_url, category='', limit=100):
    """List article titles via official MediaWiki Action API with continuation pagination (up to 2000)."""
    opener, ccfg = build_opener()
    limit = max(1, min(2000, int(limit or 100)))
    timeout = int(ccfg.get('timeout_sec', 20))
    collected = []
    cont_params = {}

    while len(collected) < limit:
        batch = min(500, limit - len(collected))
        if category:
            cat_param = category if category.lower().startswith('category:') else ('Category:' + category)
            q = {
                'action': 'query', 'list': 'categorymembers',
                'cmtitle': cat_param, 'cmnamespace': '0', 'cmlimit': str(batch), 'format': 'json',
            }
            key = 'categorymembers'
        else:
            q = {
                'action': 'query', 'list': 'allpages',
                'apnamespace': '0', 'apfilterredir': 'nonredirects', 'aplimit': str(batch), 'format': 'json',
            }
            key = 'allpages'
        q.update(cont_params)
        params = urllib.parse.urlencode(q)
        with opener.open(f'{api_url}?{params}', timeout=timeout) as resp:
            d = json.loads(resp.read().decode('utf-8', errors='replace'))
        items = (d.get('query') or {}).get(key) or []
        for it in items:
            if it.get('title'):
                collected.append({'title': it['title'], 'pageid': it.get('pageid')})
        nxt = d.get('continue')
        if not nxt or not items:
            break
        cont_params = {k: str(v) for k, v in nxt.items()}
    return collected[:limit]


def build_from_wiki_api(api_url, titles, slug, title, include_images=True,
                        language='eng', description='', enable_ftindex=True,
                        log=print, progress_cb=None, stop_event=None,
                        cleanup_workspace=False):
    """Method 3B: Fetch selected MediaWiki pages politely via official api.php action=parse."""
    if not titles:
        raise RuntimeError('No wiki page titles selected.')

    opener, ccfg = build_opener()
    delay = clamp_float(ccfg.get('delay_sec'), 0.8, 0.0, 30.0)
    timeout = int(ccfg.get('timeout_sec', 20))
    slug = slugify(slug or title or 'wiki_archive')
    ws = os.path.join(WORKSPACES, slug)
    if os.path.isdir(ws):
        shutil.rmtree(ws)
    os.makedirs(os.path.join(ws, 'articles'), exist_ok=True)
    assets_dir = os.path.join(ws, 'assets')
    os.makedirs(assets_dir, exist_ok=True)

    title_to_slug = {}
    used = set()
    for pt in titles:
        s0 = slugify(pt, 60)
        s = s0
        n = 2
        while s in used:
            s = f'{s0}_{n}'
            n += 1
        used.add(s)
        title_to_slug[pt.lower()] = s
        title_to_slug[pt.replace(' ', '_').lower()] = s

    pages, all_cats, img_cache = [], [], {}
    log(f'Method 3B (MediaWiki API): fetching {len(titles)} articles politely (delay={delay:.1f}s, maxlag=5)…')

    for idx, pt in enumerate(titles, 1):
        if stop_event and stop_event.is_set():
            raise JobCancelled('Cancelled')
        params = urllib.parse.urlencode({
            'action': 'parse', 'page': pt, 'prop': 'text|categories|displaytitle',
            'disableeditsection': '1', 'maxlag': '5', 'format': 'json',
        })
        try:
            with opener.open(f'{api_url}?{params}', timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
            if any(m in raw[:4000].lower() for m in CAPTCHA_MARKERS):
                log('[WARN] CAPTCHA detected — pausing politely (no bypass). Packaging articles fetched so far.')
                break
            d = json.loads(raw)
            if 'error' in d:
                log(f'[WARN] API error on "{pt}": {d["error"].get("info", d["error"])}')
                continue
            pobj = d.get('parse') or {}
            raw_html = (pobj.get('text') or {}).get('*') or ''
            cats = [c.get('*').replace('_', ' ') for c in (pobj.get('categories') or []) if c.get('*') and not c.get('hidden')]
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                log(f'[WARN] HTTP {e.code} rate limit/block on "{pt}" — stopping politely and packaging fetched articles.')
                break
            log(f'[WARN] HTTP {e.code} on "{pt}"')
            continue
        except Exception as e:
            log(f'[WARN] Failed "{pt}": {e}')
            continue

        # Clean HTML, rewrite /wiki/ links & optionally download images
        try:
            doc = LH.fromstring(f'<div>{raw_html}</div>')
            for a in doc.xpath('.//a[@href]'):
                hv = a.get('href') or ''
                m = re.search(r'/wiki/([^#?]+)', hv)
                if m:
                    key = urllib.parse.unquote(m.group(1)).replace('_', ' ').lower()
                    ts = title_to_slug.get(key) or title_to_slug.get(key.replace(' ', '_'))
                    if ts:
                        a.set('href', f'{ts}.html')
                        a.set('class', (a.get('class', '') + ' luna-xref').strip())
            if include_images:
                for img in doc.xpath('.//img[@src]'):
                    src = (img.get('src') or '').strip()
                    if src.startswith('//'):
                        src = 'https:' + src
                    elif src.startswith('/'):
                        src = urllib.parse.urljoin(api_url, src)
                    if not src.startswith(('http://', 'https://')):
                        continue
                    if src not in img_cache:
                        try:
                            with opener.open(src, timeout=10) as ir:
                                idata = ir.read(5 * 1024 * 1024)
                            ext = os.path.splitext(urllib.parse.urlparse(src).path)[1].lower()
                            if ext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg'):
                                ext = '.jpg'
                            fname = f'wiki_{hashlib.sha1(src.encode()).hexdigest()[:14]}{ext}'
                            with open(os.path.join(assets_dir, fname), 'wb') as afh:
                                afh.write(idata)
                            img_cache[src] = fname
                        except Exception:
                            img_cache[src] = None
                    if img_cache[src]:
                        img.set('src', '../assets/' + img_cache[src])
                        img.attrib.pop('srcset', None)
            headings = []
            for el in doc.xpath('.//h2|.//h3'):
                ht = re.sub(r'\s+', ' ', el.text_content() or '').strip()
                if ht:
                    hid = slugify(ht, 40)
                    el.set('id', hid)
                    headings.append({'id': hid, 'level': int(el.tag[1]), 'text': ht[:100]})
            body_html = ''.join(etree.tostring(c, encoding='unicode', method='html') for c in doc)
            plain = re.sub(r'\s+', ' ', doc.text_content() or '').strip()
        except Exception:
            body_html = raw_html
            headings = []
            plain = ''

        for c in cats[:3]:
            if c not in all_cats:
                all_cats.append(c)

        pages.append({
            'slug': title_to_slug[pt.lower()],
            'source_name': pt,
            'title': pt,
            'body_html': body_html,
            'headings': headings,
            'excerpt': plain[:300],
            'plain_text': plain[:8000],
            'categories': cats[:3],
            'summary': '',
            'related': [],
            'backlinks': [],
        })
        log(f'✓ [{idx}/{len(titles)}] {pt}')
        if progress_cb:
            progress_cb('fetching', round(70.0 * idx / len(titles), 1), f'Fetched {idx}/{len(titles)}: {pt[:36]}')
        if idx < len(titles):
            time.sleep(delay)

    if not pages:
        raise RuntimeError('No MediaWiki articles could be fetched.')

    return _package_wiki_pages(ws, slug, title or slug, pages, all_cats[:40], language, description,
                               enable_ftindex, 'm3_mediawiki_api', log, progress_cb, stop_event,
                               cleanup_workspace=cleanup_workspace)


def _package_wiki_pages(ws, slug, title, pages, categories, language, description,
                        enable_ftindex, method_tag, log, progress_cb, stop_event,
                        cleanup_workspace=False):
    if progress_cb:
        progress_cb('linking', 74.0, 'Building wiki cross-links & backlinks…')
    crosslink_pages(pages, auto_link_mentions=False)

    page_map = {p['slug']: p for p in pages}
    art_dir = os.path.join(ws, 'articles')
    for p in pages:
        with open(os.path.join(art_dir, p['slug'] + '.html'), 'w', encoding='utf-8') as fh:
            fh.write(render_wiki_article_html(p, page_map, title))

    tdir = os.path.join(TEMPLATES_DIR, 'wiki_reader')
    for f in ('index.html', 'style.css', 'app.js'):
        shutil.copy(os.path.join(tdir, f), os.path.join(ws, f))

    manifest = {
        'title': title,
        'subtitle': f'{len(pages)} MediaWiki articles',
        'categories': categories,
        'pages': [
            {
                'slug': p['slug'],
                'href': f'articles/{p["slug"]}.html',
                'title': p['title'],
                'summary': p['summary'],
                'excerpt': p['excerpt'],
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
    log(f'Packaging MediaWiki ZIM -> {slug}.zim…')
    res = package_workspace_to_zim(
        ws, zim_path, title=title, name=slug,
        language=language, description=description or f'Offline MediaWiki archive: {title} ({len(pages)} articles)',
        enable_ftindex=enable_ftindex,
        progress_cb=lambda i, n: progress_cb('zim', round(78.0 + 22.0 * i / max(1, n), 1), f'ZIM {i}/{n}') if progress_cb else None,
        stop_event=stop_event,
    )
    if cleanup_workspace:
        shutil.rmtree(ws, ignore_errors=True)
        log('🧹 Cleaned temporary workspace.')
    res.update({'filename': slug + '.zim', 'pages': len(pages), 'categories': len(categories), 'method': method_tag})
    return res

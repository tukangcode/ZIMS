"""
core/html_cleaner.py — HTML Readability cleaning, Markdown rendering,
embedded data-URI asset extraction/dedup, and algorithmic cross-linking.
"""
import base64
import hashlib
import html as html_mod
import os
import re
from collections import Counter

from lxml import html as LH
from lxml import etree

from core.config import slugify

MIME_EXT = {
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/jpg': '.jpg',
    'image/gif': '.gif',
    'image/webp': '.webp',
    'image/svg+xml': '.svg',
    'image/x-icon': '.ico',
    'image/avif': '.avif',
}

NOISE_TAGS = {'script', 'style', 'noscript', 'iframe', 'template', 'form', 'button'}
NOISE_SELECTORS = [
    'nav', 'footer', 'aside',
    '[role="navigation"]', '[role="banner"]', '[role="contentinfo"]', '[role="complementary"]',
    '.cookie', '.cookie-banner', '.consent', '.popup', '.modal', '.advertisement', '.ad-slot',
    '.sidebar', '.navbox', '.mw-editsection', '.mw-jump-link', '#siteNotice', '#mw-navigation',
]
STOPWORDS = {
    # English
    'the', 'and', 'for', 'with', 'that', 'this', 'from', 'are', 'was', 'were', 'have', 'has',
    'not', 'but', 'you', 'your', 'can', 'will', 'all', 'one', 'about', 'into', 'more', 'when',
    'also', 'their', 'there', 'which', 'what', 'how', 'why', 'who', 'where', 'page', 'home',
    'article', 'guide', 'index', 'html', 'http', 'https', 'www', 'com', 'org', 'net',
    # Indonesian (prevents false cross-links/related matches on Indonesian archives)
    'yang', 'dan', 'untuk', 'dengan', 'dari', 'adalah', 'pada', 'dalam', 'atau', 'ini', 'itu',
    'tidak', 'akan', 'juga', 'oleh', 'sebagai', 'karena', 'dapat', 'lebih', 'sudah', 'telah',
    'bisa', 'kami', 'kita', 'anda', 'mereka', 'agar', 'namun', 'tetapi', 'antara', 'serta',
    'tersebut', 'bagi', 'saat', 'secara', 'harus', 'seperti', 'hanya', 'masih', 'belum', 'jadi',
}


def _decode_html_bytes(raw_bytes):
    """Detect declared HTML charset before falling back to UTF-8 / Latin-1."""
    head = (raw_bytes or b'')[:4096]
    m = re.search(rb'charset=["\']?\s*([a-zA-Z0-9._-]+)', head, re.I)
    if m:
        enc = m.group(1).decode('ascii', errors='ignore').strip()
        try:
            return raw_bytes.decode(enc, errors='replace').lstrip('\ufeff')
        except LookupError:
            pass
    try:
        return raw_bytes.decode('utf-8').lstrip('\ufeff')
    except UnicodeDecodeError:
        return raw_bytes.decode('utf-8', errors='replace').lstrip('\ufeff')


def localize_local_images(doc, source_dir, assets_dir, rel_prefix='../assets/'):
    """Copy local relative <img src> files (e.g. Chrome Save Complete *_files/ or course images) into assets/."""
    if not source_dir or not os.path.isdir(source_dir):
        return 0
    import shutil
    os.makedirs(assets_dir, exist_ok=True)
    saved = 0
    for img in doc.xpath('.//img[@src]'):
        src = (img.get('src') or '').strip()
        if not src or src.startswith(('data:', 'http://', 'https://', '//', '../assets/', '#')):
            continue
        clean_src = src.split('?', 1)[0].split('#', 1)[0]
        cand = os.path.normpath(os.path.join(source_dir, *clean_src.replace('\\', '/').split('/')))
        if os.path.isfile(cand):
            try:
                raw = open(cand, 'rb').read()
                ext = os.path.splitext(cand)[1].lower() or '.bin'
                fname = f'loc_{hashlib.sha1(raw).hexdigest()[:14]}{ext}'
                dst = os.path.join(assets_dir, fname)
                if not os.path.exists(dst):
                    shutil.copy2(cand, dst)
                    saved += 1
                img.set('src', rel_prefix + fname)
                img.attrib.pop('srcset', None)
            except Exception:
                pass
    return saved


def markdown_to_html(md_text):
    """Lightweight stdlib Markdown -> HTML converter (headings, lists, code, links, emphasis)."""
    lines = (md_text or '').replace('\r\n', '\n').split('\n')
    out, in_code, code_buf, in_ul = [], False, [], False

    def _inline(s):
        s = html_mod.escape(s)
        s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
        s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
        s = re.sub(r'\*([^*]+)\*', r'<em>\1</em>', s)
        s = re.sub(r'!\[([^\]]*)\]\(([^)]+)\)', r'<img src="\2" alt="\1">', s)
        s = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', s)
        return s

    for ln in lines:
        if ln.strip().startswith('```'):
            if in_code:
                out.append('<pre><code>' + html_mod.escape('\n'.join(code_buf)) + '</code></pre>')
                code_buf, in_code = [], False
            else:
                if in_ul:
                    out.append('</ul>')
                    in_ul = False
                in_code = True
            continue
        if in_code:
            code_buf.append(ln)
            continue

        s = ln.strip()
        if not s:
            if in_ul:
                out.append('</ul>')
                in_ul = False
            continue
        m = re.match(r'^(#{1,6})\s+(.*)$', s)
        if m:
            if in_ul:
                out.append('</ul>')
                in_ul = False
            lvl = len(m.group(1))
            out.append(f'<h{lvl}>{_inline(m.group(2))}</h{lvl}>')
            continue
        if re.match(r'^[-*+]\s+', s):
            if not in_ul:
                out.append('<ul>')
                in_ul = True
            out.append(f'<li>{_inline(re.sub(r"^[-*+]\\s+", "", s))}</li>')
            continue
        if in_ul:
            out.append('</ul>')
            in_ul = False
        if s.startswith('> '):
            out.append(f'<blockquote>{_inline(s[2:])}</blockquote>')
        elif re.match(r'^---+$', s):
            out.append('<hr>')
        else:
            out.append(f'<p>{_inline(s)}</p>')

    if in_code and code_buf:
        out.append('<pre><code>' + html_mod.escape('\n'.join(code_buf)) + '</code></pre>')
    if in_ul:
        out.append('</ul>')
    return '\n'.join(out)


def extract_data_uris(doc, assets_dir, rel_prefix='../assets/'):
    """Extract embedded data:image/* URIs into deduplicated asset files (shrinks SingleFile HTMLs)."""
    os.makedirs(assets_dir, exist_ok=True)
    saved = 0
    for img in doc.xpath('.//img[@src]'):
        src = (img.get('src') or '').strip()
        if not src.startswith('data:image/'):
            continue
        m = re.match(r'^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$', src, re.S)
        if not m:
            continue
        mime = m.group(1).lower()
        ext = MIME_EXT.get(mime, '.bin')
        try:
            raw = base64.b64decode(m.group(2))
        except Exception:
            continue
        if len(raw) < 32:
            continue
        h = hashlib.sha1(raw).hexdigest()[:16]
        fname = f'img_{h}{ext}'
        dst = os.path.join(assets_dir, fname)
        if not os.path.exists(dst):
            with open(dst, 'wb') as fh:
                fh.write(raw)
            saved += 1
        img.set('src', rel_prefix + fname)
        img.attrib.pop('srcset', None)
    return saved


def _pick_main_node(doc):
    """Heuristic Readability-style main content finder."""
    for xp in [
        '//article',
        '//main',
        '//*[@id="mw-content-text"]',
        '//*[@id="content"]',
        '//*[@role="main"]',
        '//*[contains(@class,"markdown-body")]',
        '//*[contains(@class,"article-content") or contains(@class,"post-content") or contains(@class,"entry-content")]',
    ]:
        nodes = doc.xpath(xp)
        if nodes:
            best = max(nodes, key=lambda n: len((n.text_content() or '').strip()))
            if len((best.text_content() or '').strip()) > 120:
                return best
    body = doc.xpath('//body')
    return body[0] if body else doc


def _remove_noise(root):
    # Remove script/style/iframe etc.
    for el in list(root.iter()):
        if isinstance(el.tag, str) and el.tag.lower() in NOISE_TAGS:
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
    # Remove common nav/footer/cookie/ad containers
    for xp in [
        './/nav', './/footer', './/aside', './/header',
        './/*[@role="navigation" or @role="banner" or @role="contentinfo" or @role="complementary"]',
        './/*[contains(@class,"cookie") or contains(@class,"consent") or contains(@class,"mw-editsection") or contains(@class,"navbox")]',
    ]:
        for el in list(root.xpath(xp)):
            if el is root:
                continue
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)


def parse_document(raw_bytes, filename, assets_dir, reader_mode=True, rel_asset_prefix='../assets/', source_dir=None):
    """
    Parse an HTML, Markdown, or TXT file into normalized article record:
    {title, body_html, original_html, headings, excerpt, plain_text, orig_url, images_saved}
    """
    ext = os.path.splitext(filename.lower())[1]
    text = _decode_html_bytes(raw_bytes)
    fallback_title = os.path.splitext(os.path.basename(filename))[0].replace('_', ' ').replace('-', ' ').strip()

    if ext in ('.md', '.markdown'):
        body_html = markdown_to_html(text)
        doc = LH.fromstring(f'<div>{body_html}</div>')
        h1 = doc.xpath('.//h1')
        title = (h1[0].text_content().strip() if h1 else fallback_title) or fallback_title
        headings = [el.text_content().strip() for el in doc.xpath('.//h1|.//h2|.//h3') if el.text_content().strip()]
        plain = re.sub(r'\s+', ' ', doc.text_content() or '').strip()
        return {
            'title': title[:160],
            'body_html': body_html,
            'original_html': None,
            'headings': headings[:20],
            'excerpt': plain[:320],
            'plain_text': plain[:8000],
            'orig_url': '',
            'images_saved': 0,
        }

    if ext == '.txt':
        paras = [f'<p>{html_mod.escape(p.strip())}</p>' for p in text.split('\n\n') if p.strip()]
        body_html = '\n'.join(paras) or f'<pre>{html_mod.escape(text)}</pre>'
        plain = re.sub(r'\s+', ' ', text).strip()
        return {
            'title': fallback_title[:160] or 'Untitled',
            'body_html': body_html,
            'original_html': None,
            'headings': [],
            'excerpt': plain[:320],
            'plain_text': plain[:8000],
            'orig_url': '',
            'images_saved': 0,
        }

    # HTML document
    try:
        doc = LH.fromstring(text)
    except Exception:
        doc = LH.fromstring(f'<div>{html_mod.escape(text)}</div>')

    # Detect original source URL (SingleFile saves <!-- Page saved with SingleFile url: ... --> or <link rel=canonical>)
    orig_url = ''
    m_sf = re.search(r'url:\s*(https?://[^\s<>"]+)', text[:2500])
    if m_sf:
        orig_url = m_sf.group(1).strip()
    else:
        canon = doc.xpath('//link[@rel="canonical"]/@href')
        if canon:
            orig_url = canon[0].strip()

    # Title extraction
    t_nodes = doc.xpath('//title')
    h1_nodes = doc.xpath('//h1')
    title = ''
    if h1_nodes and len(h1_nodes[0].text_content().strip()) >= 3:
        title = h1_nodes[0].text_content().strip()
    if not title and t_nodes:
        title = t_nodes[0].text_content().strip()
    if not title:
        title = fallback_title or 'Untitled'
    title = re.sub(r'\s+', ' ', title)[:160]

    # Extract embedded base64 images & copy local relative images into shared assets/ dir
    img_saved = extract_data_uris(doc, assets_dir, rel_prefix=rel_asset_prefix)
    if source_dir:
        img_saved += localize_local_images(doc, source_dir, assets_dir, rel_prefix=rel_asset_prefix)

    # Save cleaned original HTML (strips scripts for offline safety)
    orig_html = None
    if not reader_mode:
        for sc in list(doc.xpath('//script')):
            p = sc.getparent()
            if p is not None:
                p.remove(sc)
        orig_html = etree.tostring(doc, encoding='unicode', method='html')

    # Reader-mode clean content
    main_node = _pick_main_node(doc)
    _remove_noise(main_node)

    # Add anchor IDs to headings for TOC
    headings = []
    seen_h = set()
    for el in main_node.xpath('.//h1|.//h2|.//h3'):
        htxt = re.sub(r'\s+', ' ', el.text_content() or '').strip()
        if not htxt:
            continue
        hid = slugify(htxt, 40)
        if hid in seen_h:
            hid = f'{hid}_{len(seen_h)}'
        seen_h.add(hid)
        el.set('id', hid)
        headings.append({'id': hid, 'level': int(el.tag[1]), 'text': htxt[:100]})

    # Clean empty attributes / inline event handlers
    for el in main_node.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in list(el.attrib.keys()):
            if attr.lower().startswith('on'):
                del el.attrib[attr]

    body_html = etree.tostring(main_node, encoding='unicode', method='html')
    plain = re.sub(r'\s+', ' ', main_node.text_content() or '').strip()

    return {
        'title': title,
        'body_html': body_html,
        'original_html': orig_html,
        'headings': headings[:30],
        'excerpt': plain[:320],
        'plain_text': plain[:8000],
        'orig_url': orig_url,
        'images_saved': img_saved,
    }


def _tokenize(text):
    words = re.findall(r'[a-zA-Z0-9]{3,}', (text or '').lower())
    return [w for w in words if w not in STOPWORDS]


def crosslink_pages(pages, auto_link_mentions=True):
    """
    Algorithmic Stitcher & Cross-Linker:
      1. Rewrites <a href="..."> pointing to another page's original URL or filename -> relative slug link.
      2. Optionally auto-links first mention of other page titles inside <p> text.
      3. Computes backlinks (`backlinks`) and keyword-overlap `related` pages.
    Mutates each page dict in `pages` in place.
    """
    url_map = {}
    fname_map = {}
    title_map = {}
    for p in pages:
        slug = p['slug']
        if p.get('orig_url'):
            u = p['orig_url'].split('#')[0].rstrip('/').lower()
            url_map[u] = slug
        if p.get('source_name'):
            fname_map[p['source_name'].lower()] = slug
            fname_map[os.path.splitext(p['source_name'].lower())[0]] = slug
        t_clean = (p.get('title') or '').strip()
        if len(t_clean) >= 4:
            title_map[t_clean.lower()] = (t_clean, slug)

    # Sort titles longest-first for mention matching
    mention_targets = sorted(title_map.values(), key=lambda x: len(x[0]), reverse=True)[:120]
    mention_res = [
        (t, slug, re.compile(r'\b(' + re.escape(t) + r')\b', re.I))
        for t, slug in mention_targets
    ]

    backlinks = {p['slug']: [] for p in pages}
    outlinks = {p['slug']: set() for p in pages}

    for p in pages:
        my_slug = p['slug']
        html_src = p.get('body_html') or ''
        if not html_src:
            continue
        try:
            root = LH.fromstring(f'<div class="luna-wrap">{html_src}</div>')
        except Exception:
            continue

        # 1. Rewrite existing <a> links pointing to other collected pages
        for a in root.xpath('.//a[@href]'):
            href = (a.get('href') or '').strip()
            if not href or href.startswith(('#', 'mailto:', 'javascript:')):
                continue
            low = href.split('#')[0].rstrip('/').lower()
            base_fn = os.path.basename(low)
            target_slug = url_map.get(low) or fname_map.get(base_fn) or fname_map.get(os.path.splitext(base_fn)[0])
            if target_slug and target_slug != my_slug:
                a.set('href', f'{target_slug}.html')
                a.set('class', (a.get('class', '') + ' luna-xref').strip())
                outlinks[my_slug].add(target_slug)

        # 2. Optional algorithmic auto-linking of page titles inside paragraphs (first match per target)
        if auto_link_mentions and len(pages) > 1:
            linked_here = set(outlinks[my_slug])
            for para in root.xpath('.//p|.//li'):
                if para.text and len(para.text) > 12:
                    txt = para.text
                    for t_disp, t_slug, rx in mention_res:
                        if t_slug == my_slug or t_slug in linked_here:
                            continue
                        m = rx.search(txt)
                        if m:
                            before = txt[:m.start()]
                            matched = m.group(1)
                            after = txt[m.end():]
                            para.text = before
                            link_el = etree.Element('a', href=f'{t_slug}.html', **{'class': 'luna-autolink'})
                            link_el.text = matched
                            link_el.tail = after
                            para.insert(0, link_el)
                            linked_here.add(t_slug)
                            outlinks[my_slug].add(t_slug)
                            break

        # Unwrap outer luna-wrap
        p['body_html'] = ''.join(etree.tostring(c, encoding='unicode', method='html') for c in root)

    for src_slug, targets in outlinks.items():
        for dst in targets:
            if dst in backlinks and src_slug not in backlinks[dst]:
                backlinks[dst].append(src_slug)

    # 3. Keyword overlap related pages (TF-IDF-lite)
    toks = {p['slug']: Counter(_tokenize(p.get('title', '') + ' ' + p.get('plain_text', '')[:2500])) for p in pages}
    for p in pages:
        s1 = p['slug']
        p['backlinks'] = backlinks.get(s1, [])[:12]
        c1 = toks[s1]
        scores = []
        for other in pages:
            s2 = other['slug']
            if s2 == s1:
                continue
            c2 = toks[s2]
            common = set(c1.keys()) & set(c2.keys())
            if not common:
                continue
            sc = sum(min(c1[w], c2[w]) for w in common)
            if s2 in outlinks[s1] or s1 in outlinks[s2]:
                sc += 5
            scores.append((sc, s2))
        scores.sort(reverse=True)
        algo_rel = [s for _, s in scores[:5]]
        # Merge with any AI-suggested related slugs (AI first)
        merged_rel = []
        for r in (p.get('related') or []) + algo_rel:
            if r != s1 and r not in merged_rel:
                merged_rel.append(r)
        p['related'] = merged_rel[:6]

    return pages

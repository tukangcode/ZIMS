"""
engines/m5_documents/documents.py — Method 5: PDF, EPUB & Comic Archive Offline Library -> Searchable ZIM.
  - Extracts text from PDFs (via pypdf) so every page is full-text searchable in Kiwix & Terra,
    while bundling the original PDF with an embedded offline reader & direct download button.
  - Parses EPUB 2/3 ebooks cleanly (pure stdlib zipfile + XML + lxml, Zip-Slip safe),
    localizing embedded chapter images and rendering a clean chapter-by-chapter offline reader.
  - Converts CBZ/ZIP comic & doujin archives into a page-by-page manga reader inside the ZIM
    (keyboard/click navigation, fit-to-width pages) so they browse like a manga site offline.
  - Also supports Markdown & TXT reference manuals in the same folder!
"""
import base64
import hashlib
import html as html_mod
import json
import os
import posixpath
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile

from lxml import etree, html as LH

from core.ai_engine import ai_stitch_and_organize
from core.config import OUT_DIR, TEMPLATES_DIR, WORKSPACES, slugify
from core.html_cleaner import crosslink_pages, parse_document
from core.zim_builder import DirectSource, JobCancelled, ensure_inputs_outside_workspace, package_workspace_to_zim
from engines.m1_html_stitcher.stitcher import render_wiki_article_html

DOC_EXTS = {'.pdf', '.epub', '.cbz', '.zip', '.md', '.markdown', '.txt'}
COMIC_EXTS = {'.cbz', '.zip'}
COMIC_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp'}
DOC_UI_THEMES = {
    'kindle':      {'mark': '📚', 'default_mode': 'dark',  'label': 'Kindle Bookshelf'},
    'openlibrary': {'mark': '🏛', 'default_mode': 'light', 'label': 'Open Library'},
    'gutenberg':   {'mark': '§',  'default_mode': 'light', 'label': 'Project Gutenberg'},
    'minimal':     {'mark': '▤',  'default_mode': 'light', 'label': 'Minimal Library'},
    'hanime':      {'mark': '🌸', 'default_mode': 'dark',  'label': 'Hanime Manga Shelf'},
}


def _render_doc_page_html(page, all_pages_map, archive_title, ui_theme='kindle'):
    """Render an individual book/document reader page styled to match the selected M5 library theme."""
    esc = html_mod.escape
    theme = ui_theme if ui_theme in DOC_UI_THEMES else 'kindle'
    tmeta = DOC_UI_THEMES[theme]
    toc_items = ''.join(
        f'<li style="padding-left:{(h["level"] - 1) * 10}px"><a href="#{esc(h["id"])}">{esc(h["text"])}</a></li>'
        for h in (page.get('headings') or []) if isinstance(h, dict)
    )
    toc_html = (
        f'<aside class="side"><h4>Contents</h4><ul>{toc_items}</ul></aside>'
        if toc_items else
        '<aside class="side"><h4>Navigation</h4><ul><li><a href="../index.html">← Back to Library</a></li></ul></aside>'
    )
    rel_links = []
    for rslug in (page.get('related') or []):
        rp = all_pages_map.get(rslug)
        if rp:
            rel_links.append(f'<li><a href="{esc(rslug)}.html">{esc(rp["title"])}</a></li>')
    back_links = []
    for bslug in (page.get('backlinks') or []):
        bp = all_pages_map.get(bslug)
        if bp:
            back_links.append(f'<li><a href="{esc(bslug)}.html">{esc(bp["title"])}</a></li>')
    right_parts = []
    if rel_links:
        right_parts.append(f'<h4>Related Books</h4><ul>{"".join(rel_links)}</ul>')
    if back_links:
        right_parts.append(f'<h4 style="margin-top:14px">Referenced By ({len(back_links)})</h4><ul>{"".join(back_links)}</ul>')
    if not right_parts:
        right_parts.append('<h4>Library</h4><ul><li><a href="../index.html">← All Books</a></li></ul>')
    right_html = f'<aside class="side">{"".join(right_parts)}</aside>'
    tags_html = ''.join(f'<span class="stat">{esc(t)}</span>' for t in (page.get('categories') or []))
    sum_html = f'<div class="art-summary"><b>Summary:</b> {esc(page["summary"])}</div>' if page.get('summary') else ''
    return f"""<!doctype html>
<html lang="en" data-ui="{esc(theme)}" data-mode="{esc(tmeta['default_mode'])}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(page['title'])} — {esc(archive_title)}</title>
<link rel="stylesheet" href="../style.css">
</head>
<body>
<header class="topbar">
  <a class="brand" href="../index.html">
    <span class="brand-mark">{esc(tmeta['mark'])}</span>
    <span><b>{esc(archive_title)}</b><small>← Back to {esc(tmeta['label'])}</small></span>
  </a>
  <div style="margin-left:auto;display:flex;gap:8px;align-items:center;flex-wrap:wrap">
    {tags_html}
    <button class="tbtn" id="modeBtn" type="button" title="Toggle Dark/Light">◐</button>
  </div>
</header>
<div class="art-layout">
  {toc_html}
  <article class="article">
    <h1>{esc(page['title'])}</h1>
    {sum_html}
    {page['body_html']}
  </article>
  {right_html}
</div>
<script>
(function(){{
  var k='luna_doc_mode_{theme}';
  try{{var m=localStorage.getItem(k);if(m)document.documentElement.setAttribute('data-mode',m);}}catch(e){{}}
  var b=document.getElementById('modeBtn');
  if(b)b.onclick=function(){{
    var n=document.documentElement.getAttribute('data-mode')==='dark'?'light':'dark';
    document.documentElement.setAttribute('data-mode',n);
    try{{localStorage.setItem(k,n);}}catch(e){{}}
  }};
}})();
</script>
</body>
</html>"""


def _extract_pdf_text(pdf_path, max_pages=400, max_chars=80000):
    """Extract clean searchable text and metadata from a PDF using pypdf."""
    meta_title, author, page_count = '', '', 0
    chunks = []
    total_chars = 0
    try:
        from pypdf import PdfReader
        reader = PdfReader(pdf_path)
        page_count = len(reader.pages)
        md = reader.metadata or {}
        meta_title = str(getattr(md, 'title', '') or md.get('/Title', '') or '').strip()
        author = str(getattr(md, 'author', '') or md.get('/Author', '') or '').strip()
        for idx, page in enumerate(reader.pages[:max_pages], 1):
            try:
                txt = (page.extract_text() or '').strip()
            except Exception:
                txt = ''
            if txt:
                chunks.append(f'--- Page {idx} ---\n{txt}')
                total_chars += len(txt)
                if total_chars >= max_chars:
                    break
    except ImportError:
        try:
            import pymupdf
            with pymupdf.open(pdf_path) as doc:
                page_count = len(doc)
                info = doc.metadata or {}
                meta_title = info.get('title') or ''
                author = info.get('author') or ''
                for i in range(min(page_count,max_pages)):
                    txt = doc[i].get_text().strip()
                    if txt:
                        chunks.append(f'--- Page {i+1} ---\n{txt}')
                        total_chars += len(txt)
                        if total_chars >= max_chars:
                            break
        except (ImportError, RuntimeError, ValueError, OSError):
            pass
    except Exception:
        pass
    return {
        'title': meta_title,
        'author': author,
        'page_count': page_count,
        'text': '\n\n'.join(chunks)[:max_chars],
    }



def _thumbnail(source, dest, pdf=False):
    # Keep the catalog image independent of the original document.
    from PIL import Image
    if pdf:
        import pymupdf
        with pymupdf.open(source) as doc:
            page = doc[0]
            scale = min(200 / page.rect.width, 280 / page.rect.height)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale),
                                  colorspace=pymupdf.csRGB, alpha=False, annots=False)
            image = Image.frombytes('RGB', (pix.width, pix.height), pix.samples)
    else:
        with Image.open(source) as original:
            if original.width * original.height > 24000000:
                return False
            original.thumbnail((200, 280))
            rgba = original.convert('RGBA')
            image = Image.new('RGB', rgba.size, 'white')
            image.paste(rgba, mask=rgba.getchannel('A'))
    image.save(dest, format='JPEG', quality=78, optimize=True)
    return True


def _parse_epub(epub_path, assets_dir, rel_asset_prefix='../assets/'):
    """Parse an EPUB 2/3 file into combined clean HTML + headings + localized images (Zip-Slip safe)."""
    os.makedirs(assets_dir, exist_ok=True)
    fallback_title = os.path.splitext(os.path.basename(epub_path))[0].replace('_', ' ').replace('-', ' ').strip()
    title, author = fallback_title, ''
    chapter_htmls = []
    headings = []
    plain_parts = []
    img_map = {}  # normalized zip path -> rel_asset_prefix + filename

    with zipfile.ZipFile(epub_path, 'r') as zf:
        names = set(zf.namelist())
        # 1. Locate OPF path via META-INF/container.xml
        opf_path = ''
        if 'META-INF/container.xml' in names:
            try:
                croot = ET.fromstring(zf.read('META-INF/container.xml'))
                for el in croot.iter():
                    if el.tag.split('}')[-1] == 'rootfile' and el.get('full-path'):
                        opf_path = el.get('full-path').lstrip('/')
                        break
            except Exception:
                pass
        if not opf_path:
            opfs = [n for n in names if n.lower().endswith('.opf')]
            opf_path = opfs[0] if opfs else ''

        opf_dir = posixpath.dirname(opf_path) if opf_path else ''
        manifest = {}   # id -> (zip_path, media_type)
        spine_ids = []
        cover_ids = []

        if opf_path and opf_path in names:
            try:
                oroot = ET.fromstring(zf.read(opf_path))
                for el in oroot.iter():
                    tag = el.tag.split('}')[-1].lower()
                    if tag == 'title' and el.text and not title_set(title, fallback_title):
                        title = el.text.strip()[:160]
                    elif tag == 'creator' and el.text and not author:
                        author = el.text.strip()[:100]
                    elif tag == 'meta' and el.get('name') == 'cover':
                        cover_ids.append(el.get('content'))
                    elif tag == 'item':
                        iid = el.get('id')
                        if 'cover-image' in (el.get('properties') or '').split():
                            cover_ids.insert(0, iid)
                        href = el.get('href')
                        mt = (el.get('media-type') or '').lower()
                        if iid and href:
                            from urllib.parse import unquote
                            zp = posixpath.normpath(posixpath.join(opf_dir, unquote(href.split('#', 1)[0]))).lstrip('/')
                            if not zp.startswith('..'):
                                manifest[iid] = (zp, mt)
                    elif tag == 'itemref':
                        idref = el.get('idref')
                        if idref:
                            spine_ids.append(idref)
            except Exception:
                pass

        # Extract embedded images from EPUB into shared assets/
        for iid, (zp, mt) in manifest.items():
            if mt.startswith('image/') and zp in names:
                try:
                    raw_img = zf.read(zp)
                    if len(raw_img) < 32:
                        continue
                    ext = os.path.splitext(zp)[1].lower() or '.jpg'
                    fname = f'ep_{hashlib.sha1(raw_img).hexdigest()[:14]}{ext}'
                    dst = os.path.join(assets_dir, fname)
                    if not os.path.exists(dst):
                        with open(dst, 'wb') as afh:
                            afh.write(raw_img)
                    img_map[zp] = rel_asset_prefix + fname
                except Exception:
                    pass

        cover_ids.extend(i for i,(path,mt) in manifest.items()
                         if mt.startswith('image/') and 'cover' in (i+posixpath.basename(path)).lower())
        cover_source = next((os.path.join(assets_dir, posixpath.basename(img_map[manifest[i][0]]))
                             for i in cover_ids if i in manifest and manifest[i][0] in img_map), None)

        # Resolve ordered chapter files
        chapter_paths = []
        for sid in spine_ids:
            if sid in manifest:
                zp, mt = manifest[sid]
                if zp in names and ('html' in mt or zp.lower().endswith(('.xhtml', '.html', '.htm'))):
                    chapter_paths.append(zp)
        if not chapter_paths:
            chapter_paths = sorted(n for n in names if n.lower().endswith(('.xhtml', '.html', '.htm')))

        for ch_idx, zp in enumerate(chapter_paths[:200], 1):
            try:
                raw_ch = zf.read(zp).decode('utf-8', errors='replace')
                doc = LH.fromstring(raw_ch)
            except Exception:
                continue
            body_nodes = doc.xpath('//body')
            root = body_nodes[0] if body_nodes else doc
            for bad in list(root.xpath('.//script|.//style')):
                p = bad.getparent()
                if p is not None:
                    p.remove(bad)
            ch_dir = posixpath.dirname(zp)
            for img in root.xpath('.//img[@src]'):
                src = (img.get('src') or '').strip()
                if not src or src.startswith(('data:', 'http://', 'https://')):
                    continue
                norm_img = posixpath.normpath(posixpath.join(ch_dir, src.split('#', 1)[0])).lstrip('/')
                if norm_img in img_map:
                    img.set('src', img_map[norm_img])
            # Extract chapter headings for TOC
            for h_el in root.xpath('.//h1|.//h2|.//h3'):
                ht = re.sub(r'\s+', ' ', h_el.text_content() or '').strip()
                if ht:
                    hid = slugify(f'ch{ch_idx}_{ht}', 44)
                    h_el.set('id', hid)
                    headings.append({'id': hid, 'level': int(h_el.tag[1]), 'text': ht[:100]})
            frag = ''.join(etree.tostring(c, encoding='unicode', method='html') for c in root)
            if frag.strip():
                chapter_htmls.append(f'<section class="epub-chapter" data-ch="{ch_idx}">{frag}</section>')
                plain_parts.append(re.sub(r'\s+', ' ', root.text_content() or '').strip())

    plain = ' '.join(plain_parts).strip()
    meta_bar = f'<p style="color:var(--mut);font-size:13px"><b>Author:</b> {html_mod.escape(author)} · {len(chapter_htmls)} chapter(s)</p>' if author else ''
    body_html = meta_bar + '\n<hr>\n'.join(chapter_htmls)
    if not body_html.strip():
        body_html = '<p>Empty EPUB content.</p>'
    return {
        'title': title or fallback_title,
        'author': author,
        'body_html': body_html,
        'headings': headings[:40],
        'excerpt': plain[:320],
        'plain_text': plain[:12000],
        'chapters': len(chapter_htmls), 'cover_source': cover_source,
    }


def title_set(cur, fallback):
    return bool(cur and cur != fallback)


def _natural_key(name):
    """Digit-aware sort key so page 2 sorts before page 10 inside archives."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', str(name))]


def _parse_comic_archive(archive_path, assets_dir, rel_asset_prefix='../assets/', max_pages=300, asset_prefix=None):
    """Convert a CBZ/ZIP comic archive into a manga-reader page inside the ZIM workspace.

    Extracts page images (Zip-Slip safe: per-archive unique naming), sorts
    them naturally by archive path (preserving chapter folders), and renders a
    self-contained reader — one page visible at a time with prev/next buttons,
    a page counter, keyboard arrows and click-to-advance — that works fully
    offline in Kiwix/Terra, like browsing a manga site. Returns a dict
    compatible with the EPUB branch of M5.
    """
    esc = html_mod.escape
    os.makedirs(assets_dir, exist_ok=True)
    fallback_title = os.path.splitext(os.path.basename(archive_path))[0].replace('_', ' ').replace('-', ' ').strip()
    title = fallback_title or 'Comic Archive'
    if asset_prefix:
        prefix = slugify(asset_prefix, 40)
    else:
        path_sig = hashlib.sha1(os.path.abspath(archive_path).encode('utf-8', errors='replace')).hexdigest()[:8]
        prefix = f'{slugify(fallback_title or "comic", 28)}_{path_sig}'

    pages_meta = []  # (zip entry name, rel src for the reader HTML)
    first_extracted = None
    with zipfile.ZipFile(archive_path, 'r') as zf:
        images = []
        for i in zf.infolist():
            if i.is_dir():
                continue
            norm_name = i.filename.replace('\\', '/').lstrip('/')
            base = posixpath.basename(norm_name)
            if norm_name.startswith('__MACOSX/') or base.startswith('._'):
                continue
            if os.path.splitext(base)[1].lower() in COMIC_IMAGE_EXTS:
                images.append((norm_name, i))
        images.sort(key=lambda pair: _natural_key(pair[0]))
        for idx, (_norm_name, info) in enumerate(images[:max_pages], 1):
            ext = os.path.splitext(info.filename)[1].lower()
            fname = f'comic_{prefix}_{idx:04d}{ext}'
            dst = os.path.join(assets_dir, fname)
            try:
                with zf.open(info) as src, open(dst, 'wb') as out:
                    shutil.copyfileobj(src, out, 1024 * 256)
            except Exception:
                continue  # skip unreadable entry, keep the rest of the book
            if first_extracted is None:
                first_extracted = dst
            pages_meta.append((info.filename, rel_asset_prefix + fname))

    if not pages_meta:
        # Fallback: archive without page images — list its raw entries instead.
        body = '<p>No page images found in this archive. Raw entries:</p><ul>'
        with zipfile.ZipFile(archive_path, 'r') as zf:
            for name in zf.namelist()[:100]:
                body += f'<li>{esc(name)}</li>'
        body += '</ul>'
        return {'title': title[:160], 'author': '', 'body_html': body, 'headings': [],
                'excerpt': 'Comic archive (no page images detected)',
                'plain_text': title, 'pages': 0, 'cover_source': None}

    n = len(pages_meta)
    figs = []
    for p, (src_name, rel_src) in enumerate(pages_meta, 1):
        shown = ' style="display:block"' if p == 1 else ''
        load = 'eager' if p == 1 else 'lazy'
        figs.append(
            f'<figure class="cr-page" data-p="{p}"{shown}>'
            f'<img src="{esc(rel_src)}" alt="{esc(title)} — page {p}" loading="{load}">'
            f'<figcaption>Page {p} of {n}</figcaption></figure>')

    reader_html = f"""<style>
.cr-wrap{{max-width:900px;margin:0 auto}}
.cr-bar{{display:flex;justify-content:space-between;align-items:center;gap:8px;margin:10px 0;flex-wrap:wrap}}
.cr-btn{{padding:7px 14px;border-radius:8px;border:1px solid var(--line,#2a2a3a);background:var(--panel2,#1d2130);color:var(--txt,#eef1f7);cursor:pointer;font:600 13px inherit}}
.cr-btn:hover{{border-color:#e0559a}}
.cr-count{{font-size:12.5px;color:var(--mut,#8e97ad);font-weight:600}}
.cr-page{{display:none;margin:0 0 14px;text-align:center}}
.cr-page img{{max-width:100%;height:auto;border-radius:10px;box-shadow:0 6px 22px rgba(0,0,0,.35);cursor:pointer}}
.cr-page figcaption{{font-size:11.5px;color:var(--mut,#8e97ad);margin-top:6px}}
.cr-hint{{font-size:11.5px;color:var(--mut,#8e97ad);text-align:center;margin:4px 0 10px}}
</style>
<div class="cr-wrap" id="crWrap">
  <div class="cr-bar">
    <button class="cr-btn" type="button" data-cr="prev">&#8249; Prev</button>
    <span class="cr-count" id="crCount">1 / {n}</span>
    <button class="cr-btn" type="button" data-cr="next">Next &#8250;</button>
  </div>
  <p class="cr-hint">Arrow keys, click a page, or use the buttons to flip — works fully offline in the ZIM.</p>
  {''.join(figs)}
  <div class="cr-bar">
    <button class="cr-btn" type="button" data-cr="prev">&#8249; Prev</button>
    <span class="cr-count">{n} page{'s' if n != 1 else ''}</span>
    <button class="cr-btn" type="button" data-cr="next">Next &#8250;</button>
  </div>
</div>
<script>
(function(){{
  var pages=[].slice.call(document.querySelectorAll('.cr-page')),cur=0;
  function show(i){{
    i=Math.max(0,Math.min(pages.length-1,i));
    if(i===cur)return;
    pages[cur].style.display='none';cur=i;pages[cur].style.display='block';
    var c=document.getElementById('crCount');if(c)c.textContent=(cur+1)+' / '+pages.length;
    pages[cur].scrollIntoView({{block:'start',behavior:'smooth'}});
  }}
  [].forEach.call(document.querySelectorAll('[data-cr]'),function(b){{
    b.onclick=function(){{show(b.getAttribute('data-cr')==='prev'?cur-1:cur+1);}};
  }});
  pages.forEach(function(f,i){{var im=f.querySelector('img');if(im)im.onclick=function(){{show(i+1);}};}});
  document.addEventListener('keydown',function(e){{
    if(e.key==='ArrowRight'||e.key===' '){{e.preventDefault();show(cur+1);}}
    if(e.key==='ArrowLeft'){{e.preventDefault();show(cur-1);}}
  }});
}})();
</script>"""

    return {
        'title': title[:160],
        'author': '',
        'body_html': reader_html,
        'headings': [],
        'excerpt': f'{n} pages · comic archive ({os.path.basename(archive_path)})',
        'plain_text': f'{title} — comic archive with {n} pages',
        'pages': n,
        'cover_source': first_extracted,
    }


def _collect_doc_inputs(folder_path=None, uploaded_files=None):
    items = []
    seen_paths = set()
    if folder_path and os.path.isdir(folder_path):
        base = os.path.abspath(folder_path)
        for root, dirs, fnames in os.walk(base):
            dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
            rel_dir = os.path.relpath(root, base)
            cat = '' if rel_dir == '.' else rel_dir.split(os.sep)[0].replace('_', ' ').title()
            for fn in sorted(fnames):
                ext = os.path.splitext(fn.lower())[1]
                if ext in DOC_EXTS:
                    full = os.path.join(root, fn)
                    pkey = os.path.normcase(os.path.abspath(full))
                    if pkey not in seen_paths:
                        seen_paths.add(pkey)
                        items.append((fn, full, None, cat))
    for uf in (uploaded_files or []):
        if not isinstance(uf, dict):
            continue
        p = (uf.get('path') or '').strip()
        name = os.path.basename(uf.get('name') or p or 'doc.pdf')
        ext = os.path.splitext(name.lower())[1]
        if ext not in DOC_EXTS:
            continue
        if p and os.path.isfile(p):
            pkey = os.path.normcase(os.path.abspath(p))
            if pkey not in seen_paths:
                seen_paths.add(pkey)
                items.append((name, p, None, uf.get('category') or ''))
        elif uf.get('content_b64'):
            items.append((name, None, base64.b64decode(uf['content_b64']), uf.get('category') or ''))
        elif ext in ('.md','.markdown','.txt') and isinstance(uf.get('content'),str):
            items.append((name, None, uf['content'].encode('utf-8'), uf.get('category') or ''))
    return items


def build_documents_library(slug, title, folder_path=None, uploaded_files=None,
                            use_ai=False, ai_cfg=None, language='eng', description='',
                            enable_ftindex=True, log=print, progress_cb=None, stop_event=None,
                            ui_theme='kindle', thumbnails=True, cleanup_workspace=False):
    """Method 5: Package PDFs, EPUBs, Markdown & TXT into a unified searchable Offline Document Library ZIM."""
    ui_theme = (ui_theme or 'kindle').strip().lower()
    if ui_theme not in DOC_UI_THEMES:
        ui_theme = 'kindle'
    inputs = _collect_doc_inputs(folder_path, uploaded_files)
    if not inputs:
        raise RuntimeError('No .pdf, .epub, .cbz, .zip, .md, or .txt documents found.')

    slug = slugify(slug or title or 'document_library')
    ws = os.path.join(WORKSPACES, slug)
    ensure_inputs_outside_workspace(ws, [folder_path] + [fp for _, fp, _, _ in inputs if fp])
    zim_path = os.path.join(OUT_DIR, slug + '.zim')
    if os.path.exists(zim_path):
        for _, fp, _, _ in inputs:
            if fp and os.path.exists(fp) and os.path.samefile(fp, zim_path):
                raise ValueError('Output ZIM cannot replace a source document. Choose a different archive slug.')
    if os.path.isdir(ws):
        shutil.rmtree(ws)
    art_dir = os.path.join(ws, 'articles')
    books_dir = os.path.join(ws, 'books')
    assets_dir = os.path.join(ws, 'assets')
    os.makedirs(art_dir, exist_ok=True)
    os.makedirs(books_dir, exist_ok=True)
    os.makedirs(assets_dir, exist_ok=True)

    log(f'Method 5 (Document & Comic Library): indexing {len(inputs)} document(s)…')
    pages = []
    direct_files = {}
    used_slugs = set()
    categories = []
    esc = html_mod.escape

    for idx, (fname, fpath, raw_bytes, folder_cat) in enumerate(inputs, 1):
        if stop_event and stop_event.is_set():
            raise JobCancelled('Cancelled')
        ext = os.path.splitext(fname.lower())[1]
        base_name = os.path.splitext(fname)[0].replace('_', ' ').replace('-', ' ').strip() or f'Document {idx}'

        # Ensure file exists on disk for pdf/epub readers
        work_src = fpath
        tmp_f = None
        if not work_src and raw_bytes is not None:
            tmp_f = os.path.join(ws, f'_tmp_{idx}{ext}')
            with open(tmp_f, 'wb') as tfh:
                tfh.write(raw_bytes)
            work_src = tmp_f

        s0 = slugify(base_name, 56)
        pslug = s0
        n = 2
        while pslug in used_slugs:
            pslug = f'{s0}_{n}'
            n += 1
        used_slugs.add(pslug)

        cats = [folder_cat] if folder_cat else []
        if ext == '.pdf':
            dst_pdf = pslug + '.pdf'
            if fpath and os.path.isfile(fpath) and os.path.getsize(fpath) > 0:
                direct_files[f'books/{dst_pdf}'] = DirectSource(fpath)
            else:
                shutil.copy2(work_src, os.path.join(books_dir, dst_pdf))
            pdf_info = _extract_pdf_text(work_src)
            doc_title = pdf_info['title'] or base_name
            meta_bits = []
            if pdf_info['author']:
                meta_bits.append(f'Author: {pdf_info["author"]}')
            if pdf_info['page_count']:
                meta_bits.append(f'{pdf_info["page_count"]} pages')
            meta_bits.append(f'{os.path.getsize(work_src) / 1048576:.2f} MB PDF')
            txt = pdf_info['text']
            if not txt:
                log(f'No searchable text extracted for {fname}. Original PDF attached.')
            if not cats:
                cats = ['PDF Books']
            body_html = (
                f'<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px">'
                f'<span style="color:var(--mut);font-size:13px">{esc(" · ".join(meta_bits))}</span>'
                f'<a href="../books/{esc(dst_pdf)}" download style="padding:7px 14px;border-radius:8px;background:#7c6cf6;color:#fff;text-decoration:none;font-weight:600;font-size:13px">⬇ Download PDF</a>'
                f'</div>'
                f'<iframe src="../books/{esc(dst_pdf)}" style="width:100%;height:76vh;border:1px solid var(--line);border-radius:10px;background:#fff"></iframe>'
                + (
                    f'<details style="margin-top:16px;padding:12px 14px;border:1px solid var(--line);border-radius:10px">'
                    f'<summary style="cursor:pointer;font-weight:700">📄 Extracted Searchable Full Text ({pdf_info["page_count"]} pages)</summary>'
                    f'<div style="margin-top:10px;white-space:pre-wrap;font-size:13px;line-height:1.6">{esc(txt)}</div>'
                    f'</details>'
                    if txt else ''
                )
            )
            plain = re.sub(r'\s+', ' ', txt).strip()
            pages.append({
                'slug': pslug, 'source_name': fname, 'title': doc_title[:160],
                'author': pdf_info['author'] or '',
                'format': 'PDF',
                'pages_count': int(pdf_info['page_count'] or 0),
                'chapters': 0,
                'size_mb': round(os.path.getsize(work_src) / 1048576.0, 2),
                'download_href': f'books/{dst_pdf}',
                'body_html': body_html, 'headings': [], 'excerpt': (plain[:300] or ' · '.join(meta_bits)),
                'plain_text': plain[:12000], 'orig_url': '', 'categories': cats,
                'summary': '', 'related': [], 'backlinks': [],
            })
        elif ext == '.epub':
            ep = _parse_epub(work_src, assets_dir, rel_asset_prefix='../assets/')
            if not cats:
                cats = ['EPUB E-Books']
            pages.append({
                'slug': pslug, 'source_name': fname, 'title': ep['title'][:160],
                'author': ep.get('author') or '',
                'format': 'EPUB',
                'pages_count': 0,
                'chapters': int(ep.get('chapters') or 0),
                'size_mb': round(os.path.getsize(work_src) / 1048576.0, 2),
                'download_href': '',
                'body_html': ep['body_html'], 'headings': ep['headings'],
                'excerpt': ep['excerpt'], 'plain_text': ep['plain_text'],
                'orig_url': '', 'categories': cats, 'summary': '', 'related': [], 'backlinks': [],
            })
        elif ext in COMIC_EXTS:
            comic = _parse_comic_archive(work_src, assets_dir, rel_asset_prefix='../assets/', asset_prefix=pslug)
            if not cats:
                cats = ['Comics & Doujinshi']
            dst_comic = pslug + ('.cbz' if ext == '.cbz' else '.zip')
            if fpath and os.path.isfile(fpath) and os.path.getsize(fpath) > 0:
                direct_files[f'books/{dst_comic}'] = DirectSource(fpath)
            else:
                shutil.copy2(work_src, os.path.join(books_dir, dst_comic))
            pages.append({
                'slug': pslug, 'source_name': fname, 'title': comic['title'],
                'author': '',
                'format': 'CBZ' if ext == '.cbz' else 'ZIP',
                'pages_count': int(comic.get('pages') or 0),
                'chapters': 0,
                'size_mb': round(os.path.getsize(work_src) / 1048576.0, 2),
                'download_href': f'books/{dst_comic}',
                'body_html': comic['body_html'], 'headings': [],
                'excerpt': comic['excerpt'], 'plain_text': comic['plain_text'],
                'orig_url': '', 'categories': cats, 'summary': '',
                'related': [], 'backlinks': [],
            })
        else:
            raw_b = raw_bytes if raw_bytes is not None else open(work_src, 'rb').read()
            parsed = parse_document(raw_b, fname, assets_dir, reader_mode=True, rel_asset_prefix='../assets/')
            if not cats:
                cats = ['Notes & Guides']
            pages.append({
                'slug': pslug, 'source_name': fname, 'title': parsed['title'],
                'author': '',
                'format': ext.lstrip('.').upper() or 'DOC',
                'pages_count': 0,
                'chapters': 0,
                'size_mb': round(len(raw_b) / 1048576.0, 2),
                'download_href': '',
                'body_html': parsed['body_html'], 'headings': parsed['headings'],
                'excerpt': parsed['excerpt'], 'plain_text': parsed['plain_text'],
                'orig_url': '', 'categories': cats, 'summary': '', 'related': [], 'backlinks': [],
            })

        if thumbnails:
            source = None
            if ext == '.pdf':
                source = work_src
            elif ext == '.epub':
                source = ep.get('cover_source')
            elif ext in COMIC_EXTS:
                source = comic.get('cover_source')
            if source:
                name = f'cover-{idx}.jpg'
                try:
                    if _thumbnail(source, os.path.join(assets_dir, name), pdf=ext == '.pdf'):
                        pages[-1]['cover'] = 'assets/' + name
                except Exception as exc:
                    log(f'Using text cover for {fname} ({type(exc).__name__})')

        if tmp_f and os.path.exists(tmp_f):
            try:
                os.remove(tmp_f)
            except OSError:
                pass

        for c in cats:
            if c and c not in categories:
                categories.append(c)
        if progress_cb:
            progress_cb('parsing', round(55.0 * idx / len(inputs), 1), f'Indexed {idx}/{len(inputs)}: {fname[:36]}')

    if use_ai and pages:
        if progress_cb:
            progress_cb('ai', 65.0, '✨ AI categorizing & summarizing documents…')
        try:
            ai_res = ai_stitch_and_organize(
                [{'slug': p['slug'], 'title': p['title'], 'excerpt': p['excerpt'],
                  'headings': [h['text'] if isinstance(h, dict) else str(h) for h in (p.get('headings') or [])[:6]]} for p in pages],
                ai_cfg=ai_cfg, mode='wiki', log=log,
            )
            for c in (ai_res.get('categories') or []):
                if c not in categories:
                    categories.append(c)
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
        except Exception as e:
            log(f'[WARN] AI organize skipped: {e}')

    crosslink_pages(pages, auto_link_mentions=False)
    page_map = {p['slug']: p for p in pages}
    for p in pages:
        with open(os.path.join(art_dir, p['slug'] + '.html'), 'w', encoding='utf-8') as fh:
            fh.write(_render_doc_page_html(p, page_map, title or slug, ui_theme=ui_theme))

    tdir = os.path.join(TEMPLATES_DIR, 'doc_library')
    for f in ('index.html', 'style.css', 'app.js'):
        shutil.copy(os.path.join(tdir, f), os.path.join(ws, f))

    manifest = {
        'title': title or slug,
        'subtitle': f'{len(pages)} offline documents (PDF / EPUB / Comics / Guides)',
        'ui_theme': ui_theme,
        'categories': categories,
        'pages': [
            {
                'slug': p['slug'], 'href': f'articles/{p["slug"]}.html',
                'title': p['title'], 'author': p.get('author', ''),
                'format': p.get('format', 'DOC'), 'cover': p.get('cover', ''),
                'pages_count': p.get('pages_count', 0),
                'chapters': p.get('chapters', 0),
                'size_mb': p.get('size_mb'),
                'download_href': p.get('download_href', ''),
                'summary': p['summary'], 'excerpt': p['excerpt'],
                'categories': p['categories'],
                'headings': [h['text'] if isinstance(h, dict) else str(h) for h in (p.get('headings') or [])[:10]],
                'backlinks_count': len(p['backlinks']),
            }
            for p in pages
        ],
    }
    with open(os.path.join(ws, 'data.js'), 'w', encoding='utf-8') as fh:
        fh.write('window.LUNA_MANIFEST=' + json.dumps(manifest, ensure_ascii=False, separators=(',', ':')) + ';\n')

    direct_bytes = sum(s.size for s in direct_files.values())
    if direct_files:
        log(f'Direct packing: {len(direct_files)} file(s) ({direct_bytes / 1048576:.1f} MiB) without workspace copy.')
    log(f'Packaging Document Library ZIM ({DOC_UI_THEMES[ui_theme]["label"]}) -> {slug}.zim…')
    res = package_workspace_to_zim(
        ws, zim_path, title=title or slug, name=slug,
        language=language, description=description or f'Offline document library: {title} ({len(pages)} docs)',
        enable_ftindex=enable_ftindex,
        progress_cb=lambda i, n: progress_cb('zim', round(75.0 + 25.0 * i / max(1, n), 1), f'ZIM {i}/{n}') if progress_cb else None,
        stop_event=stop_event,
        direct_files=direct_files,
    )
    if cleanup_workspace:
        shutil.rmtree(ws, ignore_errors=True)
        log('🧹 Cleaned temporary workspace.')
    res.update({
        'filename': slug + '.zim', 'pages': len(pages), 'categories': len(categories),
        'ui_theme': ui_theme, 'method': 'm5_documents',
        'direct_files': len(direct_files), 'direct_bytes': direct_bytes,
    })
    return res

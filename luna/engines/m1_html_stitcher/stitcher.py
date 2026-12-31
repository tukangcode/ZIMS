"""
engines/m1_html_stitcher/stitcher.py — Method 1: Gather standalone HTML/SingleFile/MD/TXT pages
and stitch + connect them via Algorithm & optional AI into an offline Wiki ZIM.
"""
import base64
import html as html_mod
import json
import os
import shutil

from core.ai_engine import ai_stitch_and_organize
from core.config import OUT_DIR, TEMPLATES_DIR, WORKSPACES, slugify
from core.html_cleaner import crosslink_pages, parse_document
from core.zim_builder import JobCancelled, ensure_inputs_outside_workspace, package_workspace_to_zim

ALLOWED_EXTS = {'.html', '.htm', '.md', '.markdown', '.txt'}


def render_wiki_article_html(page, all_pages_map, archive_title):
    """Wrap cleaned article HTML in the offline Wiki Reader shell with TOC, Backlinks & Related."""
    esc = html_mod.escape
    toc_items = ''.join(
        f'<li style="padding-left:{(h["level"] - 1) * 10}px"><a href="#{esc(h["id"])}">{esc(h["text"])}</a></li>'
        for h in (page.get('headings') or []) if isinstance(h, dict)
    )
    toc_html = f'<aside class="side"><h4>On This Page</h4><ul>{toc_items}</ul></aside>' if toc_items else '<aside class="side"><h4>Navigation</h4><ul><li><a href="../index.html">← All Articles</a></li></ul></aside>'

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
        right_parts.append(f'<h4>Related Pages</h4><ul>{"".join(rel_links)}</ul>')
    if back_links:
        right_parts.append(f'<h4 style="margin-top:14px">Backlinks ({len(back_links)})</h4><ul>{"".join(back_links)}</ul>')
    if not right_parts:
        right_parts.append('<h4>Archive</h4><ul><li><a href="../index.html">← Back to Index</a></li></ul>')
    right_html = f'<aside class="side">{"".join(right_parts)}</aside>'

    tags_html = ''.join(f'<span class="tag">{esc(t)}</span>' for t in (page.get('categories') or []))
    sum_html = f'<div class="art-summary"><b>Summary:</b> {esc(page["summary"])}</div>' if page.get('summary') else ''

    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(page['title'])} — {esc(archive_title)}</title>
<link rel="stylesheet" href="../style.css">
</head>
<body>
<header class="top">
  <a class="brand" href="../index.html">
    <span class="moon">☾</span>
    <span><b>{esc(archive_title)}</b><small>← Back to Archive Index</small></span>
  </a>
  <div style="margin-left:auto;display:flex;gap:8px;align-items:center">
    {tags_html}
    <button class="tbtn" id="themeBtn" type="button" title="Toggle Dark/Light">◐</button>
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
<footer class="foot">
  <span>Offline Archive · Built with Luna</span>
  <span><a href="../index.html">← Back to Index</a></span>
</footer>
<script>
const st=localStorage.getItem('luna_reader_theme')||'dark';
document.documentElement.setAttribute('data-theme',st);
document.getElementById('themeBtn').onclick=()=>{{
  const n=document.documentElement.getAttribute('data-theme')==='dark'?'light':'dark';
  document.documentElement.setAttribute('data-theme',n);
  localStorage.setItem('luna_reader_theme',n);
}};
</script>
</body>
</html>"""


def _collect_inputs(folder_path=None, uploaded_files=None):
    """Collect (name, raw_bytes, folder_category, source_dir) from a local directory and/or picked/uploaded files."""
    items = []
    seen_paths = set()
    if folder_path and os.path.isdir(folder_path):
        base = os.path.abspath(folder_path)
        for root, dirs, fnames in os.walk(base):
            dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
            for fn in sorted(fnames):
                ext = os.path.splitext(fn.lower())[1]
                if ext not in ALLOWED_EXTS:
                    continue
                full = os.path.join(root, fn)
                pkey = os.path.normcase(os.path.abspath(full))
                if pkey in seen_paths:
                    continue
                seen_paths.add(pkey)
                rel_dir = os.path.relpath(root, base)
                cat = '' if rel_dir == '.' else rel_dir.split(os.sep)[0].replace('_', ' ').title()
                with open(full, 'rb') as fh:
                    items.append((fn, fh.read(), cat, root))
    for uf in (uploaded_files or []):
        if not isinstance(uf, dict):
            continue
        p = (uf.get('path') or '').strip()
        name = os.path.basename(uf.get('name') or p or 'page.html')
        ext = os.path.splitext(name.lower())[1]
        if ext not in ALLOWED_EXTS:
            continue
        if p and os.path.isfile(p):
            pkey = os.path.normcase(os.path.abspath(p))
            if pkey in seen_paths:
                continue
            seen_paths.add(pkey)
            with open(p, 'rb') as fh:
                raw = fh.read()
            items.append((name, raw, uf.get('category') or '', os.path.dirname(os.path.abspath(p))))
        elif uf.get('content_b64'):
            raw = base64.b64decode(uf['content_b64'])
            items.append((name, raw, uf.get('category') or '', None))
        else:
            raw = (uf.get('content') or '').encode('utf-8')
            items.append((name, raw, uf.get('category') or '', None))
    return items


def run_stitcher(slug, title, folder_path=None, uploaded_files=None,
                 reader_mode=True, auto_link=True, use_ai=False, ai_cfg=None,
                 language='eng', description='', enable_ftindex=True,
                 log=print, progress_cb=None, stop_event=None,
                 cleanup_workspace=False):
    """Execute Method 1 end-to-end: Parse -> Clean -> Cross-Link -> Optional AI -> Wiki Reader -> ZIM."""
    slug = slugify(slug or title or 'stitched_wiki')
    ws = os.path.join(WORKSPACES, slug)
    input_paths = [folder_path] + [
        uf.get('path') for uf in (uploaded_files or []) if isinstance(uf, dict) and uf.get('path')
    ]
    ensure_inputs_outside_workspace(ws, input_paths)
    if os.path.isdir(ws):
        shutil.rmtree(ws)
    art_dir = os.path.join(ws, 'articles')
    assets_dir = os.path.join(ws, 'assets')
    os.makedirs(art_dir, exist_ok=True)
    os.makedirs(assets_dir, exist_ok=True)

    inputs = _collect_inputs(folder_path, uploaded_files)
    if not inputs:
        raise RuntimeError('No .html, .htm, .md, or .txt files provided to stitch.')

    log(f'Method 1 (HTML Stitcher): processing {len(inputs)} file(s)…')
    pages = []
    used_slugs = set()
    total_imgs = 0

    for idx, (fname, raw, folder_cat, src_dir) in enumerate(inputs, 1):
        if stop_event and stop_event.is_set():
            raise JobCancelled('Cancelled')
        parsed = parse_document(raw, fname, assets_dir, reader_mode=reader_mode, rel_asset_prefix='../assets/', source_dir=src_dir)
        base_slug = slugify(parsed['title'] or os.path.splitext(fname)[0], 56)
        pslug = base_slug
        n = 2
        while pslug in used_slugs:
            pslug = f'{base_slug}_{n}'
            n += 1
        used_slugs.add(pslug)
        total_imgs += parsed['images_saved']

        pages.append({
            'slug': pslug,
            'source_name': fname,
            'title': parsed['title'],
            'body_html': parsed['body_html'],
            'original_html': parsed['original_html'],
            'headings': parsed['headings'],
            'excerpt': parsed['excerpt'],
            'plain_text': parsed['plain_text'],
            'orig_url': parsed['orig_url'],
            'categories': [folder_cat] if folder_cat else [],
            'summary': '',
            'related': [],
            'backlinks': [],
        })
        if progress_cb:
            progress_cb('parsing', round(40.0 * idx / len(inputs), 1), f'Parsed {idx}/{len(inputs)}: {parsed["title"][:40]}')

    log(f'Parsed {len(pages)} pages · extracted {total_imgs} embedded image(s)')

    # Optional AI Organization + Semantic Linking
    categories = []
    for p in pages:
        for c in p['categories']:
            if c and c not in categories:
                categories.append(c)

    if use_ai:
        if progress_cb:
            progress_cb('ai', 50.0, 'AI organizing categories, summaries & cross-links…')
        try:
            ai_res = ai_stitch_and_organize(
                [{'slug': p['slug'], 'title': p['title'], 'excerpt': p['excerpt'],
                  'headings': [h['text'] if isinstance(h, dict) else str(h) for h in p['headings']]} for p in pages],
                ai_cfg=ai_cfg, mode='wiki', log=log,
            )
            for c in ai_res.get('categories') or []:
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
            log(f'✨ AI organized {len(pmap)} pages into {len(categories)} categories')
        except Exception as e:
            log(f'[WARN] AI organize skipped: {e}')

    # Algorithmic Cross-Linker (URL rewrite, title mention auto-link, backlinks & related)
    if progress_cb:
        progress_cb('linking', 65.0, 'Stitching cross-links & backlinks…')
    crosslink_pages(pages, auto_link_mentions=auto_link)
    log('Algorithmic cross-linking & backlink graph complete')

    # Render standalone HTML pages into ws/articles/
    page_map = {p['slug']: p for p in pages}
    for p in pages:
        dst = os.path.join(art_dir, p['slug'] + '.html')
        if (not reader_mode) and p.get('original_html'):
            content = p['original_html']
        else:
            content = render_wiki_article_html(p, page_map, title or slug)
        with open(dst, 'w', encoding='utf-8') as fh:
            fh.write(content)

    # Copy Wiki Reader template + write data.js
    tdir = os.path.join(TEMPLATES_DIR, 'wiki_reader')
    for f in ('index.html', 'style.css', 'app.js'):
        shutil.copy(os.path.join(tdir, f), os.path.join(ws, f))

    manifest = {
        'title': title or slug,
        'subtitle': f'{len(pages)} stitched pages',
        'categories': categories,
        'pages': [
            {
                'slug': p['slug'],
                'href': f'articles/{p["slug"]}.html',
                'title': p['title'],
                'summary': p['summary'],
                'excerpt': p['excerpt'],
                'categories': p['categories'],
                'headings': [h['text'] if isinstance(h, dict) else str(h) for h in p['headings'][:10]],
                'backlinks_count': len(p['backlinks']),
            }
            for p in pages
        ],
    }
    with open(os.path.join(ws, 'data.js'), 'w', encoding='utf-8') as fh:
        fh.write('window.LUNA_MANIFEST=' + json.dumps(manifest, ensure_ascii=False, separators=(',', ':')) + ';\n')

    # Package ZIM
    zim_path = os.path.join(OUT_DIR, slug + '.zim')
    log(f'Packaging ZIM -> {slug}.zim…')
    res = package_workspace_to_zim(
        ws, zim_path, title=title or slug, name=slug,
        language=language, description=description or f'Stitched offline wiki: {title} ({len(pages)} pages)',
        enable_ftindex=enable_ftindex,
        progress_cb=lambda i, n: progress_cb('zim', round(75.0 + 25.0 * i / max(1, n), 1), f'ZIM {i}/{n}') if progress_cb else None,
        stop_event=stop_event,
    )
    if cleanup_workspace:
        shutil.rmtree(ws, ignore_errors=True)
        log('🧹 Cleaned temporary workspace.')
    res.update({'filename': slug + '.zim', 'pages': len(pages), 'categories': len(categories), 'method': 'm1_html_stitcher'})
    return res

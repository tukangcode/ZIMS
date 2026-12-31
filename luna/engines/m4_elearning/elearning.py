"""
engines/m4_elearning/elearning.py — Method 4: E-Learning, Courses & Documentation -> Offline LMS ZIM.
  4A) SCORM .zip (imsmanifest.xml), IMS Common Cartridge .imscc, or local Course Folder (HTML/MD/PDF/MP4)
  4B) Polite Open Docs / OpenCourseWare Crawler (MkDocs, Docusaurus, Sphinx, OCW — respects robots.txt)
Renders into templates/lms_course/ with Module/Lesson sidebar tree, offline completion tracking & AI takeaways.
"""
import hashlib
import html as html_mod
import json
import os
import re
import shutil
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from collections import deque

from lxml import etree, html as LH

from core.ai_engine import ai_stitch_and_organize
from core.config import OUT_DIR, TEMPLATES_DIR, WORKSPACES, slugify
from core.crawl_net import CrawlClient, ChallengeError, canonical_url, decode_body, is_challenge
from core.html_cleaner import parse_document
from core.nextjs_extractor import extract_nextjs_info, render_lesson_with_image
from core.zim_builder import DirectSource, JobCancelled, ensure_inputs_outside_workspace, package_workspace_to_zim

LESSON_EXTS = {'.html', '.htm', '.md', '.markdown', '.txt', '.pdf', '.mp4', '.webm'}


def _natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', s or '')]


def _wrap_lesson_html(title, body_html):
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html_mod.escape(title)}</title>
<style>
  body{{margin:0;padding:24px 28px;font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
       color:#1b1f2b;background:#ffffff;max-width:880px}}
  h1,h2,h3{{color:#111522;line-height:1.3}}
  img{{max-width:100%;height:auto;border-radius:6px}}
  pre{{background:#f3f5fa;border:1px solid #dce1ee;border-radius:8px;padding:12px;overflow-x:auto;font-size:13px}}
  code{{font-family:ui-monospace,Consolas,monospace}}
  table{{border-collapse:collapse;width:100%;margin:12px 0}}
  th,td{{border:1px solid #d8dde8;padding:7px 10px;text-align:left}}
</style>
</head>
<body>
{body_html}
</body>
</html>"""


def _parse_scorm_manifest(extract_dir):
    """If imsmanifest.xml exists (SCORM / IMSCC), return ordered [(module, title, rel_file)]."""
    mp = os.path.join(extract_dir, 'imsmanifest.xml')
    if not os.path.exists(mp):
        return None
    try:
        tree = ET.parse(mp)
        root = tree.getroot()
    except Exception:
        return None

    res_map = {}
    for el in root.iter():
        if el.tag.split('}')[-1] == 'resource':
            ident = el.get('identifier')
            href = el.get('href')
            if ident and href:
                res_map[ident] = href

    ordered = []

    def _walk_item(node, mod_name='Course'):
        title = ''
        children_items = []
        for ch in node:
            t = ch.tag.split('}')[-1]
            if t == 'title' and ch.text:
                title = ch.text.strip()
            elif t == 'item':
                children_items.append(ch)
        idref = node.get('identifierref')
        if idref and idref in res_map:
            ordered.append((mod_name, title or os.path.basename(res_map[idref]), res_map[idref]))
        next_mod = title or mod_name
        for ci in children_items:
            _walk_item(ci, next_mod)

    for el in root.iter():
        if el.tag.split('}')[-1] == 'organization':
            for ch in el:
                if ch.tag.split('}')[-1] == 'item':
                    _walk_item(ch, 'Module 1')
            break

    return ordered or None


def _safe_extract_zip(zip_path, dst_dir):
    """Extract ZIP archive safely while blocking Zip-Slip (../ or absolute path traversal)."""
    base = os.path.abspath(dst_dir)
    with zipfile.ZipFile(zip_path, 'r') as zf:
        for member in zf.infolist():
            target = os.path.abspath(os.path.join(base, member.filename))
            if os.path.commonpath([base, target]) != base:
                raise RuntimeError(f'Blocked unsafe archive entry (Zip-Slip): {member.filename}')
        zf.extractall(base)


def build_from_course_source(source_path, slug, title, use_ai=False, ai_cfg=None,
                             language='eng', description='', enable_ftindex=True,
                             log=print, progress_cb=None, stop_event=None,
                             cleanup_workspace=False):
    """Method 4A wrapper: removes staging workspace on cancel/failure."""
    ws_slug = slugify(slug or title or os.path.splitext(os.path.basename(source_path or 'course'))[0])
    ws = os.path.join(WORKSPACES, ws_slug)
    ensure_inputs_outside_workspace(ws, [source_path])
    try:
        return _build_from_course_source_impl(
            source_path, slug, title, use_ai=use_ai, ai_cfg=ai_cfg,
            language=language, description=description, enable_ftindex=enable_ftindex,
            log=log, progress_cb=progress_cb, stop_event=stop_event,
            cleanup_workspace=cleanup_workspace,
        )
    except BaseException:
        shutil.rmtree(ws, ignore_errors=True)
        raise


def _build_from_course_source_impl(source_path, slug, title, use_ai=False, ai_cfg=None,
                             language='eng', description='', enable_ftindex=True,
                             log=print, progress_cb=None, stop_event=None,
                             cleanup_workspace=False):
    """Method 4A: Package SCORM .zip, .imscc, or local Course Folder into Offline LMS ZIM."""
    if not source_path or not os.path.exists(source_path):
        raise RuntimeError(f'Course folder or package not found: {source_path}')

    slug = slugify(slug or title or os.path.splitext(os.path.basename(source_path))[0])
    ws = os.path.join(WORKSPACES, slug)
    ensure_inputs_outside_workspace(ws, [source_path])
    if os.path.isdir(ws):
        shutil.rmtree(ws)
    lessons_dir = os.path.join(ws, 'lessons')
    assets_dir = os.path.join(ws, 'assets')
    os.makedirs(lessons_dir, exist_ok=True)
    os.makedirs(assets_dir, exist_ok=True)

    scan_dir = source_path
    tmp_extract = None
    if os.path.isfile(source_path) and source_path.lower().endswith(('.zip', '.imscc')):
        tmp_extract = os.path.join(ws, '_extract')
        os.makedirs(tmp_extract, exist_ok=True)
        log(f'Method 4A (Course Package): extracting {os.path.basename(source_path)}…')
        _safe_extract_zip(source_path, tmp_extract)
        scan_dir = tmp_extract

    scorm_items = _parse_scorm_manifest(scan_dir)
    raw_entries = []  # (module_name, lesson_title, full_path)

    if scorm_items:
        log(f'Detected SCORM/IMSCC imsmanifest.xml ({len(scorm_items)} curriculum items)')
        for mod, ltitle, rel in scorm_items:
            full = os.path.join(scan_dir, *rel.replace('\\', '/').split('/'))
            if os.path.isfile(full):
                raw_entries.append((mod, ltitle, full))
    else:
        log(f'Scanning course folder structure: {scan_dir}')
        for root, dirs, fnames in os.walk(scan_dir):
            dirs[:] = sorted((d for d in dirs if not d.startswith(('.', '_'))), key=_natural_key)
            rel_dir = os.path.relpath(root, scan_dir)
            mod_name = 'Introduction' if rel_dir == '.' else rel_dir.replace(os.sep, ' / ').replace('_', ' ')
            for fn in sorted(fnames, key=_natural_key):
                ext = os.path.splitext(fn.lower())[1]
                if ext in LESSON_EXTS:
                    ltitle = os.path.splitext(fn)[0].replace('_', ' ').replace('-', ' ').strip()
                    raw_entries.append((mod_name, ltitle, os.path.join(root, fn)))

    if not raw_entries:
        raise RuntimeError('No lessons (.html, .md, .pdf, .mp4, .txt) found in course source.')

    lessons = []
    direct_files = {}
    used_slugs = set()
    for idx, (mod_name, ltitle, full) in enumerate(raw_entries, 1):
        if stop_event and stop_event.is_set():
            raise JobCancelled('Cancelled')
        ext = os.path.splitext(full.lower())[1]
        s0 = slugify(f'{idx:02d}_{ltitle}', 56)
        lslug = s0
        n = 2
        while lslug in used_slugs:
            lslug = f'{s0}_{n}'
            n += 1
        used_slugs.add(lslug)

        excerpt = ''
        if ext in ('.mp4', '.webm'):
            dst_name = lslug + ext
            if os.path.getsize(full) > 0:
                direct_files[f'lessons/{dst_name}'] = DirectSource(full)
            else:
                shutil.copy2(full, os.path.join(lessons_dir, dst_name))
            kind = 'video'
            href = f'lessons/{dst_name}'
        elif ext == '.pdf':
            dst_name = lslug + '.pdf'
            if os.path.getsize(full) > 0:
                direct_files[f'lessons/{dst_name}'] = DirectSource(full)
            else:
                shutil.copy2(full, os.path.join(lessons_dir, dst_name))
            kind = 'pdf'
            href = f'lessons/{dst_name}'
        else:
            with open(full, 'rb') as fh:
                raw = fh.read()
            parsed = parse_document(
                raw, os.path.basename(full), assets_dir,
                reader_mode=True, rel_asset_prefix='../assets/', source_dir=os.path.dirname(full),
            )
            ltitle = parsed['title'] or ltitle
            excerpt = parsed['excerpt']
            dst_name = lslug + '.html'
            with open(os.path.join(lessons_dir, dst_name), 'w', encoding='utf-8') as fh:
                fh.write(_wrap_lesson_html(ltitle, parsed['body_html']))
            kind = 'html'
            href = f'lessons/{dst_name}'

        lessons.append({
            'slug': lslug,
            'module': mod_name,
            'title': ltitle,
            'kind': kind,
            'href': href,
            'summary': '',
            'excerpt': excerpt,
        })
        if progress_cb:
            progress_cb('lessons', round(55.0 * idx / len(raw_entries), 1), f'Lesson {idx}/{len(raw_entries)}: {ltitle[:38]}')

    try:
        return _finalize_lms_zim(
            ws, slug, title or slug, lessons, use_ai, ai_cfg, language, description,
            enable_ftindex, 'm4_elearning_package', log, progress_cb, stop_event,
            direct_files=direct_files, cleanup_workspace=cleanup_workspace,
        )
    finally:
        if tmp_extract and os.path.isdir(tmp_extract):
            shutil.rmtree(tmp_extract, ignore_errors=True)


def build_from_docs_url(start_url, slug, title, max_pages=40, use_ai=False, ai_cfg=None,
                        language='eng', description='', enable_ftindex=True,
                        log=print, progress_cb=None, stop_event=None, challenge_handler=None,
                        cleanup_workspace=False):
    """Method 4B wrapper: removes staging workspace on cancel/failure, preserves finished ZIM."""
    ws_slug = slugify(slug or title or (urllib.parse.urlparse(start_url or '').hostname or 'course'))
    ws = os.path.join(WORKSPACES, ws_slug)
    try:
        return _build_from_docs_url_impl(
            start_url, slug, title, max_pages=max_pages, use_ai=use_ai, ai_cfg=ai_cfg,
            language=language, description=description, enable_ftindex=enable_ftindex,
            log=log, progress_cb=progress_cb, stop_event=stop_event, challenge_handler=challenge_handler,
            cleanup_workspace=cleanup_workspace,
        )
    except BaseException:
        shutil.rmtree(ws, ignore_errors=True)
        raise


def _build_from_docs_url_impl(start_url, slug, title, max_pages=40, use_ai=False, ai_cfg=None,
                        language='eng', description='', enable_ftindex=True,
                        log=print, progress_cb=None, stop_event=None, challenge_handler=None,
                        cleanup_workspace=False):
    """Method 4B: Politely archive open documentation / OpenCourseWare prefix into Offline LMS ZIM."""
    start_url = (start_url or '').strip()
    if not start_url.startswith(('http://', 'https://')):
        raise ValueError('Docs / Course URL must start with http:// or https://')

    pu = urllib.parse.urlparse(start_url)
    host = pu.hostname
    base_prefix = f'{pu.scheme}://{pu.netloc}' + (pu.path.rstrip('/') if pu.path.count('/') > 1 else '')

    client = CrawlClient(stop_event=stop_event, log=log, challenge_handler=challenge_handler)
    ccfg = client.cfg
    delay = client.delay
    timeout = client.timeout
    slug = slugify(slug or title or host)
    ws = os.path.join(WORKSPACES, slug)
    if os.path.isdir(ws):
        shutil.rmtree(ws)
    lessons_dir = os.path.join(ws, 'lessons')
    assets_dir = os.path.join(ws, 'assets')
    os.makedirs(lessons_dir, exist_ok=True)
    os.makedirs(assets_dir, exist_ok=True)

    max_pages = max(1, min(2000, int(max_pages or 40)))
    seed_url = canonical_url(start_url)
    q = deque([seed_url])
    queued = {seed_url}
    visited = set()
    lessons = []
    used_slugs = set()
    img_cache = {}
    url_to_lesson_file = {}
    first_page = True

    log(f'Method 4B (Open Docs / OCW): crawling {start_url} (prefix={base_prefix}, max={max_pages})')

    while q and len(lessons) < max_pages:
        if stop_event and stop_event.is_set():
            raise JobCancelled('Cancelled')
        url = q.popleft()
        if url in visited:
            continue
        visited.add(url)

        try:
            fres = client.fetch(url, timeout=timeout, max_bytes=10 * 1024 * 1024)
            final_url = canonical_url(fres.final_url or url)
            ct = fres.content_type or ''
            raw = fres.body
            raw_text = fres.text or decode_body(raw, ct, fres.headers)
        except ChallengeError as e:
            if not lessons:
                raise RuntimeError(
                    f'Anti-bot wall on {url} ({e.hint}) — Resolve access with the site operator or import an authorized WARC capture.'
                ) from e
            log(f'[WARN] {e} — stopping crawl; packaging the {len(lessons)} lesson(s) already saved.')
            break
        except urllib.error.HTTPError as e:
            if e.code == 429 or (e.code == 403 and not lessons):
                if not lessons:
                    raise RuntimeError(
                        f'HTTP {e.code} on {url} — the site refused the crawl. Check permissions or try again later.'
                    ) from e
                log(f'[WARN] HTTP {e.code} on {url} — rate limited; packaging the {len(lessons)} lesson(s) already saved.')
                break
            log(f'[WARN] HTTP {e.code}: {url} — skipping this URL')
            continue
        except JobCancelled:
            raise
        except Exception:
            continue

        visited.add(final_url)
        if 'html' not in ct.lower():
            continue
        if is_challenge(200, fres.headers, raw_text):
            log(f'[WARN] CAPTCHA/anti-bot detected at {url} — stopping politely and packaging fetched lessons.')
            break

        if first_page:
            first_page = False
            if final_url.split('#')[0] != url.split('#')[0]:
                fpu = urllib.parse.urlparse(final_url)
                host = fpu.hostname
                base_prefix = f'{fpu.scheme}://{fpu.netloc}' + (fpu.path.rstrip('/') if fpu.path.count('/') > 1 else '')
                log(f'Redirected -> {final_url} (updated prefix={base_prefix})')

            nx = extract_nextjs_info(raw_text)
            if nx.get('course_modules'):
                mods = nx['course_modules']
                total_emb = sum(len(m['lessons']) for m in mods)
                log(f'✨ Detected Next.js embedded curriculum: {len(mods)} modules, {total_emb} lessons!')
                img_cache = {}
                cap = max(max_pages, 500)
                idx_emb = 0
                for mod in mods:
                    mod_name = mod['module']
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
                            except JobCancelled:
                                raise
                            except Exception:
                                img_cache[abs_img] = ''
                        mod_img_rel = img_cache.get(abs_img, '')

                    for l_pos, l in enumerate(mod['lessons']):
                        if stop_event and stop_event.is_set():
                            raise JobCancelled('Cancelled')
                        if idx_emb >= cap:
                            break
                        idx_emb += 1
                        s0 = slugify(f'{idx_emb:03d}_{l["slug"]}', 56)
                        lslug = s0
                        n = 2
                        while lslug in used_slugs:
                            lslug = f'{s0}_{n}'
                            n += 1
                        used_slugs.add(lslug)
                        frag = render_lesson_with_image(l, img_rel=(mod_img_rel if l_pos == 0 else ''))
                        dst_name = lslug + '.html'
                        with open(os.path.join(lessons_dir, dst_name), 'w', encoding='utf-8') as fh:
                            fh.write(_wrap_lesson_html(l['title'], frag))
                        lessons.append({
                            'slug': lslug,
                            'module': mod_name,
                            'title': l['title'],
                            'kind': 'html',
                            'href': f'lessons/{dst_name}',
                            'summary': '',
                            'excerpt': l.get('excerpt', ''),
                        })
                        if progress_cb and (idx_emb % 15 == 0 or idx_emb == total_emb):
                            progress_cb('lessons', round(55.0 * idx_emb / max(1, min(total_emb, cap)), 1),
                                        f'Extracted {idx_emb}/{min(total_emb, cap)} lessons')
                    if idx_emb >= cap:
                        break
                return _finalize_lms_zim(ws, slug, title or host, lessons, use_ai, ai_cfg, language, description,
                                         enable_ftindex, 'm4_elearning_nextjs', log, progress_cb, stop_event)

            if nx.get('hrefs'):
                for hv in nx['hrefs']:
                    nu = canonical_url(urllib.parse.urljoin(final_url, hv))
                    if urllib.parse.urlparse(nu).hostname == host and nu.startswith(base_prefix) \
                            and nu not in visited and nu not in queued:
                        queued.add(nu)
                        q.append(nu)

        parsed = parse_document(raw, os.path.basename(urllib.parse.urlparse(final_url).path) or 'lesson.html',
                                assets_dir, reader_mode=True, rel_asset_prefix='../assets/')

        # Download & localize external/relative images inside docs lesson so offline ZIM has zero broken images!
        body_html = parsed['body_html']
        try:
            ldoc = LH.fromstring(f'<div class="luna-ldoc">{body_html}</div>')
            for img in ldoc.xpath('.//img[@src or @data-src]'):
                src = (img.get('src') or img.get('data-src') or '').strip()
                if not src or src.startswith(('data:', '../assets/', '#')):
                    continue
                abs_img = urllib.parse.urljoin(final_url, src).split('#')[0]
                if not abs_img.startswith(('http://', 'https://')):
                    continue
                if abs_img not in img_cache:
                    try:
                        ir = client.fetch(abs_img, timeout=10, max_bytes=6 * 1024 * 1024,
                                          referer=final_url, asset=True)
                        idata = ir.body
                        iext = os.path.splitext(urllib.parse.urlparse(abs_img).path)[1].lower()
                        if iext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.avif'):
                            iext = '.png'
                        iname = f'doc_{hashlib.sha1(abs_img.encode()).hexdigest()[:14]}{iext}'
                        with open(os.path.join(assets_dir, iname), 'wb') as ifh:
                            ifh.write(idata)
                        img_cache[abs_img] = '../assets/' + iname
                    except JobCancelled:
                        raise
                    except Exception:
                        img_cache[abs_img] = None
                if img_cache[abs_img]:
                    img.set('src', img_cache[abs_img])
                    img.attrib.pop('srcset', None)
                    img.attrib.pop('data-src', None)
            body_html = ''.join(etree.tostring(c, encoding='unicode', method='html') for c in ldoc)
        except JobCancelled:
            raise
        except Exception:
            pass

        rel_segs = [s for s in urllib.parse.urlparse(final_url).path.strip('/').split('/') if s]
        mod_name = rel_segs[-2].replace('-', ' ').replace('_', ' ').title() if len(rel_segs) >= 2 else 'Overview'
        s0 = slugify(f'{len(lessons) + 1:02d}_{parsed["title"]}', 56)
        lslug = s0
        n = 2
        while lslug in used_slugs:
            lslug = f'{s0}_{n}'
            n += 1
        used_slugs.add(lslug)

        dst_name = lslug + '.html'
        for key in (final_url, final_url.rstrip('/'), canonical_url(final_url), canonical_url(final_url).rstrip('/'),
                    url, url.rstrip('/'), canonical_url(url)):
            url_to_lesson_file[key] = dst_name

        lessons.append({
            'slug': lslug,
            'module': mod_name,
            'title': parsed['title'],
            'kind': 'html',
            'href': f'lessons/{dst_name}',
            'dst_name': dst_name,
            'source_url': final_url,
            'body_html': body_html,
            'summary': '',
            'excerpt': parsed['excerpt'],
        })
        log(f'✓ [{len(lessons)}/{max_pages}] {mod_name} → {parsed["title"][:48]}')
        if progress_cb:
            progress_cb('crawling', round(55.0 * len(lessons) / max_pages, 1), f'Lesson {len(lessons)}/{max_pages}')

        # Discover same-prefix links (prefers sidebar/nav links first!)
        try:
            doc = LH.fromstring(raw_text)
            for a in doc.xpath('//nav//a[@href] | //aside//a[@href] | //a[@href]'):
                hv = (a.get('href') or '').strip()
                if not hv or hv.startswith(('#', 'mailto:', 'javascript:')):
                    continue
                nu = canonical_url(urllib.parse.urljoin(final_url, hv))
                if urllib.parse.urlparse(nu).hostname == host and nu.startswith(base_prefix) \
                        and nu not in visited and nu not in queued:
                    if not re.search(r'\.(zip|png|jpg|jpeg|gif|svg|css|js|mp4)$', nu, re.I):
                        queued.add(nu)
                        q.append(nu)
        except JobCancelled:
            raise
        except Exception:
            pass

        if delay > 0 and q and len(lessons) < max_pages:
            client.sleep(delay)

    if not lessons:
        raise RuntimeError('No lessons could be archived from this URL.')

    # Rewrite internal <a href> links between archived docs lessons so clicking links works 100% offline!
    for l in lessons:
        bhtml = l.get('body_html', '')
        surl = l.get('source_url', '')
        try:
            ldoc = LH.fromstring(f'<div class="luna-ldoc">{bhtml}</div>')
            for a in ldoc.xpath('.//a[@href]'):
                hv = (a.get('href') or '').strip()
                if not hv or hv.startswith(('#', 'mailto:', 'javascript:')):
                    continue
                absu = urllib.parse.urljoin(surl, hv)
                base_u, _, frag = absu.partition('#')
                mapped = (url_to_lesson_file.get(base_u) or url_to_lesson_file.get(base_u.rstrip('/'))
                          or url_to_lesson_file.get(canonical_url(base_u))
                          or url_to_lesson_file.get(canonical_url(base_u).rstrip('/')))
                if mapped:
                    a.set('href', mapped + (f'#{frag}' if frag else ''))
            bhtml = ''.join(etree.tostring(c, encoding='unicode', method='html') for c in ldoc)
        except JobCancelled:
            raise
        except Exception:
            pass
        with open(os.path.join(lessons_dir, l['dst_name']), 'w', encoding='utf-8') as fh:
            fh.write(_wrap_lesson_html(l['title'], bhtml))

    return _finalize_lms_zim(ws, slug, title or host, lessons, use_ai, ai_cfg, language, description,
                             enable_ftindex, 'm4_elearning_docs', log, progress_cb, stop_event,
                             cleanup_workspace=cleanup_workspace)


def _finalize_lms_zim(ws, slug, title, lessons, use_ai, ai_cfg, language, description,
                      enable_ftindex, method_tag, log, progress_cb, stop_event,
                      direct_files=None, cleanup_workspace=False):
    if use_ai:
        if progress_cb:
            progress_cb('ai', 65.0, 'AI generating study takeaways & module organization…')
        try:
            ai_res = ai_stitch_and_organize(
                [{'slug': l['slug'], 'title': l['title'], 'excerpt': l.get('excerpt', ''), 'headings': []} for l in lessons],
                ai_cfg=ai_cfg, mode='lms', log=log,
            )
            pmap = ai_res.get('pages') or {}
            for l in lessons:
                info = pmap.get(l['slug'])
                if not info:
                    continue
                if info.get('summary'):
                    l['summary'] = info['summary']
                if info.get('categories') and l['module'] in ('Introduction', 'Overview', 'General'):
                    l['module'] = info['categories'][0]
            log(f'✨ AI generated study takeaways for {len(pmap)} lessons')
        except Exception as e:
            log(f'[WARN] AI study pass skipped: {e}')

    tdir = os.path.join(TEMPLATES_DIR, 'lms_course')
    for f in ('index.html', 'style.css', 'app.js'):
        shutil.copy(os.path.join(tdir, f), os.path.join(ws, f))

    manifest = {
        'slug': slug,
        'title': title,
        'subtitle': f'{len(lessons)} offline lessons',
        'description': description or f'{title} — {len(lessons)} structured offline lessons.',
        'lessons': [
            {
                'slug': l['slug'], 'module': l['module'], 'title': l['title'],
                'kind': l['kind'], 'href': l['href'], 'summary': l['summary'],
            }
            for l in lessons
        ],
    }
    with open(os.path.join(ws, 'data.js'), 'w', encoding='utf-8') as fh:
        fh.write('window.LUNA_MANIFEST=' + json.dumps(manifest, ensure_ascii=False, separators=(',', ':')) + ';\n')

    zim_path = os.path.join(OUT_DIR, slug + '.zim')
    direct_files = dict(direct_files or {})
    direct_bytes = sum(s.size for s in direct_files.values())
    if direct_files:
        log(f'Direct packing: {len(direct_files)} lesson file(s) ({direct_bytes / 1048576:.1f} MiB) without workspace copy.')
    log(f'Packaging Offline LMS ZIM -> {slug}.zim…')
    res = package_workspace_to_zim(
        ws, zim_path, title=title, name=slug,
        language=language, description=description or f'Offline course: {title} ({len(lessons)} lessons)',
        enable_ftindex=enable_ftindex,
        progress_cb=lambda i, n: progress_cb('zim', round(75.0 + 25.0 * i / max(1, n), 1), f'ZIM {i}/{n}') if progress_cb else None,
        stop_event=stop_event,
        direct_files=direct_files,
    )
    if cleanup_workspace:
        shutil.rmtree(ws, ignore_errors=True)
        log('🧹 Cleaned temporary workspace.')
    res.update({
        'filename': slug + '.zim', 'lessons': len(lessons), 'method': method_tag,
        'direct_files': len(direct_files), 'direct_bytes': direct_bytes,
    })
    return res

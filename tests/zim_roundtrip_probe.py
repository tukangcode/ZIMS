"""Phase 0 characterization. Run as a standalone process on synthetic data only.

No external inputs or JS evaluation. Assertions describe this revision's
output, including losses. Review them when an archive format intentionally changes.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from libzim.reader import Archive
from pypdf import PdfWriter

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://example.invalid/guide/?edition=1'
HTML = b'<html><head><title>Guide</title></head><body><main><h1>Guide</h1><p>Offline lesson.</p></main></body></html>'
VIDEO = 'abcdefghijk'
AUDIO = 'loc_0123456789'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def make_media(src):
    for name, signal, codec in [
        (VIDEO + '.mp4', 'testsrc2=size=160x120:rate=10', 'libx264'),
        (AUDIO + '.m4a', 'sine=frequency=440', 'aac'),
    ]:
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', signal,
                        '-t', '1', '-c', codec, str(src / name)], check=True)


def add_extras(ws, key):
    (ws / 'meta' / (key + '.json')).write_text(json.dumps(
        dict(duration=1, view_count=42, description='Details', upload_date='20250101')))
    (ws / 'subs' / (key + '.id-orig.vtt')).write_text(
        'WEBVTT\n\n00:00:00.000 --> 00:00:00.900\nSelamat pagi\n')
    (ws / 'meta' / (key + '.comments.json')).write_text('[{"author":"A","text":"Hi"}]')


def build_lilith(src, out):
    from lilith import pipeline as p

    specs = [dict(id=VIDEO, title='Demo', tags=['Tech'], url=URL),
             dict(id=AUDIO, title='Tone', local_path=str(src / (AUDIO + '.m4a')))]
    for template in ('youtube', 'classic', 'minimal'):
        ws = Path(p.prepare_workspace(template, template))
        for file in src.iterdir():
            shutil.copy(file, ws / 'videos')
        (ws / 'videos' / 'stale.mp4').write_bytes(b'x' * 2000)
        add_extras(ws, VIDEO)
        p.save_workspace_plan(ws, 'Demo', 'Channel', specs, ['Unused', 'Tech'], template_id=template)
        for extras in ([True, False] if template == 'youtube' else [True]):
            name = template if extras else 'basic'
            opts = dict(subs_enabled=extras, comments_enabled=extras, metadata_enabled=extras)
            p.build_manifest(ws, 'Demo', template_id=template, options=opts)
            p.build_zim(str(out / (name + '.zim')), ws, 'Demo', name,
                        project_settings=dict(preset='custom', crf=31, maxh=480, audio='96k'))


def build_luna(src):
    from engines.m1_html_stitcher.stitcher import run_stitcher
    from engines.m2_warc_mirror import warc_mirror as web
    from engines.m3_mediawiki.mediawiki import build_from_xml_dump
    from engines.m4_elearning.elearning import build_from_course_source
    from engines.m5_documents.documents import build_documents_library

    def quiet(message):
        pass

    course = src / 'course'
    course.mkdir()
    (course / 'input.html').write_bytes(HTML)
    run_stitcher('stitch', 'Guide', folder_path=str(course), log=quiet)
    run_stitcher('layout', 'Guide', folder_path=str(course), reader_mode=False, log=quiet)

    warc = str(src / 'input.warc.gz')
    web._write_warcinfo(warc)
    web._write_warc_response(warc, URL, 200, 'text/html', HTML)
    web._write_warc_response(warc, 'https://example.invalid/a.css', 200, 'text/css', b'p{color:red}')
    web.build_from_warc(warc, 'mirror', 'Guide', start_page_mode='homepage', start_url=URL, log=quiet)
    web.build_from_warc(warc, 'clean', 'Guide', clean_content=True, log=quiet)
    modules = [dict(module='Unit', lessons=[dict(slug='guide', title='Guide', content_html='<p>Hi</p>')])]
    web._build_nextjs_wiki_from_modules(modules, URL, 'nextjs', 'Guide', client=None, log=quiet)

    xml = src / 'dump.xml'
    xml.write_text('<mediawiki><page><title>Guide</title><ns>0</ns><revision><text>Offline lesson.'
                   '</text></revision></page></mediawiki>')
    build_from_xml_dump(str(xml), 'wiki', 'Guide', log=quiet)

    docs = src / 'docs'
    docs.mkdir()
    pdf = docs / 'guide.pdf'
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(str(pdf))
    shutil.copy(pdf, course)
    shutil.copy(src / (VIDEO + '.mp4'), course)
    build_from_course_source(str(course), 'course', 'Guide', log=quiet)
    # M5 fails before writing data.js on Markdown headings at this revision.
    (docs / 'notes.md').write_text('Offline **lesson**.')
    with zipfile.ZipFile(docs / 'book.epub', 'w') as z:
        z.writestr('book.opf', '<package><manifest><item id="a" href="a.xhtml" '
                   'media-type="application/xhtml+xml"/></manifest>'
                   '<spine><itemref idref="a"/></spine></package>')
        z.writestr('a.xhtml', HTML)
    build_documents_library('docs', 'Guide', folder_path=str(docs), thumbnails=False,
                            enable_ftindex=False, log=quiet)
    return digest(pdf.read_bytes())


def read_fixture(path):
    """Only called for the tiny ZIMs made here. Never load a user archive into RAM."""
    archive = Archive(str(path))
    assert archive.check() and archive.has_main_entry, path
    from hub.zim_reader import inspect_archive
    report, recovered = inspect_archive(archive, check_links=True)
    expected = {'mirror': 'luna-mirror', 'revised': 'luna-mirror', 'course': 'luna-course',
                'docs': 'luna-documents'}
    if path.stem in ('stitch', 'layout', 'clean', 'nextjs', 'wiki'):
        expected[path.stem] = 'luna-wiki'
    assert report['layout'] == expected.get(path.stem, 'lilith'), report
    assert report['recovery'] == 'catalog', report
    main = archive.main_entry.get_item().path
    entries = {entry.path: entry for entry in archive.iter_by_path()}
    assert {'index.html', 'app.js', 'style.css', 'data.js', main} <= entries.keys()
    assert len(entries) == archive.entry_count
    assert all(not e.is_redirect for e in entries.values())
    assert {'Name', 'Title', 'Date', 'Language', 'Tags'} <= set(archive.metadata_keys)
    assert archive.has_title_index and archive.has_illustration(48)
    assert archive.has_fulltext_index == (path.stem != 'docs')
    print(f'{path.stem:9} {len(entries):2} entries, {archive.article_count} articles, main={main}')
    data = {key: bytes(e.get_item().content) for key, e in entries.items()}
    js = data['data.js'].decode('utf-8').strip()
    prefix = 'window.MANIFEST=' if 'manifest.json' in data else 'window.LUNA_MANIFEST='
    assert js.startswith(prefix) and js.endswith(';')
    manifest = json.loads(js[len(prefix):-1])
    assert recovered == manifest
    if 'manifest.json' in data:
        assert manifest == json.loads(data['manifest.json'])
        assert manifest['count'] == len(manifest['videos'])
        for v in manifest['videos']:
            assert entries[f"v/{v['id']}.html"].title == v['title']
            mime = 'audio/mp4' if v['is_audio'] else 'video/mp4'
            assert entries[v['src']].get_item().mimetype == mime
    else:
        for record in manifest.get('pages', manifest.get('lessons', [])):
            assert record['href'] in data
            for key in ('cover', 'download_href'):
                assert not record.get(key) or record[key] in data
    if path.stem in ('mirror', 'revised'):
        assert main == manifest['pages'][0]['href'] and main.startswith('site/')
    else:
        assert main == 'index.html'
    return manifest, data


def inspect_lilith(out, hashes):
    for name in ('youtube', 'classic', 'minimal', 'basic'):
        m, data = read_fixture(out / (name + '.zim'))
        assert m['template'] == ('youtube' if name == 'basic' else name)
        assert m['count'] == 2 and m['chipOrder'] == ['Tech']
        assert [v['id'] for v in m['videos']] == [VIDEO, AUDIO]
        assert 'categories.json' not in data and 'videos/stale.mp4' not in data
        assert not any(k.startswith(('meta/', 'src/')) for k in data)
        for v in m['videos']:
            assert 'local_path' not in v and 'url' not in v
            assert digest(data[v['src']]) == hashes[v['src'].split('/')[-1]]
            assert f"v/{v['id']}.html" in data
        video, audio = m['videos']
        assert audio['is_audio'] and video['thumb'] in data
        if name == 'basic':
            assert not video['desc'] and not video['subTracks'] and not video.get('commentFile')
            assert not any(k.startswith(('subs/', 'comments/')) for k in data)
        else:
            track, = video['subTracks']
            assert track['file'] == f'subs/{VIDEO}.id-orig.vtt' and track['lang'] == 'id'
            assert b'Selamat pagi' in data[track['file']] and b'Selamat pagi' in data[f'v/{VIDEO}.html']
            assert json.loads(data[video['commentFile']]) == [{'author': 'A', 'text': 'Hi'}]
            assert video['views'] == 42 and video['desc'] == 'Details'


def inspect_luna(out, pdf_hash, hashes):
    shape = None
    for name in ('stitch', 'layout', 'clean', 'nextjs', 'wiki'):
        m, data = read_fixture(out / (name + '.zim'))
        page, = m['pages']
        assert page['href'].startswith('articles/') and 'orig_url' not in page
        assert not any(k.startswith('site/') or k.endswith('.xml') for k in data)
        keys = set(m), set(page)
        if shape is None:
            shape = keys
        assert shape == keys

    m, data = read_fixture(out / 'course.zim')
    lessons = {r['kind']: data[r['href']] for r in m['lessons']}
    assert set(lessons) == {'html', 'pdf', 'video'}
    assert digest(lessons['pdf']) == pdf_hash
    assert digest(lessons['video']) == hashes[VIDEO + '.mp4']
    m, data = read_fixture(out / 'docs.zim')
    books = {r['format']: r for r in m['pages']}
    assert set(books) == {'PDF', 'EPUB', 'MD'} and m['ui_theme'] == 'kindle'
    assert digest(data[books['PDF']['download_href']]) == pdf_hash
    assert books['EPUB']['chapters'] == 1 and not books['EPUB']['download_href']
    assert not any(k.endswith(('.epub', '.md')) for k in data)


def append_trial(out, *, virtual=False):
    """Exercise the real recovery code and build job after dropping the original workspace."""
    from lilith import pipeline as p

    def add_clip(ws, i):
        key = f'clip{i:07d}'
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                        f'testsrc2=size={160 + i * 2}x120:rate=10', '-t', '1', '-c:v', 'libx264',
                        str(ws / 'videos' / (key + '.mp4'))], check=True)
        return dict(id=key, title=f'Clip {i}', tags=['Demo'], duration=1)

    original = out / ('linked.zim' if virtual else 'ten.zim')
    ws = Path(p.prepare_workspace('ten'))
    clips = [add_clip(ws, i) for i in range(10)]
    add_extras(ws, clips[0]['id'])
    options = dict(subs_enabled=True, comments_enabled=True, metadata_enabled=True)
    p.build_manifest(ws, 'Series', 'Channel', clips, options=options)
    p.build_zim(str(original), ws, 'Series', 'series')
    original_hash = digest(original.read_bytes())
    shutil.rmtree(ws)
    del clips

    manifest, old = read_fixture(original)
    assert manifest['count'] == 10
    assert manifest['videos'][0]['commentCount'] == 1 and manifest['videos'][0]['views'] == 42
    from lilith import recovery, server
    from unittest.mock import patch
    result = recovery.restore(original, virtual=virtual)
    new_ws = Path(p.WORKSPACES) / result['slug']
    plan = p.load_workspace_plan(new_ws)
    assert plan and len(plan['videos']) == 10
    if virtual:
        assert not list((new_ws / 'videos').iterdir())
        assert result['linked_bytes'] == sum(v['size'] for v in manifest['videos'])
    with tempfile.TemporaryDirectory() as extra:
        incoming = Path(extra)
        (incoming / 'videos').mkdir()
        for i in (10, 11):
            spec = add_clip(incoming, i)
            spec['local_path'] = str(incoming / 'videos' / (spec['id'] + '.mp4'))
            plan['videos'].append(spec)
        server.JOB.update(server._fresh_job(), state='running')
        with patch.object(p, 'fetch_video', wraps=p.fetch_video) as fetch:
            server._build_job(dict(plan, name=result['slug'], recovered_slug=result['slug']))
            assert [call.args[0] for call in fetch.call_args_list] == ['clip0000010', 'clip0000011']
        assert server.JOB['state'] == 'done', server.JOB
        assert server.JOB['skipped'] == 10
        if virtual:
            from lilith import updates
            (incoming / 'videos' / 'renamed.mp4').write_bytes(old[manifest['videos'][0]['src']])
            preview = updates.scan(original, str(incoming / 'videos'))
            assert preview.report['counts']['new'] == 2 and preview.report['counts']['duplicate'] == 1
            with patch.object(p, 'fetch_video', wraps=p.fetch_video) as fetch:
                published = updates.apply(preview)
                assert fetch.call_count == 2
            edition, assets = read_fixture(Path(published['path']))
            assert edition['count'] == 12 and edition['videos'][:10] == manifest['videos']
            assert all(assets[k] == content for k, content in old.items() if k not in ('data.js', 'manifest.json'))
            assert digest(original.read_bytes()) == original_hash
            assert len({digest(assets[v['src']]) for v in edition['videos']}) == 12
            for v in edition['videos']:
                subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', 'pipe:0', '-f', 'null', '-'],
                               input=assets[v['src']], check=True)
            print('Incremental update kept 10, imported 2, skipped 1 duplicate and decoded all 12.')
    if virtual:
        assert sorted(f.stem for f in (new_ws / 'videos').iterdir()) == ['clip0000010', 'clip0000011']
    updated = out / (result['slug'] + '.zim')
    shutil.rmtree(new_ws)

    result, new = read_fixture(updated)
    assert digest(original.read_bytes()) == original_hash
    from hub import zim_project
    parent = zim_project.read(Archive(str(original)), manifest)
    child = zim_project.read(Archive(str(updated)), result)
    assert child['project_id'] == parent['project_id'] and child['revision'] == 2
    assert child['parent_revision'] == parent['revision_id']
    assert child['items'][:10] == parent['items']
    assert [item['source'] for item in child['items'][10:]] == ['local', 'local']
    assert [item['sha256'] for item in child['items']] == [digest(new[v['src']]) for v in result['videos']]
    assert result['count'] == len(result['videos']) == 12
    assert result['videos'][:10] == manifest['videos']
    assert [v['id'] for v in result['videos']] == [f'clip{i:07d}' for i in range(12)]
    assert len({digest(new[v['src']]) for v in result['videos']}) == 12
    for key, content in old.items():
        if key not in ('data.js', 'manifest.json'):
            assert new[key] == content, key
    for v in result['videos']:
        subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', 'pipe:0', '-f', 'null', '-'],
                       input=new[v['src']], check=True)
    print('Linked' if virtual else 'Copied', '10 + 2: original intact, old payloads unchanged, 12 clips decoded.')


def mirror_trial(out):
    """Edit one known local page after the capture and workspace have gone away."""
    from core.zim_builder import package_workspace_to_zim
    from libzim.search import Query, Searcher

    original = out / 'mirror.zim'
    before = digest(original.read_bytes())
    manifest, old = read_fixture(original)
    page, = manifest['pages']
    main = page['href']
    assert page['orig_url'] == URL and main == 'site/example.invalid/guide/index_5ad0a799.html'
    assert set(old) == {'index.html', 'app.js', 'style.css', 'data.js', main, 'site/example.invalid/a.css'}
    page['excerpt'] = page['excerpt'].replace('Offline lesson.', 'Papaya lesson.')
    changed = old.copy()
    changed[main] = old[main].replace(b'Offline lesson.', b'Papaya lesson.')
    payload = json.dumps(manifest, ensure_ascii=False, separators=(',', ':'))
    changed['data.js'] = f'window.LUNA_MANIFEST={payload};\n'.encode()
    ws = out.parent / 'revision'
    for key, value in changed.items():
        (ws / key).parent.mkdir(parents=True, exist_ok=True)
        (ws / key).write_bytes(value)
    updated = out / 'revised.zim'
    package_workspace_to_zim(str(ws), str(updated), 'Guide', 'mirror', main_path=main,
                             description=Archive(str(original)).get_metadata('Description').decode())
    shutil.rmtree(ws)
    new_manifest, new = read_fixture(updated)
    assert before == digest(original.read_bytes())
    assert new == changed and new_manifest == manifest
    assert b'Papaya lesson.' in new[main] and 'Papaya lesson.' in page['excerpt']
    for path, expected in [(original, []), (updated, [main])]:
        searcher = Searcher(Archive(str(path)))
        search = searcher.search(Query().set_query('papaya'))
        assert [str(r) for r in search.get_results(0, 10)] == expected
    print('Mirror: main path retained, new text found only in the revised index.')


def main():
    if not __debug__:
        raise SystemExit('Run without -O so assertions are enabled.')
    sys.path[:0] = [str(ROOT), str(ROOT / 'luna')]
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(LILITH_DATA_DIR=tmp, LUNA_DATA_DIR=tmp, ZIMS_LOW_MEMORY='1')
        src, out = Path(tmp) / 'input', Path(tmp) / 'out'
        src.mkdir()
        make_media(src)
        hashes = {f.name: digest(f.read_bytes()) for f in src.iterdir()}
        build_lilith(src, out)
        pdf_hash = build_luna(src)
        shutil.rmtree(src)
        shutil.rmtree(Path(tmp) / 'workspace')
        inspect_lilith(out, hashes)
        inspect_luna(out, pdf_hash, hashes)
        append_trial(out)
        append_trial(out, virtual=True)
        mirror_trial(out)
        print('Phase 0 archive checks passed.')


if __name__ == '__main__':
    main()

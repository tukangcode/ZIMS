"""Use the real Library, editor, local media import and build buttons offline."""
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from zim_roundtrip_probe import build_lilith, make_media, read_fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def run(root, browser):
    os.environ['LILITH_DATA_DIR'] = str(root)
    from lilith import pipeline as p, server
    src = root / 'incoming'
    src.mkdir()
    out = Path(p.OUT_DIR)
    make_media(src)
    build_lilith(src, out)
    old = out / 'classic.zim'
    original = old.read_bytes()
    shutil.rmtree(p.WORKSPACES)
    Path(p.WORKSPACES).mkdir()
    (src / 'loc_0123456789.m4a').unlink()

    with ThreadingHTTPServer(('127.0.0.1', 0), server.H) as http, \
            patch.object(p, 'fetch_video', wraps=p.fetch_video) as fetch:
        worker = Thread(target=http.serve_forever, daemon=True)
        worker.start()
        page = browser.new_page(viewport={'width': 1350, 'height': 900})
        page.on('pageerror', lambda exc: print('Browser error', exc))
        page.on('dialog', lambda dialog: dialog.accept())
        page.set_default_timeout(20000)
        # Hold the initial tool check until after a project has restored its settings.
        page.add_init_script('''(() => {
            const fetch = window.fetch.bind(window);
            const ready = new Promise(resolve => { window.finishInfo = resolve; });
            window.fetch = async (...args) => {
                const response = await fetch(...args);
                if (args[0] === '/api/info') await ready;
                return response;
            };
        })()''')
        try:
            page.goto(f'http://127.0.0.1:{http.server_port}/')
            page.locator('[data-tab=library]').click()
            page.locator('[data-recover="classic.zim"]').click()
            page.locator('#view-curate.active').wait_for()
            assert page.locator('#mSlug').input_value() == 'classic_edit'
            assert page.locator('#vidRows .v-title').count() == 2
            assert 'Revision 1' in page.locator('#projectVersion').text_content()
            page.evaluate('window.finishInfo()')
            page.locator('#hLibzim.ok').wait_for(state='attached')
            assert page.locator('#templateCards [data-tpl="classic"]').evaluate("el => el.classList.contains('active')")
            assert page.locator('#encCrf').input_value() == '31'
            assert page.locator('#encMaxh').input_value() == '480'
            assert page.locator('#encAudio').input_value() == '96k'
            assert 'Recovered · local' in page.locator('#vidRows').text_content()
            page.locator('[data-tab=sources]').click()
            page.fill('#localFolderInput', str(src))
            page.click('#btnScanLocalFolder')
            page.locator('#view-curate.active').wait_for()
            assert page.locator('#vidRows .v-title').count() == 3
            page.click('#btnGoBuild')
            page.fill('#mTitle', 'Recovered Offline')
            page.click('#btnBuild')
            page.wait_for_function("document.querySelector('#resultBox').innerText.includes('classic_edit.zim')")
            assert 'Revision 2' in page.locator('#resultBox').inner_text()
            assert fetch.call_count == 1
            assert old.read_bytes() == original
            before, raw = read_fixture(old)
            after, new = read_fixture(out / 'classic_edit.zim')
            assert before['videos'] == after['videos'][:2] and after['count'] == 3
            assert all(new[k] == raw[k] for k in raw if k.startswith(('videos/', 'thumbs/', 'comments/', 'subs/')))
            assert after['title'] == 'Recovered Offline'
            print('Lilith browser verified. Two recovered items, one local import.')
            page.locator('[data-tab=library]').click()
            page.locator('[data-virtual="minimal.zim"]').click()
            page.locator('#view-curate.active').wait_for()
            assert page.locator('#mSlug').input_value() == 'minimal_edit'
            assert 'Linked to minimal.zim' in page.locator('#recoveryHint').text_content()
            linked = Path(p.WORKSPACES) / 'minimal_edit' / 'videos'
            assert not list(linked.iterdir())
            page.click('#btnGoBuild')
            page.fill('#mTitle', 'Linked Offline')
            page.click('#btnRepackage')
            page.wait_for_function("document.querySelector('#resultBox').innerText.includes('minimal_edit.zim')")
            assert not list(linked.iterdir())
            assert fetch.call_count == 1
            before, raw = read_fixture(out / 'minimal.zim')
            after, new = read_fixture(out / 'minimal_edit.zim')
            assert after['title'] == 'Linked Offline' and before['videos'] == after['videos']
            assert all(new[v['src']] == raw[v['src']] for v in before['videos'])
            print('Linked browser repack verified without extracting media.')

            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                            'testsrc2=size=196x120:rate=10', '-t', '1', '-c:v', 'libx264',
                            str(src / 'added.mp4')], check=True)
            page.locator('[data-tab=library]').click()
            page.locator('[data-update="classic.zim"]').click()
            page.fill('#updateSource', str(src))
            page.click('#previewUpdate')
            page.locator('#updatePreview').wait_for()
            counts = page.locator('#updateCounts').text_content()
            assert '1 new' in counts and '1 duplicate' in counts, counts
            assert not page.locator('#replaceChanged').is_visible()
            assert not (out / 'classic_updated.zim').exists()
            page.click('#applyUpdate')
            page.wait_for_function("document.querySelector('#resultBox').innerText.includes('classic_updated.zim')")
            assert fetch.call_count == 2 and old.read_bytes() == original
            before, raw = read_fixture(old)
            after, new = read_fixture(out / 'classic_updated.zim')
            assert before['videos'] == after['videos'][:2] and after['count'] == 3
            assert all(new[k] == raw[k] for k in raw if k.startswith(('videos/', 'thumbs/', 'comments/', 'subs/')))
            print('Library update imported one new clip and skipped the duplicate.')
        except Exception:
            print('Last job', server.JOB)
            raise
        finally:
            page.close()
            http.shutdown()
            worker.join(5)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        chrome = pw.chromium.launch(headless=True, executable_path=shutil.which('google-chrome'))
        try:
            run(Path(folder), chrome)
        finally:
            chrome.close()

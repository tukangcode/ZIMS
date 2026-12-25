"""Recovery uses real ZIMs and no external services or media URLs."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub.zim_reader import inspect_archive, open_archive
from lilith import pipeline as p, recovery, server


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / 'out'
        self.out.mkdir()
        self.work = self.root / 'workspace'
        self.work.mkdir()
        for module, attrs in [
                (p, dict(WORKSPACES=str(self.work), OUT_DIR=str(self.out))),
                (server, dict(OUT_DIR=str(self.out), JOB=server._fresh_job(),
                              STOP_EVENT=threading.Event(), LAST_ZIM={}))]:
            guard = patch.multiple(module, **attrs)
            guard.start()
            self.addCleanup(guard.stop)
        self.path = self.out / 'My Library.zim'
        self.vid = 'g_1234567890'

    def fixture(self, change=None):
        ws = Path(p.prepare_workspace('source', 'minimal'))
        (ws / 'videos' / f'{self.vid}.m4a').write_bytes(b'a' * 4000)
        p.build_manifest(ws, 'Demo', 'Channel', [dict(id=self.vid, tags=['Tech'], duration=7)],
                         ['Tech'], template_id='minimal')
        if change:
            change(ws)
        p.build_zim(str(self.path), ws, 'Demo', 'demo', language='ind',
                    publisher='Studio', creator_name='Creator', description='Hello',
                    embed_project=change is None)
        shutil.rmtree(ws)

    def test_reopen_repackage_and_protect_existing_projects(self):
        self.fixture()
        existing = self.out / 'my_library_edit.zim'
        existing.write_bytes(b'keep')
        (self.work / 'my_library_edit_2').mkdir()
        result = recovery.restore(self.path)
        self.assertEqual(result['slug'], 'my_library_edit_3')
        self.assertEqual(existing.read_bytes(), b'keep')
        self.assertEqual(next(w for w in p.list_workspaces() if w['slug'] == result['slug'])['video_count'], 1)
        plan = p.load_workspace_plan(self.work / result['slug'])
        self.assertEqual(plan['videos'][0]['url'], '')
        self.assertEqual(plan['metadata']['language'], 'ind')
        self.path.unlink()
        plan['videos'][0].update(title='Renamed', tags=['New'])
        with patch.object(p, 'fetch_video') as fetch:
            server._repackage_job(dict(plan, slug=result['slug'], chipOrder=['New']))
            fetch.assert_not_called()
        self.assertEqual(server.JOB['state'], 'done', server.JOB)
        report, catalog = inspect_archive(open_archive(self.out / (result['slug'] + '.zim')))
        self.assertEqual(report['metadata']['Creator'], 'Creator')
        self.assertEqual(report['metadata']['Publisher'], 'Studio')
        self.assertEqual(catalog['template'], 'minimal')
        self.assertEqual(catalog['videos'][0]['title'], 'Renamed')
        self.assertEqual(catalog['chipOrder'], ['New'])

    def test_corrupt_cache_stops_build_without_fetch_or_overwrite(self):
        self.fixture()
        info = recovery.restore(self.path)
        ws = self.work / info['slug']
        plan = p.load_workspace_plan(ws)
        (ws / 'videos' / f'{self.vid}.m4a').write_bytes(b'b' * 4000)
        protected = self.out / (info['slug'] + '.zim')
        protected.write_bytes(b'old')
        with patch.object(p, 'fetch_video') as fetch:
            server._build_job(dict(plan, name=info['slug']))
            fetch.assert_not_called()
        self.assertIn('changed', server.JOB['error'])
        self.assertEqual(protected.read_bytes(), b'old')

    def test_invalid_addition_preserves_plan(self):
        self.fixture()
        info = recovery.restore(self.path)
        ws = self.work / info['slug']
        plan = p.load_workspace_plan(ws)
        payload = dict(plan, name=info['slug'], videos=plan['videos'] + [dict(id='new')])
        with patch.object(p, 'fetch_video', side_effect=RuntimeError('failed')) as fetch:
            server._build_job(payload)
            self.assertEqual(fetch.call_count, 1)
        self.assertEqual(server.JOB['state'], 'error')
        self.assertEqual(p.load_workspace_plan(ws), plan)
        self.assertFalse((self.out / (info['slug'] + '.zim')).exists())

    def test_cancel_and_cleanup(self):
        self.fixture()
        stop = threading.Event()
        with self.assertRaises(p.BuildCancelled):
            recovery.restore(self.path, stop, lambda *args: stop.set())
        self.assertFalse(list(self.work.iterdir()))
        self.assertTrue(self.path.is_file())

    def test_single_copy_and_cli(self):
        self.fixture(lambda ws: (ws / 'data.js').unlink())
        result = subprocess.run([sys.executable, str(ROOT / 'zims.py'), 'recover', str(self.path), '--json'],
                                env=dict(os.environ, LILITH_DATA_DIR=str(self.root)),
                                check=True, capture_output=True, timeout=30)
        ws = Path(json.loads(result.stdout)['workspace'])
        self.assertEqual(ws, self.work / 'my_library_edit')
        self.assertTrue((ws / 'categories.json').is_file())

    def test_conflicting_copies(self):
        self.fixture(lambda ws: (ws / 'data.js').write_text('window.MANIFEST={"title":"wrong"};'))
        with self.assertRaises(ValueError):
            recovery.restore(self.path)
        self.assertFalse(list(self.work.iterdir()))

    def test_reject_unsafe_template(self):
        def change(ws):
            for file in ('data.js', 'manifest.json'):
                path = ws / file
                path.write_bytes(path.read_bytes().replace(b'minimal', b'../../alt'))
        self.fixture(change)
        with self.assertRaises(ValueError):
            recovery.restore(self.path)
        self.assertFalse(list(self.work.iterdir()))

    def test_library_api(self):
        self.fixture()
        with server.ThreadingHTTPServer(('127.0.0.1', 0), server.H) as http, \
                patch.object(server, '_auth_required', return_value=False):
            worker = threading.Thread(target=http.serve_forever, daemon=True)
            worker.start()
            try:
                def call(route, body=None):
                    url = f'http://127.0.0.1:{http.server_port}/api/' + route
                    request = Request(url, data=json.dumps(body).encode() if body else None,
                                      headers={'Content-Type': 'application/json'})
                    with urlopen(request, timeout=5) as response:
                        return json.load(response)

                with self.assertRaises(HTTPError) as exc:
                    call('recover', {'filename': '../My Library.zim'})
                self.assertEqual(exc.exception.code, 400)
                self.assertTrue(call('recover', {'filename': self.path.name})['started'])
                for _ in range(100):
                    job = call('job')
                    if job['state'] != 'running':
                        break
                    time.sleep(0.05)
                self.assertEqual(job['state'], 'done', job)
                project = call('workspaces/' + job['result']['slug'])
                self.assertTrue(project['recovered'] and project['videos'][0]['recovered'])
                self.assertFalse(project['videos'][0]['url'])
                self.assertEqual(project['project']['revision'], 1)
                self.assertNotIn('items', project['project'])
                self.assertEqual(project['videos'][0]['source_kind'], 'unknown')
            finally:
                http.shutdown()
                worker.join(5)


if __name__ == '__main__':
    unittest.main()

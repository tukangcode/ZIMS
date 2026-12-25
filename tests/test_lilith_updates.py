"""Offline incremental updates with real FFmpeg imports and native ZIM metadata."""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub import zim_project
from hub.zim_reader import inspect_archive, open_archive
from lilith import pipeline as p, recovery, server, updates


class Updates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'private-input'
        self.folder.mkdir()
        self.path = self.root / 'demo.zim'
        for module, attrs in [
                (p, dict(WORKSPACES=str(self.root / 'work'), OUT_DIR=str(self.root))),
                (server, dict(OUT_DIR=str(self.root), JOB=server._fresh_job(),
                              STOP_EVENT=threading.Event(), LAST_ZIM={}))]:
            guard = patch.multiple(module, **attrs)
            guard.start()
            self.addCleanup(guard.stop)

    def tone(self, name, hz):
        path = self.folder / (name + '.wav')
        with wave.open(str(path), 'wb') as output:
            output.setparams((1, 2, 16000, 0, 'NONE', ''))
            samples = (int(8000 * math.sin(2 * math.pi * hz * i / 16000)) for i in range(16000))
            output.writeframes(struct.pack('<16000h', *samples))
        return path

    def fixture(self, *, embedded=True, online=False):
        ws = Path(p.prepare_workspace('demo'))
        if online:
            key = 'abcdefghijk'
            specs = [dict(id=key, title='Original', url='https://youtu.be/' + key, tags=['Keep'])]
            (ws / 'videos' / (key + '.m4a')).write_bytes(b'a' * 4096)
        else:
            self.tone('one', 312)
            self.tone('two', 432)
            specs = p.scan_local_media_folder(str(self.folder))['videos']
            for spec in specs:
                p.fetch_video(spec['id'], str(ws), title=spec['title'], local_path=spec['local_path'],
                              audio_only=True, log=lambda _: None)
        self.catalog = p.build_manifest(ws, 'Sound', 'Channel', specs)
        p.build_zim(str(self.path), ws, 'Sound', 'sound', embed_project=embedded,
                    project_videos=specs, project_settings={'preset': 'audio'})
        shutil.rmtree(ws)
        self.original = self.path.read_bytes()

    def scan(self, path=None):
        return updates.scan(path or self.path, str(self.folder))

    def cli(self, *args, code=0):
        r = subprocess.run([sys.executable, str(ROOT / 'zims.py'), 'update', str(self.path),
                            str(self.folder), *args], capture_output=True, timeout=60,
                           env=dict(os.environ, LILITH_DATA_DIR=str(self.root)))
        self.assertEqual(r.returncode, code, (r.stdout, r.stderr))
        return r.stdout

    def test_cli_dry_run_and_same_size_change_after_transcoding(self):
        self.fixture()
        self.assertEqual(self.scan().report['counts']['unchanged'], 2)
        self.tone('one', 358)
        self.tone('new', 680)
        shutil.copy(self.folder / 'two.wav', self.folder / 'copy.wav')
        report = json.loads(self.cli('--json'))
        self.assertEqual(report['counts'], dict(new=1, changed=1, duplicate=1, unchanged=1, title=0, unverified=0))
        self.assertNotIn('private-input', json.dumps(report))
        self.assertEqual(list(self.root.glob('*.zim')), [self.path])
        out = self.root / 'revision.zim'
        self.cli('--apply', '--replace-changed', '-o', str(out), '--expect', report['token'])
        self.assertEqual(self.path.read_bytes(), self.original)
        archive = open_archive(out)
        summary, catalog = inspect_archive(archive, include_project=True)
        self.assertTrue(archive.check())
        self.assertEqual(summary['issue_count'], 0)
        self.assertEqual(summary['project']['revision'], 2)
        self.assertEqual(summary['local_fingerprints'], 3)
        self.assertEqual([v['title'] for v in catalog['videos']], ['one', 'two', 'new'])
        self.assertNotIn(b'private-input', bytes(archive.get_metadata(zim_project.SOURCES)))
        for row in catalog['videos']:
            raw_hash = hashlib.sha256((self.folder / (row['title'] + '.wav')).read_bytes()).hexdigest()
            self.assertEqual(summary['input_hashes'][row['id']], raw_hash)
            media = bytes(archive.get_entry_by_path(row['src']).get_item().content)
            subprocess.run([p.FFMPEG, '-v', 'error', '-xerror', '-i', 'pipe:0', '-f', 'null', '-'],
                           input=media, check=True)
        after = self.scan(out)
        self.assertEqual(after.report['counts']['unchanged'], 3)
        self.assertEqual(after.report['counts']['duplicate'], 1)
        self.assertIsNone(updates.apply(after, replace_changed=True))

    def test_additive_default_retains_missing_and_changed_items(self):
        self.fixture()
        (self.folder / 'two.wav').unlink()
        self.tone('one', 552)
        self.tone('three', 681)
        shutil.copy(self.folder / 'three.wav', self.folder / 'three_copy.wav')
        plan = self.scan()
        with patch.object(p, 'fetch_video', wraps=p.fetch_video) as fetch:
            result = updates.apply(plan)
        self.assertEqual(fetch.call_count, 1)
        before = open_archive(self.path)
        after = open_archive(result['path'])
        self.assertEqual(inspect_archive(after)[1]['videos'][:2], self.catalog['videos'])
        for row in self.catalog['videos']:
            self.assertEqual(bytes(before.get_entry_by_path(row['src']).get_item().content),
                             bytes(after.get_entry_by_path(row['src']).get_item().content))
        self.assertEqual(result['videos'], 3)
        self.assertEqual(self.scan(result['path']).report['counts']['changed'], 1)

    def test_online_listing_keeps_old_media_and_can_update_titles(self):
        self.fixture(online=True)
        listing = dict(videos=[dict(id='abcdefghijk', title='Revised', url='https://youtu.be/abcdefghijk'),
                               dict(id='abcdefghijk', title='Again')])
        with patch.object(p, 'list_videos', return_value=listing), patch.object(p, 'fetch_video') as fetch:
            plan = updates.scan(self.path, '@demo')
            self.assertEqual([r['status'] for r in plan.report['items']], ['title', 'duplicate'])
            self.assertIsNone(updates.apply(plan))
            result = updates.apply(plan, refresh_titles=True)
            fetch.assert_not_called()
        after = open_archive(result['path'])
        report, catalog = inspect_archive(after)
        self.assertFalse(report['issues'])
        self.assertEqual(catalog['videos'][0]['title'], 'Revised')
        self.assertEqual(catalog['videos'][0]['tags'], ['Keep'])
        self.assertEqual(bytes(after.get_entry_by_path('videos/abcdefghijk.m4a').get_item().content), b'a' * 4096)

    def test_online_update_only_requests_the_new_id(self):
        self.fixture(online=True)
        listing = dict(videos=[dict(id='abcdefghijk', title='Original'),
                               dict(id='zyxwvutsrqp', title='Added', url='https://youtu.be/zyxwvutsrqp')])

        def download(key, ws, **opts):
            self.assertEqual(key, 'zyxwvutsrqp')
            self.assertTrue(opts['audio_only'])
            (Path(ws) / 'videos' / (key + '.m4a')).write_bytes(b'b' * 4096)

        with patch.object(p, 'list_videos', return_value=listing), patch.object(p, 'fetch_video', download):
            plan = updates.scan(self.path, '@demo')
            self.assertEqual([r['status'] for r in plan.report['items']], ['unchanged', 'new'])
            result = updates.apply(plan)
        after = open_archive(result['path'])
        report, catalog = inspect_archive(after)
        self.assertEqual(report['issue_count'], 0)
        self.assertEqual([row['title'] for row in catalog['videos']], ['Original', 'Added'])
        self.assertEqual(bytes(after.get_entry_by_path('videos/abcdefghijk.m4a').get_item().content), b'a' * 4096)

    def test_wrong_fingerprint_revision_prevents_publication(self):
        self.fixture()
        self.tone('three', 686)
        plan = self.scan()
        with patch.object(zim_project, 'encode_sources', return_value=zim_project.encode(
                dict(schema=1, revision_id='wrong', sha256={}))):
            with self.assertRaisesRegex(RuntimeError, 'Invalid source revision'):
                updates.apply(plan)
        self.assertEqual(list(self.root.glob('*.zim')), [self.path])
        self.assertFalse(list(self.root.glob('.zims-update-*')))

    def test_local_fingerprints_survive_normal_virtual_recovery(self):
        self.fixture()
        info = recovery.restore(self.path, virtual=True)
        server._repackage_job(dict(slug=info['slug'], title='A second edition'))
        self.assertEqual(server.JOB['state'], 'done', server.JOB)
        self.assertEqual(self.scan(server.JOB['result']['path']).report['counts']['unchanged'], 2)

    def test_legacy_never_treats_a_remux_as_a_proven_change(self):
        self.fixture(embedded=False)
        plan = self.scan()
        self.assertEqual(plan.report['counts']['unverified'], 2)
        self.assertIsNone(updates.apply(plan, replace_changed=True))
        result = updates.apply(plan, replace_unverified=True)
        self.assertEqual(result['revision'], 1)
        self.assertEqual(self.scan(result['path']).report['counts']['unchanged'], 2)

    def test_plan_cannot_be_replayed_after_inputs_change(self):
        self.fixture()
        self.tone('three', 783)
        plan = self.scan()
        self.tone('three', 720)
        with self.assertRaisesRegex(ValueError, 'changed'):
            updates.apply(plan)
        self.cli('--apply', '--expect', plan.report['token'], code=1)
        self.assertEqual(list(self.root.glob('*.zim')), [self.path])

    def test_failed_or_cancelled_update_never_publishes(self):
        self.fixture()
        self.tone('three', 557)
        plan = self.scan()
        with self.assertRaises(ValueError):
            updates.apply(plan, output=self.path)
        with patch.object(p, 'fetch_video', side_effect=RuntimeError('Import failed')):
            with self.assertRaisesRegex(RuntimeError, 'Import failed'):
                updates.apply(plan)
        stop = threading.Event()
        with self.assertRaises(p.BuildCancelled):
            updates.apply(plan, stop=stop, progress=lambda *_: stop.set())
        self.assertFalse(list(self.root.glob('.zims-update-*')))
        self.assertEqual(list(self.root.glob('*.zim')), [self.path])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_stale_browser_preview_is_not_applied(self):
        self.fixture()
        self.tone('three', 273)
        data = dict(source=str(self.folder), token=self.scan().report['token'])
        self.tone('four', 680)
        server._update_job(self.path, data)
        self.assertEqual(server.JOB['state'], 'error')
        self.assertIn('Preview', server.JOB['error'])
        self.assertEqual(list(self.root.glob('*.zim')), [self.path])


if __name__ == '__main__':
    unittest.main()

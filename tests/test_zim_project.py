"""Offline integration tests for Lilith's native ZIM metadata."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from libzim.writer import Creator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub import zim_project as project
from hub.zim_reader import entries, inspect_archive, open_archive
from lilith import pipeline as p, recovery, server
from test_zim_reader import FixtureItem


class Project(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.work = self.root / 'work'
        self.path = self.root / 'source.zim'
        for module, attrs in [
                (p, dict(WORKSPACES=str(self.work), OUT_DIR=str(self.root))),
                (server, dict(OUT_DIR=str(self.root), JOB=server._fresh_job(),
                              STOP_EVENT=threading.Event(), LAST_ZIM={}))]:
            guard = patch.multiple(module, **attrs)
            guard.start()
            self.addCleanup(guard.stop)
        self.ws = Path(p.prepare_workspace('source'))
        self.specs = [
            dict(id='abcdefghijk', url='https://youtu.be/abcdefghijk?token=SECRET'),
            dict(id='loc_1234567890', local_path='/private/SECRET/clip.m4a'),
            dict(id='g_1234567890', url='https://example.invalid/signed?signature=SECRET'),
            dict(id='01234567890'),
        ]
        for i, spec in enumerate(self.specs, 1):
            (self.ws / 'videos' / (spec['id'] + '.m4a')).write_bytes(bytes([i]) * 4096)
        (self.ws / 'videos' / 'stale.m4a').write_bytes(b'OLD' * 1000)
        self.manifest = p.build_manifest(self.ws, 'Offline café', videos_spec=self.specs)
        self.settings = dict(preset='custom', crf='24', maxh=480, speed_mode='compress',
                             ff_preset='medium', proxy='SECRET', ai_key='SECRET',
                             cookies='SECRET', cleanup_mode='now', audio='SECRET', fps=999)

    def build(self, **kwargs):
        return p.build_zim(str(self.path), self.ws, 'Offline café', 'source',
                           project_videos=self.specs, project_settings=self.settings, **kwargs)

    def cli(self):
        return subprocess.run([sys.executable, str(ROOT / 'zims.py'), 'inspect', str(self.path),
                               '--project'], timeout=30, capture_output=True)

    def test_native_metadata_without_sensitive_fields_or_extra_player_entries(self):
        self.build()
        archive = open_archive(self.path)
        item = archive.get_metadata_item(project.KEY)
        self.assertEqual(item.mimetype, 'application/json')
        body = bytes(item.content)
        for private in (b'SECRET', b'https://', b'/private', b'stale', b'cookies', b'cleanup'):
            self.assertNotIn(private, body)
        paths = {entry.path for entry in entries(archive)}
        self.assertTrue(paths.isdisjoint({project.KEY, project.STATE, 'videos/stale.m4a'}))
        obj = json.loads(body)
        self.assertEqual((obj['schema'], obj['layout_version'], obj['engine_version']), (1, 1, p.APP_VERSION))
        self.assertEqual(obj['settings'], dict(preset='custom', crf=24, maxh=480,
                                               speed_mode='compress', ff_preset='medium'))
        self.assertEqual([i['source'] for i in obj['items']], ['youtube', 'local', 'external', 'unknown'])
        for i, record in enumerate(obj['items'], 1):
            self.assertEqual(record['sha256'], hashlib.sha256(bytes([i]) * 4096).hexdigest())
        summary, _ = inspect_archive(archive)
        self.assertEqual(summary['project_status'], 'embedded')
        self.assertNotIn('items', summary['project'])
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), obj)

    def test_restore_without_workspace_and_repackage_keep_identity_and_encoder_defaults(self):
        self.build()
        before = project.load_state(self.ws)
        shutil.rmtree(self.ws)
        restored = recovery.restore(self.path)
        ws = self.work / restored['slug']
        self.assertEqual(project.load_state(ws), before)
        plan = p.load_workspace_plan(ws)
        self.assertTrue(all(not v['url'] and not v['local_path'] for v in plan['videos']))
        plan['videos'] = list(reversed(plan['videos'][:3]))
        plan['videos'][0]['title'] = 'Updated'
        with patch.object(p, 'fetch_video') as fetch:
            server._repackage_job(dict(plan, slug=restored['slug'], encoding={'preset': '360p'}))
            fetch.assert_not_called()
        self.assertEqual(server.JOB['state'], 'done', server.JOB)
        path = self.root / (restored['slug'] + '.zim')
        report, _ = inspect_archive(open_archive(path), include_project=True)
        after = report['project']
        self.assertEqual(project.load_state(ws), after)
        self.assertEqual(after['revision'], 2)
        self.assertEqual(after['project_id'], before['project_id'])
        self.assertEqual(after['parent_revision'], before['revision_id'])
        self.assertNotEqual(after['revision_id'], before['revision_id'])
        self.assertNotEqual(after['catalog_sha256'], before['catalog_sha256'])
        self.assertEqual(after['items'], list(reversed(before['items'][:3])))
        self.assertEqual(after['settings'], before['settings'])

    def test_legacy_catalog_can_start_a_new_lineage(self):
        self.build(embed_project=False)
        report, _ = inspect_archive(open_archive(self.path))
        self.assertEqual(report['project_status'], 'legacy')
        self.assertEqual(self.cli().returncode, 1)
        restored = recovery.restore(self.path)
        self.assertIsNone(restored['revision'])
        ws = self.work / restored['slug']
        self.assertIsNone(project.load_state(ws))
        plan = p.load_workspace_plan(ws)
        server._repackage_job(dict(plan, slug=restored['slug']))
        self.assertEqual(server.JOB['state'], 'done', server.JOB)
        obj = project.load_state(ws)
        self.assertEqual(obj['revision'], 1)
        self.assertIsNone(obj['parent_revision'])
        self.assertEqual({item['source'] for item in obj['items']}, {'unknown'})

    def test_failed_publication_and_cancellation_do_not_advance_revision(self):
        self.build()
        original = self.path.read_bytes()
        previous = project.load_state(self.ws)
        # Exercise the actual reader. Mocking read() retains its open Archive argument.
        with patch.object(project, 'encode', return_value=b'{"schema":2}'):
            with self.assertRaisesRegex(RuntimeError, 'Unsupported ZIMSProject'):
                self.build()
        self.assertFalse(list(self.root.glob('.zmk-*')))
        event = threading.Event()
        with self.assertRaises(p.BuildCancelled):
            self.build(stop_event=event, progress_cb=lambda *_: event.set())
        self.assertEqual(project.load_state(self.ws), previous)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.build()['revision'], 2)

    def test_file_changed_while_packaging_preserves_previous_archive(self):
        self.build()
        before = self.path.read_bytes()
        previous = project.load_state(self.ws)

        def change_first(done, _):
            if done == 1:
                (self.ws / 'videos' / 'abcdefghijk.m4a').write_bytes(b'b' * 4097)

        with self.assertRaisesRegex(ValueError, 'changed during build'):
            self.build(progress_cb=change_first)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(project.load_state(self.ws), previous)

    def test_verified_file_is_hashed_once_per_job(self):
        checks = project.FileChecks()
        file = self.ws / 'videos' / 'abcdefghijk.m4a'
        with patch.object(project.hashlib, 'sha256', wraps=hashlib.sha256) as sha:
            first = checks.digest(file, lambda: None)
            self.assertEqual(checks.digest(str(file), lambda: None), first)
            self.assertEqual(sha.call_count, 1)
        file.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed during build'):
            checks.digest(file, lambda: None)

    def rewrite(self, obj):
        # Recompute a valid container checksum even for an inconsistent project.
        target = self.root / 'modified.zim'
        original = open_archive(self.path)
        with Creator(str(target)) as writer:
            writer.set_mainpath('index.html')
            writer.add_metadata(project.KEY, project.encode(obj), 'application/json')
            for entry in entries(original):
                writer.add_item(FixtureItem(entry.path, bytes(entry.get_item().content)))
        self.assertTrue(open_archive(target).check())
        return target

    def test_future_schema_remains_inspectable_without_silent_downgrade(self):
        self.build()
        obj = project.load_state(self.ws)
        target = self.rewrite(dict(obj, schema=2))
        report, catalog = inspect_archive(open_archive(target))
        self.assertEqual(report['project_status'], 'unsupported')
        self.assertEqual(catalog, self.manifest)
        self.assertNotIn('project', report)
        with self.assertRaisesRegex(ValueError, 'Unsupported ZIMSProject'):
            recovery.restore(target)
        self.assertEqual(list(self.work.iterdir()), [self.ws])

    def test_checksum_mismatch_blocks_restore_even_when_container_is_valid(self):
        self.build()
        obj = project.load_state(self.ws)
        obj['items'][0]['sha256'] = 'a' * 64
        target = self.rewrite(obj)
        with self.assertRaisesRegex(ValueError, 'Media checksum mismatch'):
            recovery.restore(target)
        self.assertEqual(list(self.work.iterdir()), [self.ws])

    def test_reject_invalid_metadata(self):
        self.build()
        obj = project.load_state(self.ws)
        target = self.rewrite(dict(obj, catalog_sha256='0' * 64))
        report, _ = inspect_archive(open_archive(target))
        self.assertEqual(report['project_status'], 'invalid')
        with self.assertRaisesRegex(ValueError, 'catalog disagree'):
            recovery.restore(target)
        for changes in [dict(revision=True), dict(template='classic'), dict(layout_version=2),
                        dict(settings={'crf': 24.0}), dict(settings={'proxy': 'SECRET'}),
                        dict(items=obj['items'][::-1]), dict(items=obj['items'][:1] * 4),
                        dict(parent_revision='a' * 32), dict(download_url='https://example.invalid/')]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                project._decode(project.encode(dict(obj, **changes)), self.manifest)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            project._decode(b'{"schema":1,"schema":1}')
        with self.assertRaisesRegex(ValueError, '8 MiB'):
            project._decode(b' ' * (project.MAX_BYTES + 1))


if __name__ == '__main__':
    unittest.main()

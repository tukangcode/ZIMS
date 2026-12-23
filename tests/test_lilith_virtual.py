"""Exercise the linked workspace with real, offline ZIM files and the CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub import zim_project
from hub.zim_reader import inspect_archive, open_archive
from lilith import pipeline as p, recovery, server, virtual


class Linked(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / 'workspace'
        self.out = self.root / 'out'
        for module, attrs in [
                (p, dict(WORKSPACES=str(self.work), OUT_DIR=str(self.out))),
                (server, dict(OUT_DIR=str(self.out), JOB=server._fresh_job(),
                              STOP_EVENT=threading.Event(), LAST_ZIM={}))]:
            guard = patch.multiple(module, **attrs)
            guard.start()
            self.addCleanup(guard.stop)
        self.source = self.root / 'Travel.zim'
        self.keys = ['a', 'b', 'c']
        self.media = {'videos/a.m4a': b'abc' * 1304, 'videos/b.m4a': b'b' * 3072,
                      'videos/c.mp4': bytes(range(256)) * 8705}

    def fixture(self, embedded=True):
        ws = Path(p.prepare_workspace('source'))
        for rel, data in self.media.items():
            (ws / rel).write_bytes(data)
        specs = [dict(id=k, title='Clip ' + k, tags=['Music']) for k in self.keys]
        p.build_manifest(ws, 'Demo', videos_spec=specs)
        p.build_zim(str(self.source), ws, 'Demo', 'travel', embed_project=embedded)
        shutil.rmtree(ws)
        self.original = self.source.read_bytes()

    def link(self, embedded=True):
        self.fixture(embedded)
        result = recovery.restore(self.source, virtual=True)
        self.assertTrue(result['virtual'])
        self.assertEqual(result['size'], 0)
        self.assertEqual(result['linked_bytes'], sum(map(len, self.media.values())))
        self.ws = self.work / result['slug']
        self.target = self.out / (result['slug'] + '.zim')
        self.plan = p.load_workspace_plan(self.ws)
        self.assertFalse(list((self.ws / 'videos').iterdir()))
        self.assertEqual(p.linked_users(self.source), [result['slug']])
        return result

    def repack(self, **overrides):
        payload = dict(self.plan, slug=self.ws.name, recovered_slug=self.ws.name)
        with patch.object(p, 'fetch_video') as fetch:
            server._repackage_job({**payload, **overrides})
            fetch.assert_not_called()
        return server.JOB['state']

    def test_repackage_select_reorder_and_reopen_independently(self):
        result = self.link()
        listed = p.list_workspaces()[0]
        self.assertEqual(listed['linked_bytes'], result['linked_bytes'])
        self.assertEqual((listed['video_count'], listed['size']), (3, 0))
        self.plan['videos'] = self.plan['videos'][::-2]
        self.plan['videos'][0]['title'] = 'Renamed'
        self.assertEqual(self.repack(title='New title'), 'done', server.JOB)
        self.assertEqual(self.repack(title='Final'), 'done', server.JOB)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertFalse(list((self.ws / 'videos').iterdir()))
        self.source.unlink()
        archive = open_archive(self.target)
        report, catalog = inspect_archive(archive, include_project=True)
        self.assertTrue(archive.check())
        self.assertEqual(report['issue_count'], 0)
        self.assertEqual(report['project']['revision'], 3)
        self.assertEqual(catalog['title'], 'Final')
        self.assertEqual([v['id'] for v in catalog['videos']], ['c', 'a'])
        self.assertEqual(catalog['videos'][0]['title'], 'Renamed')
        self.assertFalse(archive.has_entry_by_path('videos/b.m4a'))
        for row in catalog['videos']:
            rel = row['src']
            self.assertEqual(bytes(archive.get_entry_by_path(rel).get_item().content), self.media[rel])
        self.assertNotIn(str(self.root).encode(), bytes(archive.get_metadata('ZIMSProject')))
        self.assertEqual(recovery.restore(self.target)['videos'], 2)

    def test_legacy_uses_same_bounded_read_and_starts_revision_one(self):
        observed = []
        original = virtual.Region.chunks

        def measure(region):
            for chunk in original(region):
                observed.append(len(chunk))
                yield chunk

        with patch.object(virtual.Region, 'chunks', measure):
            self.link(embedded=False)
            self.assertEqual(self.repack(), 'done', server.JOB)
        self.assertEqual(max(observed), virtual.BLOCK)
        self.assertEqual(sum(observed), 2 * sum(map(len, self.media.values())))
        self.assertEqual(zim_project.load_state(self.ws)['revision'], 1)

    def test_missing_or_corrupted_source_retains_latest_output(self):
        self.link()
        self.assertEqual(self.repack(), 'done')
        good = self.target.read_bytes()
        previous = zim_project.load_state(self.ws)
        self.source.unlink()
        self.assertEqual(self.repack(), 'error')
        self.assertIn('unavailable', server.JOB['error'])
        changed = bytearray(self.original)
        changed[changed.index(self.media['videos/a.m4a'])] ^= 1
        self.source.write_bytes(changed)
        self.assertEqual(self.repack(), 'error')
        self.assertIn('checksum', server.JOB['error'])
        self.assertEqual(self.target.read_bytes(), good)
        self.assertEqual(zim_project.load_state(self.ws), previous)

    def test_digest_mismatch_in_writer_does_not_publish(self):
        self.link()
        previous = zim_project.load_state(self.ws)
        original = virtual.Region.chunks

        def mismatch(region):
            for block in original(region):
                yield bytes([block[0] ^ 1]) + block[1:]

        with patch.object(virtual.Region, 'chunks', mismatch):
            self.assertEqual(self.repack(), 'error')
        self.assertIn('checksum mismatch', server.JOB['error'])
        self.assertEqual(zim_project.load_state(self.ws), previous)
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.out.glob('.zmk-*')))

    def test_stream_interruption_does_not_replace_previous_revision(self):
        self.link()
        self.assertEqual(self.repack(), 'done')
        output = self.target.read_bytes()
        previous = zim_project.load_state(self.ws)
        original = virtual.Region.chunks

        def disconnect(region):
            for block in original(region):
                if region.size > virtual.BLOCK:
                    raise OSError('Device disconnected')
                yield block

        def cancel(region):
            for block in original(region):
                if region.size > virtual.BLOCK:
                    server.STOP_EVENT.set()
                yield block

        with patch.object(virtual.Region, 'chunks', disconnect):
            self.assertEqual(self.repack(), 'error')
            self.assertIn('Device disconnected', server.JOB['error'])
        with patch.object(virtual.Region, 'chunks', cancel):
            self.assertEqual(self.repack(), 'cancelled', server.JOB)
        self.assertEqual(self.target.read_bytes(), output)
        self.assertEqual(zim_project.load_state(self.ws), previous)
        self.assertFalse(list(self.out.glob('.zmk-*')))

    def test_low_disk_cancellation_and_local_conflict(self):
        self.link()
        with patch.object(p.shutil, 'disk_usage', return_value=shutil.disk_usage(self.root)._replace(free=1)):
            self.assertEqual(self.repack(), 'error')
            self.assertIn('free space', server.JOB['error'])
        self.assertFalse(self.target.exists())
        event = threading.Event()
        with self.assertRaises(p.BuildCancelled):
            recovery.restore(self.source, event, lambda *_: event.set(), virtual=True)
        self.assertEqual(list(self.work.iterdir()), [self.ws])
        (self.ws / 'videos/a.m4a').write_bytes(b'collision')
        self.assertEqual(self.repack(), 'error')
        self.assertIn('conflicts', server.JOB['error'])
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_never_overwrite_source_or_unrelated_file(self):
        self.link()
        p.build_manifest(self.ws, 'Demo', videos_spec=self.plan['videos'])
        with self.assertRaisesRegex(ValueError, 'linked source'):
            p.build_zim(self.source, self.ws, 'Demo', 'travel')
        self.target.parent.mkdir(exist_ok=True)
        self.target.write_bytes(b'unrelated file')
        self.assertEqual(self.repack(), 'error')
        self.assertEqual(self.target.read_bytes(), b'unrelated file')
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_reject_unrecognized_cluster_without_loading_media(self):
        self.fixture()
        archive = open_archive(self.source)
        with self.source.open('rb') as stream:
            ranges = virtual.Ranges(archive, stream)
            actual = ranges.read

            def unsupported(offset, fmt):
                return (5,) if fmt == '<B' else actual(offset, fmt)

            with patch.object(ranges, 'read', unsupported), self.assertRaisesRegex(ValueError, 'full recovery'):
                ranges.media('videos/a.m4a', len(self.media['videos/a.m4a']))
            with self.assertRaisesRegex(ValueError, 'offset'):
                ranges.read(ranges.limit - 1, '<Q')

    def test_cli_virtual_recover_and_offline_repack(self):
        self.fixture()

        def run(*args, code=0):
            proc = subprocess.run([sys.executable, str(ROOT / 'zims.py'), *args],
                                  env=dict(os.environ, LILITH_DATA_DIR=str(self.root)),
                                  capture_output=True, timeout=60)
            self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
            return proc.stdout

        result = json.loads(run('recover', str(self.source), '--virtual', '--json'))
        slug = result['slug']
        self.assertTrue(result['virtual'])
        self.assertIn(b'revision 2', run('repack', slug, '--title', 'Renamed offline'))
        output = self.out / (slug + '.zim')
        self.assertEqual(json.loads(run('inspect', str(output), '--manifest'))['title'], 'Renamed offline')
        self.assertFalse(list((Path(result['workspace']) / 'videos').iterdir()))
        run('repack', '../' + slug, code=1)
        self.assertEqual(self.source.read_bytes(), self.original)


if __name__ == '__main__':
    unittest.main()

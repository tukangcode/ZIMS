"""Termux-specific regressions, also runnable on desktop without Android."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'luna')]
from zims_terminal import background, cli, jobs, mobile, tui


class Mobile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_reader_only_fails_before_download(self):
        with patch.dict(sys.modules, {'libzim.writer': None}), patch.object(jobs, 'build') as build, \
                patch.object(mobile, 'is_termux', return_value=True):
            with self.assertRaisesRegex(RuntimeError, 'install-termux.sh'):
                mobile.require_writer()
            self.assertEqual(cli.main(['build', 'media', '@test']), 1)
            build.assert_not_called()

    def test_android_without_hard_links(self):
        staged, target = self.root / 'temp', self.root / 'final.zim'
        staged.write_bytes(b'new')
        with patch.object(os, 'link', None, create=True):
            jobs.publish(staged, target, False)
            self.assertEqual(target.read_bytes(), b'new')
            staged.write_bytes(b'other')
            with self.assertRaises(FileExistsError):
                jobs.publish(staged, target, False)
            self.assertEqual(target.read_bytes(), b'new')

    def test_low_memory_and_menu(self):
        with patch.object(mobile, 'is_termux', return_value=True):
            parser = cli.parser()
            self.assertTrue(parser.parse_args(['build', 'books', 'Books']).low_memory)
            with patch.object(tui, 'menu', side_effect=['low', 'background', 'run']), \
                    patch.object(tui, 'execute') as execute:
                tui.build_menu('books', str(self.root))
                args = parser.parse_args(execute.call_args.args[0])
                self.assertFalse(args.low_memory)
                self.assertTrue(args.background)
        with jobs.engine_dirs(str(self.root), low_memory=True):
            self.assertEqual(os.environ['ZIMS_LOW_MEMORY'], '1')
        for cells in (18, 28, 35):
            value = tui.fit('Documents/' + '学' * 50 + '/Buku.zim', cells)
            self.assertLessEqual(tui.get_cwidth(value), cells)
            self.assertTrue(value.endswith('Buku.zim'))

    def test_downloads_and_android_chooser(self):
        folder = self.root / 'storage' / 'downloads'
        folder.mkdir(parents=True)
        archive = folder / 'Buku & PDF.zim'
        archive.touch()
        with patch.object(Path, 'home', return_value=self.root), \
                patch.object(mobile, 'is_termux', return_value=True), \
                patch.object(tui, 'menu', return_value='downloads'), patch.object(tui, 'ask') as ask:
            tui.path_prompt('Output', archive.name, output=True)
            self.assertEqual(ask.call_args.args[1], str(archive))
        with patch.object(mobile.shutil, 'which', return_value='termux-open'), \
                patch.object(mobile.subprocess, 'run') as dispatch:
            mobile.open_archive(archive)
            dispatch.assert_called_once_with(['termux-open', '--view', '--chooser', '--content-type',
                                              'application/octet-stream', str(archive)], check=True)

    def test_setup_cancel_and_storage_denial(self):
        with patch.object(mobile, 'is_termux', return_value=True), patch.object(Path, 'home', return_value=self.root), \
                patch.object(tui, 'menu', side_effect=['full', False, 'back']), patch.object(tui, 'execute') as run:
            tui.setup_menu()
            run.assert_not_called()
            with patch.object(mobile.shutil, 'which', return_value='termux-setup-storage'), \
                    patch.object(mobile.subprocess, 'call', return_value=1) as call:
                self.assertEqual(cli.main(['setup', 'storage']), 1)
                call.assert_called_once_with(['termux-setup-storage'])
                self.assertIsNone(mobile.downloads())

    def test_job_interrupted_and_pid_reuse(self):
        path = self.root / 'build-test.log'
        path.write_text('Built and verified: fake')
        self.assertEqual(background.read(path)['status'], 'Log only')
        background.save(path, dict(pid=123, created=1))
        for created, status in [(1, 'Running'), (2, 'Interrupted'), (0, 'Interrupted'), (None, 'Unknown')]:
            with patch.object(background, 'identity', return_value=created):
                self.assertEqual(background.read(path)['status'], status)

    def test_fetch_menu(self):
        from lilith import pipeline
        data = {'videos': [dict(id='a', title='Lesson', duration=65), dict(id='b', title='Skip')]}
        with patch.object(pipeline, 'list_videos', return_value=data) as listing, \
                patch.object(jobs.shutil, 'which', return_value='yt-dlp'), \
                patch.object(tui, 'menu', side_effect=['settings', 'tab', 'shorts', 'done', 'format', '360p',
                                                     'pick', ['a'], 'run']), patch.object(tui, 'execute') as execute:
            tui.build_menu('media', '@test')
            self.assertEqual(listing.call_args.kwargs['mode'], 'shorts')
            args = cli.parser().parse_args(execute.call_args.args[0])
            self.assertEqual((args.tab, args.pick, args.quality), ('shorts', ['a'], '360p'))

    def test_playlist_all_in_cli_and_tui(self):
        from lilith import pipeline
        pl_url = 'https://www.youtube.com/playlist?list=PL6B3937A5D230E335'
        data = {'videos': [dict(id=f'vid{i:08d}', title=f'Ep {i}') for i in range(35)]}
        with patch.object(pipeline, 'list_videos', return_value=data) as listing, \
                patch.object(jobs.shutil, 'which', return_value='yt-dlp'):
            items = jobs.media_items(pl_url, None, None, all_playlist=True)
            self.assertEqual(len(items), 35)
            self.assertTrue(listing.call_args.kwargs['playlist_all'])
            with patch.object(tui, 'menu', side_effect=['run']), \
                    patch.object(tui, 'execute') as execute:
                tui.build_menu('media', pl_url)
                args = cli.parser().parse_args(execute.call_args.args[0])
                self.assertTrue(args.all_playlist)

    def test_tui_delay_and_alarm_flags(self):
        pl_url = 'https://www.youtube.com/playlist?list=PL6B3937A5D230E335'
        with patch.object(tui, 'menu', side_effect=['delay', 5, 'alarm', 'run']), \
                patch.object(tui, 'execute') as execute:
            tui.build_menu('media', pl_url)
            args = cli.parser().parse_args(execute.call_args.args[0])
            self.assertEqual(args.delay, 5)
            self.assertTrue(args.alarm)
        # CLI build --alarm calls ring_alarm('done') on success and ring_alarm('error') on failure
        with patch.object(jobs, 'build', return_value=None), \
                patch.object(jobs, 'ring_alarm') as ring:
            rc = cli.main(['build', 'books', str(self.root), '-o', str(self.root / 'a.zim'), '--alarm'])
            self.assertEqual(rc, 0)
            ring.assert_called_once_with('done')
        with patch.object(jobs, 'build', side_effect=RuntimeError('boom')), \
                patch.object(jobs, 'ring_alarm') as ring:
            rc = cli.main(['build', 'books', str(self.root), '-o', str(self.root / 'a.zim'), '--alarm'])
            self.assertEqual(rc, 1)
            ring.assert_called_once_with('error')

    def test_background_real_build(self):
        folder = self.root / 'Books & Notes'
        folder.mkdir()
        (folder / 'book.txt').write_text('A small story about the moon and the tides.', encoding='utf-8')
        path = self.root / 'Offline Books.zim'
        cmd = [sys.executable, '-B', '-X', 'utf8', str(ROOT / 'zims.py')]
        env = dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root))
        start = subprocess.run([*cmd, 'build', 'books', folder.name, '-o', path.name,
                                '--low-memory', '--background'], env=env, cwd=self.root,
                               capture_output=True, encoding='utf8', timeout=30)
        self.assertEqual(start.returncode, 0, start.stderr)
        log = next((self.root / '.local' / 'state' / 'zims').glob('build-*.log'))
        for _ in range(150):
            result = log.read_text(encoding='utf8', errors='replace')
            if 'Built and verified:' in result or 'ZIMS:' in result:
                break
            time.sleep(0.1)
        self.assertIn('Built and verified:', result)
        self.assertIn(str(log), start.stdout)
        for _ in range(50):
            if background.read(log)['status'] == 'Completed':
                break
            time.sleep(0.1)
        self.assertEqual(background.read(log)['status'], 'Completed')
        check = subprocess.run([*cmd, 'jobs', log.stem[6:]], env=env, capture_output=True,
                               encoding='utf8', check=True, timeout=20)
        self.assertIn('Completed', check.stdout)
        subprocess.run([*cmd, 'verify', str(path)], check=True, timeout=30)


if __name__ == '__main__':
    unittest.main(verbosity=2)

"""Offline integration tests for both terminal launchers, the TUI and libzim."""
import hashlib
import json
import math
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.request import urlopen
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from libzim.reader import Archive
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input.defaults import create_pipe_input
from prompt_toolkit.output import DummyOutput

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'luna')]
from zims_terminal import cli, jobs, tui

HTML = b'<html><title>Luna</title><body><p>Offline books and lessons about the night sky.</p></body></html>'


class Terminal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'Book shelf'
        self.source.mkdir()
        (self.source / 'lesson.txt').write_text('A story about the moon and tides.', encoding='utf-8')

    def run_cli(self, *args, code=0, launcher=False):
        if launcher:
            cmd = [str(ROOT / ('zims.cmd' if os.name == 'nt' else 'zims'))]
            if sys.platform == 'android':
                cmd.insert(0, 'bash')
        else:
            cmd = [sys.executable, '-B', '-X', 'utf8', str(ROOT / 'zims.py')]
        proc = subprocess.run([*cmd, *args], cwd=self.root, stdin=subprocess.DEVNULL,
                              capture_output=True, encoding='utf-8', errors='replace', timeout=60)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        self.assertNotIn('Traceback', proc.stderr)
        return proc.stdout + proc.stderr

    def test_launchers_and_help(self):
        self.assertIn('usage: zims', self.run_cli(launcher=True))
        self.assertIn('libzim', self.run_cli('doctor', launcher=True))
        self.assertIn('interactive terminal', self.run_cli('tui', code=2))
        for kind in cli.BUILDERS:
            self.assertIn('source', self.run_cli('build', kind, '--help'))
        self.run_cli('gui', '--help')
        self.run_cli('serve', '--help')

    def test_books_selection_and_checksum(self):
        (self.source / 'skip.txt').write_text('This file must be excluded.')
        self.run_cli('build', 'books', 'Book shelf', '--theme', 'minimal',
                     '--pick=lesson.txt', '--title', 'Buku', launcher=True)
        path = self.root / 'Book shelf.zim'
        self.assertIn(hashlib.sha256(path.read_bytes()).hexdigest(),
                      self.run_cli('verify', path.name, launcher=True))
        archive = Archive(str(path))
        self.assertEqual(archive.get_metadata('Title'), b'Buku')
        data = bytes(archive.get_entry_by_path('data.js').get_item().content)
        self.assertIn(b'minimal', data)
        self.assertIn(b'1 offline documents', data)
        del archive

    def test_output_protection(self):
        old = self.root / 'old.zim'
        old.write_bytes(b'original')
        cmd = ['build', 'books', 'Book shelf', '-o', 'old.zim']
        self.assertIn('already exists', self.run_cli(*cmd, code=1))
        self.run_cli(*cmd, '--force', '--pick=missing.pdf', code=1)
        self.assertEqual(old.read_bytes(), b'original')
        self.assertFalse(list(self.root.glob('.zims-*')))
        self.run_cli('verify', 'old.zim', code=1)
        self.run_cli(*cmd, '--force')
        self.run_cli('verify', 'old.zim')
        self.run_cli('build', 'html', 'Book shelf', '-o', 'notes.txt', code=1)
        self.run_cli('build', 'web', 'https://example.org', '--depth', '9', code=2)
        self.run_cli('build', 'media', 'Book shelf', '--limit', '0', code=2)
        self.run_cli('build', 'warc', 'missing.warc', code=1)

    def test_html_and_capture(self):
        (self.source / 'doc.html').write_bytes(HTML)
        self.run_cli('build', 'html', 'Book shelf', '-o', 'folder/pages.zim')
        self.run_cli('verify', 'folder/pages.zim')
        with patch.dict(os.environ, LUNA_DATA_DIR=str(self.root / 'luna')):
            from engines.m2_warc_mirror.warc_mirror import _write_warc_response
            capture = self.root / 'site.warc.gz'
            _write_warc_response(str(capture), 'https://example.org/', 200, 'text/html', HTML)
            original = capture.read_bytes()
            self.run_cli('build', 'warc', capture.name)
            self.run_cli('verify', 'site.zim')
            self.assertEqual(capture.read_bytes(), original)

    def test_web_preview_and_select(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path)
                self.send_response(200)
                self.send_header('Content-Type', 'text/html')
                self.end_headers()
                self.wfile.write(HTML.replace(b'</body>', b'<a href="/lesson">Lesson</a>'
                                              b'<a href="/skip">Skip</a><img src="/image"></body>')
                                 if self.path == '/' else HTML)

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f'http://127.0.0.1:{server.server_port}/'
                result = self.run_cli('list', 'web', url, '--max-pages', '3', '--depth', '1')
                self.assertIn(url + 'lesson', result)
                self.assertNotIn('/image', seen)
                self.assertFalse(list(self.root.glob('*.zim')))
                seen.clear()
                self.run_cli('build', 'web', url, '--pick', url + 'lesson', '-o', 'selected.zim')
                self.assertEqual(seen, ['/lesson'])
                self.run_cli('verify', 'selected.zim')
                self.run_cli('build', 'web', url, '--pick', 'https://example.org/', code=1)
            finally:
                server.shutdown()
                thread.join()

    def test_local_website(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'text/html')
                self.end_headers()
                self.wfile.write(HTML)
        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                self.run_cli('build', 'web', f'http://127.0.0.1:{server.server_port}/',
                             '--depth', '0', '--max-pages', '1', '-o', 'local.zim')
            finally:
                server.shutdown()
                thread.join()
        self.run_cli('verify', 'local.zim')

    def test_local_media(self):
        path = self.source / 'one second.wav'
        with wave.open(str(path), 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', ''))
            samples = (int(8000 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(16000))
            audio.writeframes(struct.pack('<16000h', *samples))
        before = path.read_bytes()
        self.run_cli('build', 'media', 'Book shelf', '--audio-only', '-o', 'music.zim')
        self.run_cli('verify', 'music.zim')
        obj = json.loads(self.run_cli('inspect', 'music.zim', '--project'))
        self.assertEqual(obj['settings']['preset'], 'audio')
        self.assertEqual([row['source'] for row in obj['items']], ['local'])
        archive = Archive(str(self.root / 'music.zim'))
        self.assertIn(b'.m4a', bytes(archive.get_entry_by_path('manifest.json').get_item().content))
        del archive
        self.assertEqual(before, path.read_bytes())

    def test_serve_scope(self):
        with patch.dict(os.environ, TERRA_DATA_DIR=str(self.root / 'terra')):
            from terra import server
            (self.root / 'secret.zim').touch()
            (self.source / 'book.zim').touch()
            if os.name != 'nt':
                (self.source / 'link.zim').symlink_to(self.root / 'secret.zim')
            self.assertEqual(server.discover_zim_files(only_dir=str(self.source)),
                             [str(self.source.resolve() / 'book.zim')])
            for flags, host in [([], '127.0.0.1'), (['--lan'], '0.0.0.0')]:
                with patch.object(server, 'main') as start:
                    self.assertEqual(cli.main(['serve', str(self.source), *flags]), 0)
                    argv = start.call_args.args[0]
                    self.assertIn('--no-browser', argv)
                    self.assertEqual(argv[argv.index('--host') + 1], host)
                    self.assertEqual(start.call_args.kwargs['library_dir'], str(self.source.resolve()))

    def test_cancel_and_preserve(self):
        with self.assertRaises(KeyboardInterrupt):
            with jobs.cancellable() as stop:
                stop.set()
        existing = self.root / 'existing.zim'
        existing.write_bytes(b'original')
        staged = self.root / 'staged.zim'
        staged.write_bytes(b'replacement')
        with self.assertRaises(FileExistsError):
            jobs.publish(staged, existing, False)
        self.assertEqual(existing.read_bytes(), b'original')

    def test_menu_preserves_hub_paths(self):
        with patch.dict(os.environ, LILITH_DATA_DIR='original-lilith', LUNA_DATA_DIR='original-luna'):
            def launch(argv):
                self.assertEqual(argv, ['gui'])
                self.assertEqual(os.environ['LILITH_DATA_DIR'], 'original-lilith')
                self.assertEqual(os.environ['LUNA_DATA_DIR'], 'original-luna')
            with patch.object(tui, 'menu', side_effect=['gui', EOFError()]), \
                    patch.object(tui, 'execute', side_effect=launch) as run:
                self.assertEqual(tui.run(), 0)
                run.assert_called_once()

    def test_online_limit_and_selection(self):
        from lilith import pipeline
        data = {'videos': [{'id': str(n), 'title': str(n)} for n in range(6)]}
        with patch.object(pipeline, 'list_videos', return_value=data), \
                patch.object(jobs.shutil, 'which', return_value='yt-dlp'):
            items = jobs.media_items('@test', 3, threading.Event())
            self.assertEqual(list(items), ['0', '1', '2'])
            self.assertEqual(jobs.selected(items, ['1']), [data['videos'][1]])
            with self.assertRaises(ValueError):
                jobs.selected(items, ['4'])

    @unittest.skipUnless(os.environ.get('ZIMS_TEST_KIWIX'), 'Requires Kiwix Tools')
    def test_kiwix_reader(self):
        self.run_cli('build', 'books', 'Book shelf', '--title', 'Terminal Reader',
                     '-o', 'books/reader.zim')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        service = subprocess.Popen([sys.executable, '-B', '-X', 'utf8', str(ROOT / 'zims.py'),
                                    'serve', 'books', '--port', str(port)], cwd=self.root)
        try:
            for _ in range(60):
                self.assertIsNone(service.poll(), 'Terra exited before the catalog was available')
                try:
                    with urlopen(f'http://127.0.0.1:{port}/catalog/v2/entries', timeout=2) as response:
                        self.assertIn(b'Terminal Reader', response.read())
                    break
                except OSError:
                    time.sleep(0.25)
            else:
                self.fail('Timed out waiting for the local Kiwix catalog')
        finally:
            if service.poll() is None:
                service.terminate()
                service.wait(timeout=12)

    def test_menu_to_command(self):
        with patch.object(tui, 'menu', side_effect=['theme', 'minimal', 'run']), \
                patch.object(tui, 'execute') as run:
            tui.build_menu('books', str(self.source))
            args = cli.parser().parse_args(run.call_args.args[0])
            self.assertEqual((args.kind, args.theme, args.source), ('books', 'minimal', str(self.source)))
            self.assertFalse(args.force)
        with patch.object(tui, 'menu', side_effect=['run', False, tui.Back()]), \
                patch.object(tui, 'execute') as run, patch.object(Path, 'exists', return_value=True):
            with self.assertRaises(tui.Back):
                tui.build_menu('books', str(self.source))
            run.assert_not_called()

    def test_keyboard_build_end_to_end(self):
        # Home -> Books -> path -> Theme -> Minimal -> Build -> Quit.
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            pipe.send_text('1Book shelf\r421q')
            self.assertEqual(tui.home(), 0)
        self.run_cli('verify', 'Book shelf.zim')
        archive = Archive(str(self.root / 'Book shelf.zim'))
        self.assertIn(b'minimal', bytes(archive.get_entry_by_path('data.js').get_item().content))
        del archive

    def test_keyboard(self):
        def press(keys, **kwargs):
            with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
                pipe.send_text(keys)
                return tui.menu('Home', tui.HOME, **kwargs)
        self.assertEqual(press('3'), 'media')
        self.assertEqual(press('0'), 'jobs')
        self.assertEqual(press('a \r', checked=[key for key, _ in tui.HOME]), ['books'])
        self.assertEqual(press('\x1b[B\r'), 'web')
        self.assertEqual(press(' \r', checked=['books', 'web']), ['web'])
        self.assertEqual(press('?\r'), 'books')
        self.assertEqual(press('\r', checked=[], allow_empty=True), [])
        with self.assertRaises(tui.Back):
            press('\x1b')
        with self.assertRaises(EOFError):
            press('q')

    def test_archive_menu_handles_non_lilith_update_error(self):
        self.run_cli('build', 'books', 'Book shelf', '-o', 'luna.zim')
        with patch.object(tui, 'execute', return_value=0), \
                patch.object(tui, 'menu', side_effect=['update', 'back']), \
                patch.object(tui, 'path_prompt', return_value=str(self.source)), \
                patch.object(jobs, 'log') as logged:
            tui.archive_menu(str(self.root / 'luna.zim'))
            logged.assert_called_once()


if __name__ == '__main__':
    unittest.main(verbosity=2)

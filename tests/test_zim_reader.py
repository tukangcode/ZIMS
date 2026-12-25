"""Offline archives for the read-only inspection and extraction commands."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from libzim.writer import Creator, Hint, Item, StringProvider

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub.zim_reader import extract, inspect_archive, inventory, open_archive, portable_parts
from zims_terminal import tui


class FixtureItem(Item):
    def __init__(self, path, value):
        super().__init__()
        self.path = path
        self.value = value

    def get_path(self):
        return self.path

    def get_title(self):
        return self.path

    def get_mimetype(self):
        return {'.html': 'text/html', '.css': 'text/css', '.mp4': 'video/mp4'}.get(
            Path(self.path).suffix, 'application/octet-stream')

    def get_contentprovider(self):
        return StringProvider(self.value)

    def get_hints(self):
        return {Hint.FRONT_ARTICLE: self.path.endswith('.html')}


def lilith():
    obj = dict(title='Test', count=1, template='classic', chipOrder=[],
               videos=[dict(id='x', title='Demo', tags=[], src='videos/x.mp4', size=4, is_audio=False)])
    payload = json.dumps(obj)
    return {'app.js': '// player', 'style.css': 'p{}', 'manifest.json': payload,
            'data.js': 'window.MANIFEST=' + payload + ';', 'v/x.html': 'Title', 'videos/x.mp4': b'clip'}


class Reader(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dest = self.root / 'picked'
        self.path = self.root / 'Book shelf.zim'

    def build(self, data, redirect=False):
        with Creator(str(self.path)) as writer:
            writer.add_metadata('Title', 'Offline')
            writer.set_mainpath('index.html')
            for name, value in {'index.html': '<p>Hello</p>', **data}.items():
                writer.add_item(FixtureItem(name, value))
            if redirect:
                writer.add_redirection('alias', 'Alias', 'index.html', {})
        return open_archive(self.path)

    def cli(self, command, *args, status=0):
        proc = subprocess.run([sys.executable, '-B', str(ROOT / 'zims.py'), command, self.path, *args],
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, status, proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)
        return proc.stdout

    def test_generic_redirect_and_inventory(self):
        archive = self.build({'notes/readme.txt': 'Hello'}, redirect=True)
        report, catalog = inspect_archive(archive)
        self.assertIsNone(catalog)
        self.assertEqual(report['layout'], 'generic')
        self.assertEqual(report['main'], 'index.html')
        self.assertEqual(report['metadata']['Title'], 'Offline')
        self.assertEqual(next(inventory(archive, 'alias'))['redirect'], 'index.html')
        with self.assertRaisesRegex(ValueError, 'redirects'):
            extract(archive, ['alias'], self.dest)
        self.assertFalse(self.dest.exists())

    def test_cli_and_selective_extract(self):
        self.build(lilith())
        before = self.path.read_bytes()
        report = json.loads(self.cli('inspect', '--json'))
        self.assertEqual((report['layout'], report['recovery']), ('lilith', 'catalog'))
        self.assertIn('Layout: lilith', self.cli('inspect'))
        self.assertEqual(json.loads(self.cli('inspect', '--manifest')), json.loads(lilith()['manifest.json']))
        rows = [json.loads(line) for line in self.cli('inspect', '--entries', '--json').splitlines()]
        self.assertEqual({r['path'] for r in rows}, {'index.html', *lilith()})
        self.cli('extract', '--pick', 'videos/', '--pick', 'videos/x.mp4', '--pick', 'index.html',
                 '-o', self.dest)
        self.assertEqual((self.dest / 'videos/x.mp4').read_bytes(), b'clip')
        self.assertEqual((self.dest / 'index.html').read_text(), '<p>Hello</p>')
        self.assertFalse((self.dest / 'app.js').exists())
        self.cli('extract', '--pick', 'app.js', '-o', self.dest, status=1)
        self.assertEqual(before, self.path.read_bytes())

    def test_js_fallback(self):
        data = lilith()
        del data['manifest.json']
        report, recovered = inspect_archive(self.build(data))
        self.assertEqual(report['recovery'], 'review')
        self.assertEqual(recovered['videos'][0]['id'], 'x')

    def test_conflicting_catalogs(self):
        data = lilith()
        data['data.js'] = data['data.js'].replace('classic', 'youtube')
        report, recovered = inspect_archive(self.build(data))
        self.assertIsNone(recovered)
        self.assertEqual(report['layout'], 'ambiguous')
        self.assertEqual(self.cli('inspect', '--manifest', status=1), '')

    def test_reject_js_suffix(self):
        data = lilith()
        data['data.js'] += 'window.x = 1;'
        report, recovered = inspect_archive(self.build(data))
        self.assertEqual(report['catalog_sources'], ['manifest.json'])
        self.assertEqual(report['recovery'], 'review')
        self.assertEqual(recovered['template'], 'classic')

    def test_reject_duplicate_keys_and_oversize(self):
        data = {'data.js': 'window.LUNA_MANIFEST={"title":"A","title":"B","lessons":[]};',
                'manifest.json': ' ' * 100}
        with patch('hub.zim_catalog.MAX_CATALOG', 80):
            report, recovered = inspect_archive(self.build(data))
        self.assertIsNone(recovered)
        self.assertEqual(report['issue_count'], 2)

    def test_invalid_records(self):
        data = lilith()
        obj = json.loads(data['manifest.json'])
        v = obj['videos'][0]
        v.update(size=5, thumb='thumbs/x.jpg', subTracks=[{'file': '../oops'}])
        obj['videos'].append(v)
        data['manifest.json'] = json.dumps(obj)
        data['data.js'] = 'window.MANIFEST=' + data['manifest.json'] + ';'
        report, _ = inspect_archive(self.build(data))
        self.assertEqual(report['recovery'], 'review')
        for problem in ('count mismatch', 'size mismatch', 'missing thumbs', 'Unsafe', 'duplicate ID'):
            self.assertIn(problem, str(report['issues']))

    def test_asset_scan(self):
        archive = self.build({
            'index.html': '<img src="https://example.invalid/icon"><link href="assets/site.css">'
                          '<a href="#top">Here</a><img src="assets/test%20a.png?t=2">'
                          '<script src="_next/app.js"></script><video poster="/absent.png"></video>',
            'assets/site.css': 'body{background:url(../absent.jpg)}',
            'assets/test a.png': b'pixel'})
        self.assertTrue(archive.check())
        self.assertEqual(inspect_archive(archive)[0]['issue_count'], 0)
        report, _ = inspect_archive(archive, check_links=True)
        self.assertEqual(report['documents_scanned'], 2)
        self.assertEqual(report['issue_count'], 3, report)
        for path in ('_next/app.js', 'absent.png', 'absent.jpg'):
            self.assertIn(path, str(report['issues']))

    def test_unsafe_paths(self):
        for name in ('/root', 'a/../x', 'dir//name', 'dir/./x', 'CON.txt', 'nul', 'c:/win',
                     'a:b', 'x\\y', 'abc.', 'a /file', 'a\x00b'):
            with self.subTest(path=name), self.assertRaises(ValueError):
                portable_parts(name)

    def test_preflight(self):
        archive = self.build({'dir/A': 'a', 'dir/a': 'b', 'bad/../out': 'x',
                              'e\u0301.txt': '1', 'é.txt': '2', 'file': 'x', 'file/child': 'y'})
        for picks in (['dir/'], ['file', 'file/child'], ['bad/'], ['e\u0301.txt', 'é.txt'],
                      ['index.html', 'missing'], ['../book']):
            with self.subTest(picks=picks), self.assertRaises(ValueError):
                extract(archive, picks, self.dest)
            self.assertFalse(self.dest.exists())

    def test_cancellation_cleanup(self):
        archive = self.build({'a': 'first', 'b': 'second'})
        original = Path.open

        def interrupt(path, *args, **kwargs):
            if path.name == 'b':
                raise KeyboardInterrupt
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', interrupt), self.assertRaises(KeyboardInterrupt):
            extract(archive, ['a', 'b'], self.dest)
        self.assertFalse(self.dest.exists())

    def test_document_limit_and_bad_link(self):
        archive = self.build({
            'index.html': '<img src="http://[invalid"><source srcset="one 1x, two 2x">',
            'large.css': 'a' * 200})
        with patch('hub.zim_assets.MAX_DOCUMENT', 100):
            report, _ = inspect_archive(archive, check_links=True)
        self.assertEqual(report['documents_scanned'], 1)
        self.assertEqual(report['issue_count'], 4, report)

    def test_low_space_keeps_destination_absent(self):
        archive = self.build(lilith())
        with patch('hub.zim_reader.shutil.disk_usage') as disk:
            disk.return_value.free = 3
            with self.assertRaisesRegex(OSError, 'free space'):
                extract(archive, ['videos/'], self.dest)
        self.assertFalse(self.dest.exists())

    def test_unrelated_manifest_is_generic(self):
        archive = self.build({'manifest.json': '{"title":"Gallery","videos":[]}',
                              'data.js': 'window.gallery = []'})
        report, recovered = inspect_archive(archive)
        self.assertEqual(report['layout'], 'generic')
        self.assertIsNone(recovered)

    def test_inventory_does_not_read_content(self):
        class Stub:
            path = title = 'video.mp4'
            is_redirect = False
            mimetype = 'video/mp4'
            size = 10**9

            def iter_by_path(self):
                yield self

            def get_item(self):
                return self

            @property
            def content(self):
                raise AssertionError('inventory read the video')

        self.assertEqual(next(inventory(Stub()))['size'], 10**9)

    def test_archive_shortcut(self):
        from prompt_toolkit.application import create_app_session
        from prompt_toolkit.input.defaults import create_pipe_input
        from prompt_toolkit.output import DummyOutput
        for title, options in [('Home', tui.HOME), ('Termux', tui.PHONE_HOME)]:
            with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
                pipe.send_text('i')
                self.assertEqual(tui.menu(title, options), 'inspect')

    def test_tui_selection(self):
        self.build(lilith())
        with patch.object(tui, 'menu', side_effect=['extract', ['index.html'], True, 'back']), \
                patch.object(tui, 'path_prompt', return_value=str(self.dest)), \
                patch.object(tui, 'execute', return_value=0) as execute:
            tui.archive_menu(str(self.path))
        self.assertEqual(execute.call_args.args[0], ['extract', str(self.path),
                         '--output=' + str(self.dest), '--pick=index.html'])


if __name__ == '__main__':
    unittest.main()

"""Tests for zero-copy DirectSource streaming, workspace cleanup, and local picker across Luna & Lilith."""
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'luna'))

from libzim.reader import Archive
from PIL import Image
from core import config as C
from core.zim_builder import DirectSource, package_workspace_to_zim
from engines.m1_html_stitcher import stitcher as M1
from engines.m4_elearning import elearning as M4
from engines.m5_documents import documents as M5
from engines.m6_movies import movies as M6


def _make_sample_cbz(path):
    with zipfile.ZipFile(path, 'w') as zf:
        for i in (1, 2):
            buf = io.BytesIO()
            Image.new('RGB', (120, 160), (40 * i, 80, 140)).save(buf, format='JPEG')
            zf.writestr(f'page_{i:02d}.jpg', buf.getvalue())


class DirectZeroCopyTests(unittest.TestCase):
    def test_m5_pdf_and_cbz_direct_zero_copy_and_cleanup(self):
        with tempfile.TemporaryDirectory(prefix='zims-m5-direct-') as tmp:
            root = Path(tmp)
            src_dir = root / 'books_src'
            src_dir.mkdir()
            pdf_bytes = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n' + b'0' * 8192
            pdf_path = src_dir / 'Manual.pdf'
            pdf_path.write_bytes(pdf_bytes)
            cbz_path = src_dir / 'Issue_01.cbz'
            _make_sample_cbz(cbz_path)
            cbz_bytes = cbz_path.read_bytes()

            out_dir = root / 'out'
            ws_dir = root / 'ws'
            out_dir.mkdir()
            ws_dir.mkdir()

            with patch.object(M5, 'OUT_DIR', str(out_dir)), patch.object(M5, 'WORKSPACES', str(ws_dir)):
                res = M5.build_documents_library(
                    'direct_books', 'Direct Books', folder_path=str(src_dir),
                    thumbnails=False, cleanup_workspace=False, log=lambda *_: None,
                )

            self.assertEqual(res['direct_files'], 2)
            self.assertEqual(res['direct_bytes'], len(pdf_bytes) + len(cbz_bytes))
            # Neither PDF nor CBZ should be copied into ws/books/!
            self.assertEqual(list((ws_dir / 'direct_books' / 'books').iterdir()), [])

            # Move originals away to confirm ZIM is completely standalone
            pdf_path.rename(root / 'moved_manual.pdf')
            cbz_path.rename(root / 'moved_issue.cbz')
            arch = Archive(res['path'])
            try:
                self.assertTrue(arch.check())
                self.assertEqual(bytes(arch.get_entry_by_path('books/manual.pdf').get_item().content), pdf_bytes)
                self.assertEqual(bytes(arch.get_entry_by_path('books/issue_01.cbz').get_item().content), cbz_bytes)
            finally:
                del arch

            # Now test cleanup_workspace=True removes the entire temporary workspace
            (root / 'moved_manual.pdf').rename(pdf_path)
            with patch.object(M5, 'OUT_DIR', str(out_dir)), patch.object(M5, 'WORKSPACES', str(ws_dir)):
                res2 = M5.build_documents_library(
                    'clean_books', 'Clean Books',
                    uploaded_files=[{'name': 'Manual.pdf', 'path': str(pdf_path), 'local': True}],
                    thumbnails=False, cleanup_workspace=True, log=lambda *_: None,
                )
            self.assertFalse((ws_dir / 'clean_books').exists())
            self.assertEqual(pdf_path.read_bytes(), pdf_bytes)
            arch2 = Archive(res2['path'])
            try:
                self.assertTrue(arch2.check())
                self.assertEqual(bytes(arch2.get_entry_by_path('books/manual.pdf').get_item().content), pdf_bytes)
            finally:
                del arch2

    def test_m5_source_inside_workspace_protected(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(M5, 'WORKSPACES', tmp), patch.object(M5, 'OUT_DIR', tmp):
            src = Path(tmp) / 'mybooks' / 'keep.pdf'
            src.parent.mkdir(parents=True)
            src.write_bytes(b'%PDF-1.4\n%%EOF\n')
            with self.assertRaisesRegex(ValueError, 'workspace'):
                M5.build_documents_library('mybooks', 'My Books', folder_path=str(src.parent), log=lambda *_: None)
            self.assertEqual(src.read_bytes(), b'%PDF-1.4\n%%EOF\n')

    def test_m4_course_folder_direct_zero_copy_and_cleanup(self):
        with tempfile.TemporaryDirectory(prefix='zims-m4-direct-') as tmp:
            root = Path(tmp)
            course_dir = root / 'course_src'
            course_dir.mkdir()
            mp4_bytes = b'ftypmp42' + b'\x00' * 8192
            pdf_bytes = b'%PDF-1.4\n%%EOF\n' + b'1' * 4096
            (course_dir / '01_intro.mp4').write_bytes(mp4_bytes)
            (course_dir / '02_slides.pdf').write_bytes(pdf_bytes)
            (course_dir / '03_notes.md').write_text('# Welcome\nCourse notes.', encoding='utf-8')

            out_dir = root / 'out'
            ws_dir = root / 'ws'
            out_dir.mkdir()
            ws_dir.mkdir()

            with patch.object(M4, 'OUT_DIR', str(out_dir)), patch.object(M4, 'WORKSPACES', str(ws_dir)):
                res = M4.build_from_course_source(
                    str(course_dir), 'course_direct', 'Direct Course',
                    cleanup_workspace=False, log=lambda *_: None,
                )

            self.assertEqual(res['direct_files'], 2)
            self.assertEqual(res['direct_bytes'], len(mp4_bytes) + len(pdf_bytes))
            staged_lessons = [p.name for p in (ws_dir / 'course_direct' / 'lessons').iterdir()]
            # Only the rendered HTML lesson is in ws/lessons; MP4 and PDF were NOT copied!
            self.assertEqual(len(staged_lessons), 1)
            self.assertTrue(staged_lessons[0].endswith('.html'))

            arch = Archive(res['path'])
            try:
                self.assertTrue(arch.check())
                self.assertEqual(bytes(arch.get_entry_by_path('lessons/01_01_intro.mp4').get_item().content), mp4_bytes)
                self.assertEqual(bytes(arch.get_entry_by_path('lessons/02_02_slides.pdf').get_item().content), pdf_bytes)
            finally:
                del arch

            # cleanup_workspace=True cleans workspace while leaving source folder untouched
            with patch.object(M4, 'OUT_DIR', str(out_dir)), patch.object(M4, 'WORKSPACES', str(ws_dir)):
                M4.build_from_course_source(
                    str(course_dir), 'course_clean', 'Clean Course',
                    cleanup_workspace=True, log=lambda *_: None,
                )
            self.assertFalse((ws_dir / 'course_clean').exists())
            self.assertEqual((course_dir / '01_intro.mp4').read_bytes(), mp4_bytes)

            # Source inside workspace must raise ValueError and NEVER delete source folder
            inside = ws_dir / 'protected_slug'
            inside.mkdir()
            (inside / '01_keep.mp4').write_bytes(b'keep')
            with patch.object(M4, 'OUT_DIR', str(out_dir)), patch.object(M4, 'WORKSPACES', str(ws_dir)):
                with self.assertRaisesRegex(ValueError, 'workspace'):
                    M4.build_from_course_source(str(inside), 'protected_slug', 'Protected', log=lambda *_: None)
            self.assertEqual((inside / '01_keep.mp4').read_bytes(), b'keep')

    def test_m6_direct_picked_local_file_sidecars_and_cleanup(self):
        with tempfile.TemporaryDirectory(prefix='zims-m6-pick-') as tmp, patch.object(M6, 'find_ffmpeg', return_value=''):
            root = Path(tmp)
            movies_dir = root / 'movies'
            movies_dir.mkdir()
            alpha = movies_dir / 'Alpha.mp4'
            beta = movies_dir / 'Beta.mp4'
            alpha.write_bytes(b'alpha-video-bytes' * 256)
            beta.write_bytes(b'beta-video-bytes' * 256)
            (movies_dir / 'Alpha.en.srt').write_text('1\n00:00:01,000 --> 00:00:02,000\nHello Alpha\n', encoding='utf-8')
            (movies_dir / 'Beta.id.srt').write_text('1\n00:00:01,000 --> 00:00:02,000\nHalo Beta\n', encoding='utf-8')
            poster = movies_dir / 'Alpha.jpg'
            Image.new('RGB', (160, 240), (30, 120, 200)).save(poster, format='JPEG')

            scanned = M6.scan_movies_source(uploaded_files=[{'name': 'Alpha.mp4', 'path': str(alpha), 'local': True}])
            self.assertEqual(scanned['count'], 1)
            movie = scanned['movies'][0]
            self.assertEqual([s['filename'] for s in movie['subtitles']], ['Alpha.en.srt'])
            self.assertEqual(Path(movie['poster_path']).name, 'Alpha.jpg')

            out_dir = root / 'out'
            ws_dir = root / 'ws'
            out_dir.mkdir()
            ws_dir.mkdir()
            with patch.object(M6, 'OUT_DIR', str(out_dir)), patch.object(M6, 'WORKSPACES', str(ws_dir)):
                res = M6.build_movie_library(
                    'picked_alpha', 'Picked Alpha', movies_spec=scanned['movies'],
                    video_mode='copy_raw', cleanup_workspace=True, log=lambda *_: None,
                )
            self.assertEqual(res['direct_videos'], 1)
            self.assertFalse((ws_dir / 'm6_picked_alpha').exists())
            self.assertTrue(alpha.is_file())
            arch = Archive(res['path'])
            try:
                self.assertTrue(arch.check())
                self.assertEqual(bytes(arch.get_entry_by_path('videos/alpha.mp4').get_item().content), alpha.read_bytes())
            finally:
                del arch

    def test_m1_stitcher_direct_local_file_and_cleanup(self):
        with tempfile.TemporaryDirectory(prefix='zims-m1-direct-') as tmp:
            root = Path(tmp)
            src = root / 'pages'
            src.mkdir()
            page = src / 'intro.html'
            page.write_text('<html><head><title>Intro</title></head><body><h1>Intro</h1><p>Direct local HTML.</p></body></html>', encoding='utf-8')
            out_dir = root / 'out'
            ws_dir = root / 'ws'
            out_dir.mkdir()
            ws_dir.mkdir()
            with patch.object(M1, 'OUT_DIR', str(out_dir)), patch.object(M1, 'WORKSPACES', str(ws_dir)):
                res = M1.run_stitcher(
                    'm1_clean', 'M1 Clean',
                    uploaded_files=[{'name': 'intro.html', 'path': str(page), 'local': True}],
                    cleanup_workspace=True, log=lambda *_: None,
                )
            self.assertFalse((ws_dir / 'm1_clean').exists())
            self.assertTrue(page.is_file())
            arch = Archive(res['path'])
            try:
                self.assertTrue(arch.check())
                self.assertIn(b'Direct local HTML', bytes(arch.get_entry_by_path('articles/intro.html').get_item().content))
            finally:
                del arch

    def test_direct_files_validation_rejects_html_and_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'books').mkdir()
            (root / 'index.html').write_bytes(b'<html></html>')
            sample = root / 'sample.pdf'
            sample.write_bytes(b'%PDF-1.4\n%%EOF\n')
            existing = root / 'books' / 'dup.pdf'
            existing.write_bytes(b'%PDF-1.4\n%%EOF\n')
            for bad_rel in ('../escape.pdf', 'books/evil.html', 'other/book.pdf', 'books/dup.pdf'):
                with self.subTest(rel=bad_rel), self.assertRaises(ValueError):
                    package_workspace_to_zim(
                        str(root), str(root / 'out.zim'), 'Test', 'test',
                        direct_files={bad_rel: DirectSource(sample)},
                    )

    def test_luna_fs_browse_endpoint(self):
        import luna.server as LS
        with tempfile.TemporaryDirectory(prefix='zims-fs-browse-') as tmp:
            root = Path(tmp)
            sub = root / 'Movies'
            sub.mkdir()
            (sub / 'Film.mp4').write_bytes(b'123456')
            (sub / 'Book.pdf').write_bytes(b'1234')
            (sub / 'ignore.exe').write_bytes(b'12')

            with ThreadingHTTPServer(('127.0.0.1', 0), LS.H) as srv:
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                try:
                    base = f'http://127.0.0.1:{srv.server_port}'
                    req = urllib.request.Request(
                        base + '/api/fs/browse',
                        data=json.dumps({'path': str(sub), 'kind': 'movies'}).encode('utf-8'),
                        headers={'Content-Type': 'application/json', 'X-ZMK-Requested-With': '1'},
                    )
                    with urllib.request.urlopen(req, timeout=10) as r:
                        d = json.loads(r.read().decode('utf-8'))
                    self.assertTrue(d['ok'])
                    self.assertEqual([f['name'] for f in d['files']], ['Film.mp4'])
                    self.assertEqual(d['files'][0]['size'], 6)

                    # File path resolves cleanly to its parent directory
                    req2 = urllib.request.Request(
                        base + '/api/fs/browse',
                        data=json.dumps({'path': str(sub / 'Book.pdf'), 'kind': 'docs'}).encode('utf-8'),
                        headers={'Content-Type': 'application/json', 'X-ZMK-Requested-With': '1'},
                    )
                    with urllib.request.urlopen(req2, timeout=10) as r2:
                        d2 = json.loads(r2.read().decode('utf-8'))
                    self.assertTrue(d2['ok'])
                    self.assertEqual([f['name'] for f in d2['files']], ['Book.pdf'])

                    # Missing folder returns 400
                    req3 = urllib.request.Request(
                        base + '/api/fs/browse',
                        data=json.dumps({'path': str(root / 'does_not_exist')}).encode('utf-8'),
                        headers={'Content-Type': 'application/json', 'X-ZMK-Requested-With': '1'},
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(req3, timeout=10)
                    self.assertEqual(ctx.exception.code, 400)
                finally:
                    srv.shutdown()

    def test_lilith_direct_local_mp4_zero_copy(self):
        from lilith import pipeline as LP
        from hub import zim_project

        with tempfile.TemporaryDirectory(prefix='zims-lilith-direct-') as tmp:
            root = Path(tmp)
            src_dir = root / 'local_vids'
            src_dir.mkdir()
            mp4_bytes = b'ftypisom' + bytes(range(256)) * 64
            mp4 = src_dir / 'lecture.mp4'
            mp4.write_bytes(mp4_bytes)
            ws_root = root / 'workspaces'
            out_dir = root / 'out'
            ws_root.mkdir()
            out_dir.mkdir()

            with patch.object(LP, 'WORKSPACES', str(ws_root)), patch.object(LP, 'OUT_DIR', str(out_dir)):
                scanned = LP.scan_local_media_folder(str(src_dir))
                spec = scanned['videos'][0]
                ws = LP.prepare_workspace('direct_lilith')
                checks = zim_project.FileChecks()
                prep = LP.prepare_direct_local_media(
                    spec['id'], ws, spec['local_path'],
                    title=spec['title'], audio_only=False,
                    log=lambda *_: None, source_checks=checks,
                )
                self.assertTrue(prep['direct'])
                self.assertEqual(list((Path(ws) / 'videos').iterdir()), [])

                direct_by_vid = {spec['id']: (prep['rel_src'], prep['direct_path'])}
                direct_by_rel = {prep['rel_src']: prep['direct_path']}
                with patch.object(LP, '_thumb', return_value=None):
                    man = LP.build_manifest(
                        ws, title='Direct Lilith', videos_spec=[spec],
                        direct_media=direct_by_vid,
                    )
                self.assertEqual(man['count'], 1)
                zim_path = str(out_dir / 'direct_lilith.zim')
                res = LP.build_zim(
                    zim_path, ws, title='Direct Lilith', name='direct_lilith',
                    project_videos=[spec], checks=checks, direct_media=direct_by_rel,
                )
                # Confirm ws/videos is STILL completely empty (zero workspace copy!)
                self.assertEqual(list((Path(ws) / 'videos').iterdir()), [])
                arch = Archive(res['path'])
                try:
                    self.assertTrue(arch.check())
                    self.assertEqual(bytes(arch.get_entry_by_path(prep['rel_src']).get_item().content), mp4_bytes)
                    packed_man = json.loads(bytes(arch.get_entry_by_path('manifest.json').get_item().content))
                    proj = zim_project.read(arch, packed_man)
                    self.assertEqual(proj['items'][0]['source'], 'local')
                finally:
                    del arch


if __name__ == '__main__':
    unittest.main(verbosity=2)

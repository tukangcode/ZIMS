"""End-to-end unit & integration tests for Luna Method 6 (Local Movies & Video Cinema -> ZIM)."""
from http.server import ThreadingHTTPServer
import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'luna'))

from libzim.reader import Archive
from core import ai_engine, config as C
from engines.m6_movies import movies as M6


def _make_sample_video(ffmpeg, out_path, duration=1.5, embed_srt=None):
    cmd = [
        ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
        '-f', 'lavfi', '-i', f'testsrc=duration={duration}:size=320x180:rate=12',
        '-f', 'lavfi', '-i', f'sine=frequency=440:duration={duration}',
    ]
    if embed_srt:
        cmd += ['-i', str(embed_srt)]
    cmd += ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac']
    if embed_srt:
        sub_codec = 'srt' if str(out_path).endswith('.mkv') else 'mov_text'
        cmd += ['-c:s', sub_codec, '-metadata:s:s:0', 'language=eng', '-metadata:s:s:0', 'title=English CC']
    cmd.append(str(out_path))
    subprocess.run(cmd, check=True, capture_output=True, timeout=60)


class LunaMoviesTests(unittest.TestCase):
    def test_filename_parsing_and_subtitle_lang(self):
        self.assertEqual(M6.parse_movie_filename('Inception.2010.1080p.BluRay.x264.mkv'), ('Inception', '2010'))
        self.assertEqual(M6.parse_movie_filename('Spirited Away (2001) [1080p].mp4'), ('Spirited Away', '2001'))
        self.assertEqual(M6.parse_movie_filename('movie.mp4', 'The Matrix (1999)'), ('The Matrix', '1999'))

        self.assertEqual(M6.detect_subtitle_lang('Inception.2010.en.srt', 'Inception.2010'), ('en', 'English'))
        self.assertEqual(M6.detect_subtitle_lang('Inception.2010.id.sdh.vtt', 'Inception.2010'), ('id', 'Indonesian (SDH)'))
        self.assertEqual(M6.detect_subtitle_lang('Japanese.ass', 'Anime'), ('ja', 'Japanese'))

    def test_uploaded_movies_only_use_subtitles_from_this_batch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(M6, 'find_ffmpeg', return_value=None):
            root = Path(tmp)
            (root / 'luna_up_old.srt').touch()
            uploads = []
            for i, name in enumerate(('Film.mp4', 'Film.2.mkv', 'Film.id.srt', 'Film.2.en.srt')):
                path = root / f'luna_up_{i}{Path(name).suffix}'
                path.touch()
                uploads.append({'name': name, 'path': str(path)})
            movies = M6.scan_movies_source(uploaded_files=uploads)['movies']
            self.assertEqual([[s['filename'] for s in m['subtitles']] for m in movies],
                             [['Film.id.srt'], ['Film.2.en.srt']])
            self.assertEqual(movies[0]['subtitles'][0]['lang'], 'id')
            solo = M6.scan_movies_source(uploaded_files=uploads[:1])['movies'][0]
            self.assertEqual(solo['subtitles'], [])

    def test_movie_cleanup_only_targets_temporary_uploads(self):
        import luna.server as LS
        with tempfile.TemporaryDirectory() as tmp, patch.object(C, 'WORKSPACES', tmp):
            root = Path(tmp)
            upload = root / '_uploads' / 'luna_up_movie.mp4'
            original = root / '_uploads_backup' / 'luna_up_original.mp4'
            poster = root / '_uploads' / 'poster.jpg'
            subtitle = root / '_uploads' / 'luna_up_sub.srt'
            payload = {'files': [{'path': str(upload)}],
                       'movies': [{'path': str(original), 'poster_path': str(poster),
                                   'subtitles': [{'path': str(subtitle)}]}]}
            with ThreadingHTTPServer(('127.0.0.1', 0), LS.H) as srv, \
                    patch.object(LS, '_start_bg', return_value=True) as start:
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                try:
                    req = urllib.request.Request(
                        f'http://127.0.0.1:{srv.server_port}/api/m6/movies',
                        data=json.dumps(payload).encode(),
                        headers={'Content-Type': 'application/json', 'X-ZMK-Requested-With': '1'},
                    )
                    with urllib.request.urlopen(req, timeout=10) as response:
                        self.assertTrue(json.load(response)['started'])
                    self.assertEqual(start.call_args.kwargs['cleanup_paths'], [str(upload), str(subtitle)])
                finally:
                    srv.shutdown()

    def test_failed_encode_does_not_leave_partial_mp4(self):
        def fail(cmd, timeout, stop_event):
            Path(cmd[-1]).write_bytes(b'partial')
            return 1

        with tempfile.TemporaryDirectory() as tmp, patch.object(M6, 'find_ffmpeg', return_value='ffmpeg'), \
                patch.object(M6, '_run_video', side_effect=fail):
            src = Path(tmp) / 'source.mkv'
            src.write_bytes(b'original')
            ws = Path(tmp) / 'ws'
            M6._reset_movie_workspace(ws, [])
            name, note, direct = M6._prepare_or_resume(M6.DirectSource(src), ws, 'demo', 'hevc', 'aac',
                                                       'smart_copy', '720p', None, None)
            self.assertTrue(direct)
            self.assertIn('failed', note)
            self.assertEqual(name, 'demo.mkv')
            self.assertEqual(src.read_bytes(), b'original')
            self.assertFalse(list((ws / 'videos').iterdir()))
            self.assertFalse((ws / '_resume/demo.json').exists())

    def test_cancel_running_encoder(self):
        stop = threading.Event()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'ZIMS_LOW_MEMORY': '0'}):
            output = Path(tmp) / 'partial.mp4'
            cmd = [sys.executable, '-c', 'import sys,time,pathlib; pathlib.Path(sys.argv[1]).touch(); time.sleep(30)',
                   str(output)]
            def cancel():
                for _ in range(100):
                    if output.exists():
                        stop.set()
                        return
                    time.sleep(0.05)
            worker = threading.Thread(target=cancel, daemon=True)
            worker.start()
            with self.assertRaises(M6.JobCancelled):
                M6._run_video(cmd, 10, stop)
            worker.join(2)
            self.assertFalse(output.exists())

    def test_resume_interrupted_local_build(self):
        def convert(src, dest, slug, *args, **kwargs):
            name = slug + '.mp4'
            (Path(dest) / name).write_bytes(Path(src).read_bytes())
            return name, 'encoded'

        with tempfile.TemporaryDirectory() as tmp, patch.object(M6, 'WORKSPACES', tmp), \
                patch.object(M6, 'OUT_DIR', tmp), patch.object(M6, 'build_movie_thumbnail', return_value=False), \
                patch.object(M6, 'find_ffmpeg', return_value='ffmpeg'), \
                patch.object(M6, '_prepare_video_file', side_effect=convert) as prepare:
            root = Path(tmp)
            movies = []
            for name in ('one', 'two', 'three', 'four'):
                source = root / (name + '.mp4')
                source.write_bytes(name.encode())
                movies.append({'title': name, 'path': str(source), 'duration_sec': 30})
            out = root / 'cinema.zim'
            out.write_bytes(b'previous archive')
            stop = threading.Event()

            def cancel(phase, pct, detail):
                if phase == 'render':
                    stop.set()

            with self.assertRaises(M6.JobCancelled):
                M6.build_movie_library('cinema', 'Test', movies_spec=movies, video_mode='encode',
                                       stop_event=stop, prog=cancel)
            self.assertEqual(out.read_bytes(), b'previous archive')
            ws = root / 'm6_cinema'
            self.assertTrue((ws / '_resume/one.json').exists())
            (root / 'two.mp4').write_bytes(b'changed source')
            (ws / 'videos/three.mp4').write_bytes(b'incomplete')
            movies[0]['director'] = 'New metadata'
            movies[3]['selected'] = False
            stop.clear()
            prepare.reset_mock()
            M6.build_movie_library('cinema', 'Test', movies_spec=movies, video_mode='encode', stop_event=stop)
            self.assertEqual([c.args[2] for c in prepare.call_args_list], ['two', 'three'])
            self.assertFalse((ws / '_resume').exists())
            arch = Archive(str(out))
            try:
                self.assertTrue(arch.check())
                self.assertFalse(arch.has_entry_by_path('videos/four.mp4'))
                self.assertFalse(arch.has_entry_by_path('_resume/one.json'))
                man = json.loads(bytes(arch.get_entry_by_path('manifest.json').get_item().content))
                self.assertEqual(man['movies'][0]['director'], 'New metadata')
                for name in ('one', 'two', 'three'):
                    actual = bytes(arch.get_entry_by_path(f'videos/{name}.mp4').get_item().content)
                    self.assertEqual(actual, (root / (name + '.mp4')).read_bytes())
            finally:
                del arch

    def test_resume_pre_direct_conversion(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(M6, 'find_ffmpeg', return_value='ffmpeg'), \
                patch.object(M6, '_prepare_video_file', side_effect=AssertionError('conversion repeated')):
            src = Path(tmp) / 'source.mkv'
            src.write_bytes(b'original')
            ws = Path(tmp) / 'ws'
            M6._reset_movie_workspace(ws, [])
            converted = ws / 'videos/demo.mp4'
            converted.write_bytes(b'completed')
            old_settings = [os.path.realpath(src), M6._file_stamp(src), 'hevc', 'aac', 'encode', '720p',
                            'ffmpeg', os.environ.get('ZIMS_LOW_MEMORY') == '1']
            state = {'key': hashlib.sha256(json.dumps(old_settings).encode()).hexdigest(),
                     'ext': '.mp4', 'output': M6._file_stamp(converted)}
            (ws / '_resume/demo.json').write_text(json.dumps(state), encoding='utf-8')
            result = M6._prepare_or_resume(M6.DirectSource(src), ws, 'demo', 'hevc', 'aac',
                                           'encode', '720p', None, None)
            self.assertEqual(result, ('demo.mp4', 'resumed conversion', False))

    def test_direct_source_tracks_handle_and_path_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'video.mp4'
            src.write_bytes(b'original')
            path = src.stat()
            handle = SimpleNamespace(st_size=path.st_size, st_mtime_ns=path.st_mtime_ns,
                                     st_dev=path.st_dev + 1, st_ino=path.st_ino,
                                     st_ctime_ns=path.st_ctime_ns)
            with patch.object(os, 'fstat', return_value=handle):
                source = M6.DirectSource(src)
                stream = source.provider(None).gen_blob()
                self.assertEqual(next(stream).size(), path.st_size)
                with self.assertRaises(StopIteration):
                    next(stream)
                self.assertIsNone(source.error)
                handle.st_ino += 1
                with self.assertRaisesRegex(RuntimeError, 'Source changed'):
                    source.check(handle)
                handle.st_ino -= 1
                src.write_bytes(b'changed size')
                with self.assertRaisesRegex(RuntimeError, 'Source changed'):
                    source.check(handle)

    def test_cancel_during_direct_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'video.mp4'
            payload = b'x' * (2 * 1024**2)
            src.write_bytes(payload)
            source = M6.DirectSource(src)
            stop = threading.Event()
            stream = source.provider(stop).gen_blob()
            self.assertEqual(next(stream).size(), 1024**2)
            stop.set()
            with self.assertRaises(StopIteration):
                next(stream)
            self.assertEqual(src.read_bytes(), payload)

    def test_direct_resume_stale_workspace_and_independent_archive(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(M6, 'WORKSPACES', tmp), \
                patch.object(M6, 'OUT_DIR', tmp), patch.object(M6, 'build_movie_thumbnail', return_value=False), \
                patch.object(M6, '_prepare_video_file', side_effect=AssertionError('unexpected conversion')):
            root = Path(tmp)
            src = root / 'original 私.webm'
            content = bytes(range(256)) * 9000 + b'end'
            src.write_bytes(content)
            stamp = M6._file_stamp(src)
            movies = [dict(path=str(src), title='Film', vcodec='vp9', acodec='opus', duration_sec=90)]
            ws = root / 'm6_retry'
            previous = root / 'retry.zim'
            previous.write_bytes(b'previous')
            stop = threading.Event()

            def cancel(phase, pct, detail):
                if phase == 'zim':
                    stop.set()

            with self.assertRaises(M6.JobCancelled):
                M6.build_movie_library('retry', 'Cinema', movies_spec=movies, stop_event=stop, prog=cancel)
            self.assertEqual(previous.read_bytes(), b'previous')
            self.assertEqual(M6._file_stamp(src), stamp)
            self.assertFalse(list((ws / 'videos').iterdir()))
            self.assertFalse(list(root.glob('.zmk-*')))
            marker = (ws / '_resume/film.json').read_text(encoding='utf-8')
            self.assertTrue(json.loads(marker)['direct'])
            self.assertNotIn(tmp, marker)
            (ws / 'videos/film.webm').write_bytes(b'stale workspace copy')
            stop.clear()
            log = []
            result = M6.build_movie_library('retry', 'Cinema', movies_spec=movies, stop_event=stop, log=log.append)
            self.assertTrue(any('resumed direct source' in line for line in log))
            self.assertFalse(list((ws / 'videos').iterdir()))
            self.assertFalse((ws / '_resume').exists())
            self.assertEqual(M6._file_stamp(src), stamp)
            self.assertEqual(src.read_bytes(), content)
            src.rename(root / 'moved.webm')
            arch = Archive(result['path'])
            try:
                self.assertTrue(arch.check())
                self.assertEqual(bytes(arch.get_entry_by_path('videos/film.webm').get_item().content), content)
                for entry in ('manifest.json', 'data.js', 'movies/film.html'):
                    self.assertNotIn(tmp.encode(), bytes(arch.get_entry_by_path(entry).get_item().content))
            finally:
                del arch

    @unittest.skipUnless(os.environ.get('ZIMS_TEST_LARGE_ZIM') == '1', 'Opt-in multi-GiB test')
    def test_direct_single_video_over_2gib(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(M6, 'WORKSPACES', tmp), \
                patch.object(M6, 'OUT_DIR', tmp), patch.object(M6, 'build_movie_thumbnail', return_value=False):
            root = Path(tmp)
            src = root / 'large.mp4'
            size = 2**31 + 65537
            offsets = [0, 2**20 - 5, 2**30 - 19, 2**31 - 4, size - 16]
            with src.open('wb') as f:
                f.truncate(size)
                for i, offset in enumerate(offsets, 1):
                    f.seek(offset)
                    f.write(bytes([i]) * 16)
            stamp = M6._file_stamp(src)
            movies = [dict(path=str(src), title='Large', duration_sec=100, vcodec='h264', acodec='aac')]
            result = M6.build_movie_library('big', 'Big', movies_spec=movies, enable_ftindex=False)
            self.assertEqual(result['direct_bytes'], size)
            self.assertEqual(M6._file_stamp(src), stamp)
            self.assertFalse(list((root / 'm6_big/videos').iterdir()))
            src.rename(root / 'moved.mp4')
            arch = Archive(result['path'])
            try:
                self.assertTrue(arch.check())
                item = arch.get_entry_by_path('videos/large.mp4').get_item()
                self.assertEqual(item.size, size)
                with item.content as view:
                    for i, offset in enumerate(offsets, 1):
                        self.assertEqual(bytes(view[offset:offset+16]), bytes([i]) * 16)
                del item
            finally:
                del arch

    def test_changed_or_missing_source_cannot_replace_previous_zim(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(M6, 'WORKSPACES', tmp), \
                patch.object(M6, 'OUT_DIR', tmp), patch.object(M6, 'build_movie_thumbnail', return_value=False):
            root = Path(tmp)
            src = root / 'input.mp4'
            src.write_bytes(b'first')
            movies = [dict(path=str(src), title='Input', duration_sec=1)]
            output = root / 'safe.zim'
            output.write_bytes(b'previous')

            def change(phase, pct, detail):
                if phase == 'zim' and pct == 100:
                    src.write_bytes(b'replacement')

            with self.assertRaisesRegex((OSError, RuntimeError), 'changed|read'):
                M6.build_movie_library('safe', 'Cinema', movies_spec=movies, video_mode='copy_raw', prog=change)
            self.assertEqual(src.read_bytes(), b'replacement')
            self.assertEqual(output.read_bytes(), b'previous')
            self.assertFalse(list(root.glob('.zmk-*')))
            movies.append(dict(path=str(root / 'gone.mp4')))
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                M6.build_movie_library('safe', 'Cinema', movies_spec=movies, video_mode='copy_raw')
            self.assertEqual(output.read_bytes(), b'previous')

    def test_direct_mapping_rejects_duplicate_or_invalid_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'videos').mkdir()
            (root / 'index.html').write_bytes(b'index')
            file = root / 'videos/demo.mp4'
            file.write_bytes(b'sample')
            for key in ('videos/demo.mp4', '../demo.mp4', 'videos/fake.html'):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    M6.package_workspace_to_zim(tmp, str(root / 'out.zim'), 'Demo', 'demo',
                                                direct_videos={key: M6.DirectSource(file)})
            self.assertEqual(file.read_bytes(), b'sample')

    def test_preserve_input_inside_movie_workspace(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(M6, 'WORKSPACES', tmp):
            source = Path(tmp) / 'm6_test/videos/source.mp4'
            source.parent.mkdir(parents=True)
            source.write_bytes(b'unique original')
            with self.assertRaisesRegex(ValueError, 'workspace'):
                M6.build_movie_library('test', 'Test', movies_spec=[{'path': str(source)}])
            self.assertEqual(source.read_bytes(), b'unique original')

    def test_resume_invalidates_changed_quality_or_broken_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'input.mp4'
            src.write_bytes(b'original')
            ws = root / 'ws'
            M6._reset_movie_workspace(ws, [])
            def prepare(quality):
                return M6._prepare_or_resume(M6.DirectSource(src), ws, 'demo', 'h264', 'aac', 'copy_raw', quality, None, None)[1]
            self.assertEqual(prepare('720p'), 'direct source')
            self.assertEqual(prepare('720p'), 'resumed direct source')
            self.assertEqual(prepare('480p'), 'direct source')
            (ws / '_resume/demo.json').write_text('{', encoding='utf-8')
            self.assertEqual(prepare('480p'), 'direct source')

    def test_low_memory_encode(self):
        ffmpeg = M6.find_ffmpeg()
        if not ffmpeg:
            self.skipTest('ffmpeg not available')
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'ZIMS_LOW_MEMORY': '1'}):
            src = Path(tmp) / 'input.mp4'
            _make_sample_video(ffmpeg, src)
            name, note = M6._prepare_video_file(str(src), tmp, 'test', 'h264', 'aac',
                                                video_mode='encode', stop_event=threading.Event())
            self.assertTrue(note.startswith('encoded'), note)
            self.assertEqual(M6.probe_video(str(Path(tmp) / name))['vcodec'], 'h264')

    def test_raw_movie_container_matches_manifest_and_zim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = []
            for ext in ('avi', 'ts', 'mkv', 'mov', 'webm', 'mp4'):
                path = root / ('demo.' + ext)
                path.write_bytes(b'raw file ' + ext.encode())
                media.append({'path': str(path), 'title': ext, 'duration_sec': 10})
            with patch.object(M6, 'OUT_DIR', tmp), patch.object(M6, 'WORKSPACES', tmp), \
                    patch.object(M6, 'build_movie_thumbnail', return_value=False):
                res = M6.build_movie_library('raw', 'Raw', movies_spec=media, video_mode='copy_raw')
            self.assertEqual(res['direct_videos'], len(media))
            self.assertEqual(res['direct_bytes'], sum(Path(m['path']).stat().st_size for m in media))
            self.assertFalse(list((root / 'm6_raw/videos').iterdir()))
            arch = Archive(res['path'])
            try:
                man = json.loads(bytes(arch.get_entry_by_path('manifest.json').get_item().content))
                expected = {'avi': 'video/x-msvideo', 'ts': 'video/mp2t', 'mkv': 'video/x-matroska',
                            'mov': 'video/quicktime', 'webm': 'video/webm', 'mp4': 'video/mp4'}
                for m in man['movies']:
                    ext = m['title']
                    with self.subTest(ext=ext):
                        self.assertTrue(m['src'].endswith('.' + ext), m['src'])
                        self.assertEqual(m['mime'], expected[ext])
                        item = arch.get_entry_by_path(m['src']).get_item()
                        self.assertEqual(item.mimetype, expected[ext])
                        self.assertEqual(m['size'], item.size)
                        self.assertEqual(bytes(item.content), b'raw file ' + ext.encode())
                        del item
            finally:
                del arch

    def test_srt_and_ass_conversion(self):
        srt = '\ufeff1\r\n00:00:01,250 --> 00:00:03,500\r\nHello world!\r\nSecond line\r\n\r\n2\r\n00:00:04,000 --> 00:00:05,100\r\nGoodbye.\r\n'
        vtt = M6.srt_to_vtt_text(srt)
        self.assertTrue(vtt.startswith('WEBVTT\n\n'))
        self.assertIn('00:00:01.250 --> 00:00:03.500', vtt)
        self.assertIn('Hello world!\nSecond line', vtt)
        self.assertNotIn('\ufeff', vtt)

        ass = '[Events]\nDialogue: 0,0:00:01.50,0:00:04.25,Default,,0,0,0,,{\\i1}Styled{\\i0}\\NLine two\n'
        vtt2 = M6.ass_to_vtt_text(ass)
        self.assertIn('00:00:01.500 --> 00:00:04.250', vtt2)
        self.assertIn('Styled\nLine two', vtt2)
        self.assertNotIn('{\\i1}', vtt2)

    def test_ai_enrich_movies(self):
        sample = [
            {'id': 'm1', 'filename': 'Inception.2010.1080p.mkv', 'title': 'Inception', 'year': '2010', 'duration_str': '2:28:00', 'resolution': '1080p', 'folder': 'SciFi'},
            {'id': 'm2', 'filename': 'Spirited.Away.2001.mp4', 'title': 'Spirited Away', 'year': '2001', 'duration_str': '2:05:00', 'resolution': '720p', 'folder': 'Anime'},
        ]
        fake_reply = {
            'genres': ['Sci-Fi', 'Animation'],
            'movies': {
                'm1': {'title': 'Inception', 'year': '2010', 'genres': ['Sci-Fi', 'Thriller'], 'director': 'Christopher Nolan', 'synopsis': 'A thief steals secrets via dreams.'},
                'm2': {'title': 'Spirited Away', 'year': '2001', 'genres': ['Animation', 'Fantasy'], 'director': 'Hayao Miyazaki', 'synopsis': 'A girl enters a spirit world.'},
            },
        }
        with patch.object(ai_engine, 'ai_call', return_value=fake_reply):
            res = ai_engine.ai_enrich_movies(sample)
        self.assertIn('Sci-Fi', res['genres'])
        self.assertEqual(res['movies']['m1']['director'], 'Christopher Nolan')
        self.assertEqual(res['movies']['m2']['year'], '2001')

    def test_scan_build_and_preview_cinema_zim(self):
        ffmpeg = M6.find_ffmpeg()
        if not ffmpeg:
            self.skipTest('ffmpeg not available')

        with tempfile.TemporaryDirectory(prefix='luna-m6-test-') as tmp:
            root = Path(tmp)
            movies_dir = root / 'movies_src'
            sub_movie_dir = movies_dir / 'Blade Runner (1982)'
            (sub_movie_dir / 'Subs').mkdir(parents=True)

            # Create sample SRT, VTT, ASS, and poster
            srt1 = movies_dir / 'Inception.2010.en.srt'
            srt1.write_text('1\n00:00:00,200 --> 00:00:01,200\nDream within a dream.\n', encoding='utf-8')
            vtt1 = movies_dir / 'Inception.2010.id.vtt'
            vtt1.write_text('WEBVTT\n\n00:00:00.200 --> 00:00:01.200\nMimpi di dalam mimpi.\n', encoding='utf-8')
            ass2 = sub_movie_dir / 'Subs' / 'English.ass'
            ass2.write_text('[Events]\nDialogue: 0,0:00:00.10,0:00:01.00,Default,,0,0,0,,Tears in rain.\n', encoding='utf-8')
            extra_sub = root / 'custom_fr.srt'
            extra_sub.write_text('1\n00:00:00,100 --> 00:00:01,000\nBonjour cinema.\n', encoding='utf-8')

            from PIL import Image
            poster2 = sub_movie_dir / 'poster.jpg'
            Image.new('RGB', (300, 450), (180, 40, 60)).save(poster2, format='JPEG')

            # Create 2 real videos: MP4 + MKV with embedded subtitle stream!
            mp4_1 = movies_dir / 'Inception.2010.720p.mp4'
            mkv_2 = sub_movie_dir / 'movie.mkv'
            _make_sample_video(ffmpeg, mp4_1, duration=1.5)
            _make_sample_video(ffmpeg, mkv_2, duration=1.5, embed_srt=srt1)

            # 1) Scan folder
            scanned = M6.scan_movies_source(str(movies_dir))
            self.assertTrue(scanned['ok'])
            self.assertEqual(scanned['count'], 2)
            by_title = {m['title']: m for m in scanned['movies']}
            self.assertIn('Inception', by_title)
            self.assertIn('Blade Runner', by_title)
            self.assertEqual(len(by_title['Inception']['subtitles']), 2)
            self.assertTrue(by_title['Blade Runner']['poster_path'].endswith('poster.jpg'))
            # Blade Runner should detect both sidecar ASS and embedded MKV subtitle
            br_sources = {s['source'] for s in by_title['Blade Runner']['subtitles']}
            self.assertIn('sidecar', br_sources)
            self.assertIn('embedded', br_sources)

            # Attach an extra user subtitle + edit metadata on Inception
            by_title['Inception']['genres'] = ['Sci-Fi', 'Thriller']
            by_title['Inception']['director'] = 'Christopher Nolan'
            by_title['Inception']['synopsis'] = 'Dreams inside dreams.'
            by_title['Inception']['subtitles'].append({
                'source': 'custom', 'path': str(extra_sub), 'stream_idx': None,
                'lang': 'fr', 'label': 'French', 'filename': 'custom_fr.srt',
            })
            by_title['Blade Runner']['genres'] = ['Sci-Fi', 'Noir']

            # 2) Build Movie Cinema ZIM into isolated temp OUT_DIR / WORKSPACES
            out_dir = root / 'out'
            ws_dir = root / 'ws'
            out_dir.mkdir()
            ws_dir.mkdir()
            with patch.object(M6, 'OUT_DIR', str(out_dir)), patch.object(M6, 'WORKSPACES', str(ws_dir)):
                res = M6.build_movie_library(
                    slug='my_cinema', archive_title='My Cinema',
                    movies_spec=scanned['movies'],
                    ui_theme='cinema', video_mode='smart_copy',
                    extract_embedded_subs=True, enable_ftindex=True,
                )
            zim_path = Path(res['path'])
            self.assertTrue(zim_path.is_file())
            self.assertEqual(res['movies'], 2)
            self.assertEqual(res['direct_videos'], 1)
            self.assertEqual(res['direct_bytes'], mp4_1.stat().st_size)
            staged = ws_dir / 'm6_my_cinema' / 'videos'
            self.assertEqual([p.name for p in staged.iterdir()], ['blade_runner.mp4'])

            # 3) Verify ZIM archive contents, thumbnails, converted WebVTT subs & HTML player
            arch = Archive(str(zim_path))
            try:
                self.assertTrue(arch.has_main_entry)
                self.assertTrue(arch.check())
                man = json.loads(bytes(arch.get_entry_by_path('manifest.json').get_item().content).decode('utf-8'))
                self.assertEqual(man['template'], 'movie_cinema')
                self.assertEqual(man['count'], 2)
                m_map = {m['title']: m for m in man['movies']}
                self.assertEqual(len(m_map['Inception']['subTracks']), 3)  # en + id + custom fr
                self.assertGreaterEqual(len(m_map['Blade Runner']['subTracks']), 2)  # sidecar ass + embedded mkv

                for m in man['movies']:
                    # Thumbnail exists and is JPEG
                    tb = bytes(arch.get_entry_by_path(m['thumb']).get_item().content)
                    self.assertTrue(tb.startswith(b'\xff\xd8\xff'))
                    # Video exists
                    vb = arch.get_entry_by_path(m['src']).get_item()
                    self.assertGreater(vb.size, 1000)
                    del vb
                    # Subtitles are valid WEBVTT
                    for tr in m['subTracks']:
                        st = bytes(arch.get_entry_by_path(tr['file']).get_item().content).decode('utf-8')
                        self.assertTrue(st.startswith('WEBVTT'), st[:40])
                    # Player HTML references video, poster, and <track> tags
                    ph = bytes(arch.get_entry_by_path(m['page']).get_item().content).decode('utf-8')
                    self.assertIn('<video', ph)
                    self.assertIn('<track kind="subtitles"', ph)
                    self.assertIn('localSubInput', ph)
            finally:
                del arch

            # 4) Verify Luna HTTP API (/api/m6/scan + Range preview)
            import luna.server as LS
            with patch.object(C, 'OUT_DIR', str(out_dir)):
                srv = ThreadingHTTPServer(('127.0.0.1', 0), LS.H)
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                try:
                    base = f'http://127.0.0.1:{srv.server_port}'
                    req = urllib.request.Request(
                        base + '/api/m6/scan',
                        data=json.dumps({'folder_path': str(movies_dir)}).encode('utf-8'),
                        headers={'Content-Type': 'application/json', 'X-ZMK-Requested-With': '1'},
                    )
                    with urllib.request.urlopen(req, timeout=15) as r:
                        data = json.loads(r.read().decode('utf-8'))
                        self.assertTrue(data['ok'])
                        self.assertEqual(data['count'], 2)

                    # Verify HTTP 206 byte-range video streaming through Luna preview
                    vid_rel = m_map['Inception']['src']
                    rreq = urllib.request.Request(
                        f'{base}/preview/{zim_path.name}/{vid_rel}',
                        headers={'Range': 'bytes=0-1023'},
                    )
                    with urllib.request.urlopen(rreq, timeout=10) as r:
                        self.assertEqual(r.status, 206)
                        self.assertEqual(len(r.read()), 1024)
                finally:
                    LS._close_all_archives()
                    srv.shutdown()
                    srv.server_close()


if __name__ == '__main__':
    unittest.main(verbosity=2)

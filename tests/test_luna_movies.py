"""End-to-end unit & integration tests for Luna Method 6 (Local Movies & Video Cinema -> ZIM)."""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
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

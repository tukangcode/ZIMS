"""Tests for Terra Lite (Zero-JS / Low-RAM Web UI) and dual-mode integration."""
import io
from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.parse
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from libzim.writer import Creator, Hint, Item, StringProvider

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from terra import lite_server as lite
from terra.lite_server import TerraLiteServer, _comic_read_page


class _MemItem(Item):
    def __init__(self, path, data, mime=None, title=None):
        super().__init__()
        self._path = path
        self._data = data if isinstance(data, (bytes, bytearray)) else str(data).encode('utf-8')
        self._title = title or path
        self._mime = mime or {
            '.html': 'text/html',
            '.css': 'text/css',
            '.js': 'application/javascript',
            '.json': 'application/json',
            '.mp4': 'video/mp4',
            '.m4a': 'audio/mp4',
            '.vtt': 'text/vtt',
            '.pdf': 'application/pdf',
            '.cbz': 'application/vnd.comicbook+zip',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
        }.get(Path(path).suffix.lower(), 'application/octet-stream')

    def get_path(self):
        return self._path

    def get_title(self):
        return self._title

    def get_mimetype(self):
        return self._mime

    def get_contentprovider(self):
        return StringProvider(self._data)

    def get_hints(self):
        return {Hint.FRONT_ARTICLE: self._path.endswith('.html')}


def _make_sample_pdf():
    import pymupdf
    doc = pymupdf.open()
    p1 = doc.new_page(width=400, height=600)
    p1.insert_text((40, 80), 'Hello NonJS PDF Page One')
    p2 = doc.new_page(width=400, height=600)
    p2.insert_text((40, 80), 'Second Page Content Here')
    data = doc.tobytes()
    doc.close()
    return data


def _make_sample_cbz():
    from PIL import Image
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        for idx, color in enumerate(((200, 40, 40), (40, 120, 220)), 1):
            im_buf = io.BytesIO()
            Image.new('RGB', (120, 180), color).save(im_buf, format='PNG')
            zf.writestr(f'page_{idx:02d}.png', im_buf.getvalue())
    return buf.getvalue()


def _build_zim(dest, title, items, main_path='index.html'):
    with Creator(str(dest)) as writer:
        writer.add_metadata('Title', title)
        writer.add_metadata('Description', f'Test archive: {title}')
        writer.set_mainpath(main_path)
        for path, val in items.items():
            writer.add_item(_MemItem(path, val))


def _http_get(url, headers=None, method='GET'):
    req = urllib.request.Request(url, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


class ComicReadTests(unittest.TestCase):
    def test_only_read_requested_page(self):
        # Keep a large, unused page between the first page and the ZIP directory.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as zf:
            zf.writestr('page2.png', b'first')
            zf.writestr('page10.png', b'x' * 1024**2)

        class CountedView:
            count = 0

            def __len__(self):
                return len(view)

            def __getitem__(self, key):
                chunk = view[key]
                self.count += len(chunk)
                return chunk

        with buf.getbuffer() as view:
            source = CountedView()
            self.assertEqual(_comic_read_page(source, None), (None, None, 2))
            self.assertEqual(_comic_read_page(source, 1), (b'first', 'image/png', 2))
            self.assertLess(source.count, len(view) // 2)


class TerraLiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.zdir = Path(self.tmp.name)

        # 1. Lilith video + audio ZIM
        lilith_man = {
            'title': 'Lilith Test Channel',
            'channel': 'Tester',
            'template': 'youtube',
            'count': 2,
            'chipOrder': ['Cooking', 'Music'],
            'videos': [
                {
                    'id': 'vid1', 'title': 'Campfire Soup', 'channel': 'Chef',
                    'dur': 125, 'size': 16, 'tags': ['Cooking'], 'is_audio': False,
                    'src': 'videos/vid1.mp4', 'thumb': '', 'subs': ['en'],
                    'subTracks': [{'lang': 'en', 'label': 'English', 'file': 'subs/vid1.en.vtt'}],
                    'desc': 'How to cook soup offline.',
                },
                {
                    'id': 'aud1', 'title': 'Folk Song', 'channel': 'Band',
                    'dur': 180, 'size': 10, 'tags': ['Music'], 'is_audio': True,
                    'src': 'videos/aud1.m4a', 'thumb': '', 'subs': [], 'subTracks': [],
                    'desc': 'Acoustic recording.',
                },
            ],
        }
        _build_zim(self.zdir / 'lilith_demo.zim', 'Lilith Test Channel', {
            'index.html': '<html><body><div id="grid"></div><script src="app.js"></script></body></html>',
            'app.js': '// spa',
            'style.css': '',
            'manifest.json': json.dumps(lilith_man),
            'data.js': 'window.MANIFEST=' + json.dumps(lilith_man) + ';',
            'v/vid1.html': '<html><body>Campfire</body></html>',
            'v/aud1.html': '<html><body>Folk</body></html>',
            'videos/vid1.mp4': b'0123456789ABCDEF',
            'videos/映画.mp4': b'video',
            'subs/字幕.srt': '1\n00:00:00,200 --> 00:00:01,200\nHello.\n',
            'videos/aud1.m4a': b'ABCDEFGHIJ',
            'subs/vid1.en.vtt': 'WEBVTT\nKind: captions\n\n00:00:00.000 --> 00:00:02.000 align:start position:0%\nHello<00:00:00.500><c> soup</c>\n',
        })

        # 2. Luna M5 Documents (PDF + CBZ + HTML with script XSS)
        pdf_bytes = _make_sample_pdf()
        cbz_bytes = _make_sample_cbz()
        docs_man = {
            'title': 'Luna Docs Shelf',
            'ui_theme': 'kindle',
            'categories': ['PDF Books', 'Comics', 'Web'],
            'pages': [
                {
                    'slug': 'manual', 'title': 'Field Manual', 'author': 'Author A',
                    'format': 'PDF', 'pages_count': 2, 'size_mb': 0.1,
                    'href': 'articles/manual.html', 'download_href': 'books/manual.pdf',
                    'categories': ['PDF Books'], 'excerpt': 'Field guide',
                },
                {
                    'slug': 'manga1', 'title': 'Sample Comic', 'author': '',
                    'format': 'CBZ', 'pages_count': 2, 'size_mb': 0.1,
                    'href': 'articles/manga1.html', 'download_href': 'books/manga1.cbz',
                    'categories': ['Comics'], 'excerpt': '2 comic pages',
                },
                {
                    'slug': 'wiki1', 'title': 'Safe Article', 'author': '',
                    'format': 'MD', 'pages_count': 0, 'size_mb': 0.01,
                    'href': 'articles/wiki1.html', 'download_href': '',
                    'categories': ['Web'], 'excerpt': 'Article body',
                },
            ],
        }
        _build_zim(self.zdir / 'luna_docs.zim', 'Luna Docs Shelf', {
            'index.html': '<html><body><div id="catalog"></div></body></html>',
            'app.js': '// spa',
            'style.css': '',
            'data.js': 'window.LUNA_MANIFEST=' + json.dumps(docs_man) + ';',
            'books/manual.pdf': pdf_bytes,
            'books/manga1.cbz': cbz_bytes,
            'articles/manual.html': '<html><body><iframe src="../books/manual.pdf"></iframe></body></html>',
            'articles/manga1.html': '<html><body>Comic</body></html>',
            'articles/wiki1.html': (
                '<html><head><title>Safe Article</title></head><body>'
                '<script>alert("xss")</script>'
                '<p onclick="evil()">Hello <b>Reader</b></p>'
                '<a href="javascript:alert(1)">BadLink</a>'
                '<a href="../books/manual.pdf">OpenPDF</a>'
                '<noscript><img src="../books/pic.png" alt="FallbackImg"></noscript>'
                '</body></html>'
            ),
        })

        # 3. Luna M6 Movies ZIM
        movies_man = {
            'title': 'Offline Cinema',
            'template': 'movie_cinema',
            'ui_theme': 'cinema',
            'count': 1,
            'genres': ['Sci-Fi'],
            'movies': [{
                'id': 'm1', 'slug': 'demo_film', 'title': 'Demo Film', 'year': '1999',
                'genres': ['Sci-Fi'], 'duration_sec': 600, 'resolution': '720p',
                'size': 12, 'src': 'media/demo_film.mp4', 'mime': 'video/mp4',
                'thumb': '', 'subTracks': [
                    {'lang': 'und', 'label': 'luna_up_abc123', 'file': 'subs/demo_film.1.und.vtt'},
                    {'lang': 'en', 'label': 'English', 'file': 'subs/demo_film.2.en.vtt'},
                ], 'synopsis': 'Offline movie test.',
            }],
        }
        _build_zim(self.zdir / 'luna_movies.zim', 'Offline Cinema', {
            'index.html': '<html><body><section id="catalog"></section></body></html>',
            'app.js': '// spa',
            'style.css': '',
            'manifest.json': json.dumps(movies_man),
            'data.js': 'window.LUNA_MOVIE_MANIFEST=' + json.dumps(movies_man) + ';',
            'media/demo_film.mp4': b'MOVIEBYTES12',
            'subs/demo_film.1.und.vtt': 'WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n{\\an8}Track One Line\n',
            'subs/demo_film.2.en.vtt': 'WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nEnglish Subtitle Line\n',
        })

        self.srv = TerraLiteServer(host='127.0.0.1', port=0, only_dir=str(self.zdir), kiwix_port=8443)
        self.port = self.srv.start(blocking=False)
        self.base = f'http://127.0.0.1:{self.port}'
        self.addCleanup(self.srv.stop)

    def _assert_no_js(self, html_bytes):
        low = html_bytes.lower()
        self.assertNotIn(b'<script', low, 'Terra Lite HTML must contain zero <script> tags')

    def test_home_and_lilith_video_audio_and_range_streaming(self):
        code, hdrs, body = _http_get(f'{self.base}/')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'Lilith Test Channel', body)
        self.assertIn(b'Luna Docs Shelf', body)
        self.assertIn(b'Offline Cinema', body)
        self.assertIn(b'Full Kiwix (JS)', body)
        self.assertIn("script-src 'none'", hdrs.get('Content-Security-Policy', ''))

        # Lilith catalog & watch pages (video + audio)
        code, _, body = _http_get(f'{self.base}/z/lilith_demo/')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'Campfire Soup', body)
        self.assertIn(b'Folk Song', body)

        code, _, body = _http_get(f'{self.base}/z/lilith_demo/watch/vid1')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'<video controls', body)
        self.assertIn(b'/z/lilith_demo/vtt/subs/vid1.en.vtt', body)
        self.assertIn(b'Subtitles / CC:', body)

        # Clean TV-compatible VTT strips YouTube <c> / timestamp / align noise
        code, hdrs, vtt = _http_get(f'{self.base}/z/lilith_demo/vtt/subs/vid1.en.vtt')
        self.assertEqual(code, 200)
        self.assertIn('text/vtt', hdrs.get('Content-Type', ''))
        self.assertIn(b'Hello soup', vtt)
        self.assertNotIn(b'<c>', vtt)
        self.assertNotIn(b'align:start', vtt)

        # Subtitle Off mode emits no <track>
        code, _, body = _http_get(f'{self.base}/z/lilith_demo/watch/vid1?sub=off')
        self.assertEqual(code, 200)
        self.assertNotIn(b'<track ', body)

        code, _, body = _http_get(f'{self.base}/z/lilith_demo/watch/aud1')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'<audio controls', body)

        # HTTP 206 Partial Content streaming + HEAD + 416
        code, hdrs, data = _http_get(f'{self.base}/z/lilith_demo/raw/videos/vid1.mp4', headers={'Range': 'bytes=2-5'})
        self.assertEqual(code, 206)
        self.assertEqual(data, b'2345')
        self.assertEqual(hdrs.get('Content-Range'), 'bytes 2-5/16')
        self.assertEqual(hdrs.get('Accept-Ranges'), 'bytes')

        code, hdrs, data = _http_get(f'{self.base}/z/lilith_demo/raw/videos/vid1.mp4', headers={'Range': 'bytes=-4'})
        self.assertEqual(code, 206)
        self.assertEqual(data, b'CDEF')

        code, hdrs, data = _http_get(f'{self.base}/z/lilith_demo/raw/videos/vid1.mp4', headers={'Range': 'bytes=999-1000'})
        self.assertEqual(code, 416)

        code, hdrs, data = _http_get(f'{self.base}/z/lilith_demo/raw/videos/vid1.mp4', method='HEAD')
        self.assertEqual(code, 200)
        self.assertEqual(data, b'')
        self.assertEqual(hdrs.get('Content-Length'), '16')

        # M3U playlist
        code, hdrs, m3u = _http_get(f'{self.base}/z/lilith_demo/playlist.m3u')
        self.assertEqual(code, 200)
        self.assertIn(b'#EXTM3U', m3u)
        self.assertIn(b'/z/lilith_demo/raw/videos/vid1.mp4', m3u)

    def test_luna_movies_catalog_and_player(self):
        code, _, body = _http_get(f'{self.base}/z/luna_movies/')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'Demo Film', body)
        self.assertIn(b'2 sub(s)', body)

        # Default selects English track from subTracks
        code, _, body = _http_get(f'{self.base}/z/luna_movies/movie/demo_film')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'<video controls', body)
        self.assertIn(b'/z/luna_movies/raw/media/demo_film.mp4', body)
        self.assertIn(b'/z/luna_movies/vtt/subs/demo_film.2.en.vtt', body)
        self.assertIn(b'Subtitles / CC:', body)

        # Switch to track 0 (?sub=0) & verify ASS {\an8} tag stripped in /vtt/
        code, _, body = _http_get(f'{self.base}/z/luna_movies/movie/demo_film?sub=0&tr=1')
        self.assertEqual(code, 200)
        self.assertIn(b'/z/luna_movies/vtt/subs/demo_film.1.und.vtt', body)
        self.assertIn(b'Track One Line', body)
        self.assertNotIn(b'\\an8', body)

        code, _, vtt = _http_get(f'{self.base}/z/luna_movies/vtt/subs/demo_film.1.und.vtt')
        self.assertEqual(code, 200)
        self.assertIn(b'Track One Line', vtt)
        self.assertNotIn(b'\\an8', vtt)

    def test_pdf_server_rendering_text_mode_and_comic_pagination(self):
        code, _, body = _http_get(f'{self.base}/z/luna_docs/')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'Read PDF (Pages)', body)
        self.assertIn(b'Read Comic (1 Page/View)', body)

        # PDF page viewer (image mode)
        code, _, body = _http_get(f'{self.base}/z/luna_docs/pdf/books/manual.pdf?page=1')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'Page 1 / 2', body)
        self.assertIn(b'/z/luna_docs/pdf-img/books/manual.pdf?page=1', body)

        # Rendered JPEG bytes from PyMuPDF
        code, hdrs, jpg = _http_get(f'{self.base}/z/luna_docs/pdf-img/books/manual.pdf?page=1&w=640')
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get('Content-Type'), 'image/jpeg')
        self.assertTrue(jpg.startswith(b'\xff\xd8\xff'), 'Expected JPEG signature')

        # PDF Text Mode
        code, _, body = _http_get(f'{self.base}/z/luna_docs/pdf/books/manual.pdf?page=2&mode=text')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'Second Page Content Here', body)

        # Comic 1-page-at-a-time viewer
        code, _, body = _http_get(f'{self.base}/z/luna_docs/comic/books/manga1.cbz?page=1')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'Page 1 / 2', body)

        code, hdrs, png = _http_get(f'{self.base}/z/luna_docs/comic-img/books/manga1.cbz?page=2')
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get('Content-Type'), 'image/png')
        self.assertTrue(png.startswith(b'\x89PNG'))

    def test_html_sanitization_security_and_files_explorer(self):
        code, _, body = _http_get(f'{self.base}/z/luna_docs/page/articles/wiki1.html')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertNotIn(b'alert("xss")', body)
        self.assertNotIn(b'onclick', body)
        self.assertNotIn(b'javascript:', body)
        self.assertIn(b'/z/luna_docs/pdf/books/manual.pdf', body)
        # Noscript fallback image unwrapped
        self.assertIn(b'FallbackImg', body)

        # Text-only mode strips <img>
        code, _, body = _http_get(f'{self.base}/z/luna_docs/page/articles/wiki1.html?img=0')
        self.assertEqual(code, 200)
        self.assertNotIn(b'<img ', body)

        # Path traversal blocked
        code, _, _ = _http_get(f'{self.base}/z/luna_docs/raw/..%2F..%2Fwindows%2Fwin.ini')
        self.assertEqual(code, 404)

        # Universal File Explorer + filter
        code, _, body = _http_get(f'{self.base}/z/luna_docs/files/?type=pdf')
        self.assertEqual(code, 200)
        self._assert_no_js(body)
        self.assertIn(b'books/manual.pdf', body)

    def test_unicode_download_headers(self):
        for endpoint, name, saved in [('raw/videos', '映画.mp4', '映画.mp4'),
                                      ('vtt/subs', '字幕.srt', '字幕.vtt')]:
            with self.subTest(name=name):
                path = urllib.parse.quote(name)
                code, headers, data = _http_get(f'{self.base}/z/lilith_demo/{endpoint}/{path}?dl=1')
                self.assertEqual(code, 200)
                self.assertTrue(data)
                disp = headers['Content-Disposition']
                self.assertTrue(disp.isascii())
                self.assertIn("filename*=UTF-8''" + urllib.parse.quote(saved), disp)

    def test_pdf_text_fallback_without_pymupdf(self):
        with patch.dict(sys.modules, {'pymupdf': None}):
            url = f'{self.base}/z/luna_docs/pdf/books/manual.pdf?page=2'
            code, _, body = _http_get(url)
            self.assertEqual(code, 200)
            self.assertIn(b'Second Page Content Here', body)
            self.assertIn(b'Download PDF', body)
            self.assertNotIn(b'/pdf-img/', body)
            self.assertNotIn(b'>Page Image</a>', body)

    def test_pdf_concurrent_render_and_cache(self):
        url = f'{self.base}/z/luna_docs/pdf-img/books/manual.pdf?page=2&w=640'
        original = lite._pdf_render_page_jpeg

        def render(view, **kwargs):
            self.assertIsInstance(view, memoryview)
            time.sleep(0.08)  # Give the other handlers time to observe a cold cache.
            return original(view, **kwargs)

        with patch.object(lite, '_pdf_render_page_jpeg', side_effect=render) as renderer:
            with ThreadPoolExecutor(max_workers=5) as pool:
                results = list(pool.map(_http_get, [url] * 5))
            self.assertTrue(all(code == 200 for code, _, _ in results))
            self.assertEqual(len({body for _, _, body in results}), 1)
            self.assertEqual(renderer.call_count, 1)
            self.srv.registry.refresh(force=True)
            self.assertEqual(_http_get(url)[0], 200)
            self.assertEqual(renderer.call_count, 2)

    def test_pdf_limits_and_large_page(self):
        import pymupdf
        from PIL import Image
        with patch.dict(os.environ, {'ZIMS_LOW_MEMORY': '1'}):
            registry = lite.ZimRegistry()
            self.assertTrue(registry.low_memory)
            self.assertEqual(registry.pdf_cache._max_bytes, 4 * 1024**2)
        with pymupdf.open() as doc:
            doc.new_page(width=6000, height=12000)
            pdf = doc.tobytes()
        with memoryview(pdf) as view:
            jpg = lite._pdf_render_page_jpeg(view, target_width=1600, low_memory=True)
        with Image.open(io.BytesIO(jpg)) as im:
            self.assertEqual(im.format, 'JPEG')
            self.assertLessEqual(im.width * im.height, 2_000_000)
            self.assertEqual(im.height, 2 * im.width)

    def test_unusual_numeric_inputs(self):
        # A non-decimal digit and an overlong integer should not drop the HTTP connection.
        url = f'{self.base}/z/luna_docs/pdf/books/manual.pdf?page=%C2%B2&w=' + '9' * 4500
        code, _, body = _http_get(url)
        self.assertEqual(code, 200)
        self.assertIn(b'Page 1 / 2', body)
        code, _, _ = _http_get(f'{self.base}/z/lilith_demo/raw/videos/vid1.mp4',
                               headers={'Range': 'bytes=' + '9' * 4500 + '-'})
        self.assertEqual(code, 416)

    def test_vtt_rejects_oversized_entry(self):
        with patch.object(lite, 'MAX_CATALOG_BYTES', 8):
            code, _, body = _http_get(f'{self.base}/z/lilith_demo/vtt/videos/vid1.mp4')
            self.assertEqual(code, 413)
            self.assertIn(b'too large', body.lower())

    def test_real_zims_if_present(self):
        real_movies = ROOT / 'ZIM_Library' / 'offline_movies.zim'
        if not real_movies.is_file():
            self.skipTest('No real ZIM_Library/offline_movies.zim present')
        srv = TerraLiteServer(host='127.0.0.1', port=0, only_dir=str(real_movies.parent))
        port = srv.start(blocking=False)
        try:
            code, _, body = _http_get(f'http://127.0.0.1:{port}/z/offline_movies/')
            self.assertEqual(code, 200)
            self._assert_no_js(body)
            self.assertIn(b'Jurassic Park', body)
            self.assertIn(b'11 sub(s)', body)
            code, _, mbody = _http_get(f'http://127.0.0.1:{port}/z/offline_movies/movie/jurassic_park')
            self.assertEqual(code, 200)
            self._assert_no_js(mbody)
            self.assertIn(b'Subtitles / CC:', mbody)
            self.assertIn(b'/z/offline_movies/vtt/subs/jurassic_park.', mbody)
        finally:
            srv.stop()


if __name__ == '__main__':
    unittest.main()

import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from libzim.reader import Archive

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'luna'))
from engines.m2_warc_mirror import warc_mirror as mirror


class CrawlScope(unittest.TestCase):
    def setUp(self):
        hits = self.hits = []
        class Site(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                mime, body = {
                    '/robots.txt': ('text/plain', 'User-agent: *\nDisallow: /blocked\nSitemap: http://%s/custom-map.xml\n' % self.headers['Host']),
                    '/docs/': ('text/html', '<title>Docs</title><link rel="stylesheet" href="/style.css">'
                               '<a href="/docs/page">Page</a><a href="/other">Other</a>'
                               '<a href="/blocked">Blocked</a><a href="/book.pdf">Book</a><script>fetch("/api")</script>'),
                    '/style.css': ('text/css', 'body{color:navy}'),
                    '/book.pdf': ('application/pdf', '%PDF-1.4 sample'),
                    '/custom-map.xml': ('application/xml', '<urlset><url><loc>http://%s/map</loc></url></urlset>' % self.headers['Host']),
                }.get(self.path, ('text/html', '<title>Child</title><p>Example</p>'))
                self.send_response(200)
                self.send_header('Content-Type', mime)
                self.end_headers()
                self.wfile.write(body.encode())
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Site)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.root = f'http://127.0.0.1:{server.server_port}'
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.multiple(mirror, WORKSPACES=self.tmp, OUT_DIR=self.tmp))
        client = mirror.CrawlClient
        self.enterContext(patch.object(mirror, 'CrawlClient', side_effect=lambda **kw:
            client(dict(delay_sec=0, respect_robots=True, proxy_chain='', proxy=''), **kw)))

    def crawl(self, full, path='/docs/', depth=1):
        self.hits.clear()
        build = mirror.build_full_site_mirror if full else mirror.build_polite_mirror
        slug = 'full' if full else 'section'
        build(self.root+path, slug, 'Docs', max_depth=depth, enable_ftindex=False, log=lambda *_: None)
        self.assertTrue(Archive(str(Path(self.tmp, slug+'.zim'))).entry_count)

    def test_links_and_scripts(self):
        for full in (False, True):
            with self.subTest(full=full):
                self.crawl(full)
                self.assertIn('/docs/page', self.hits)
                self.assertIn('/style.css', self.hits)
                self.assertNotIn('/api', self.hits)
                self.assertEqual('/blocked' in self.hits, full)
                self.assertEqual('/other' in self.hits, full)
                self.assertEqual('/map' in self.hits, full)
                self.assertEqual('/custom-map.xml' in self.hits, full)

    def test_seed_only(self):
        for full in (False, True):
            with self.subTest(full=full):
                self.crawl(full, depth=0)
                self.assertIn('/style.css', self.hits)
                self.assertFalse(set(self.hits) & {'/map', '/other', '/docs/page', '/book.pdf'}, self.hits)

    def test_robots_sitemap_only(self):
        for full in (False, True):
            with self.subTest(full=full):
                self.crawl(full, '/blocked')
                self.assertIn('/blocked', self.hits)


if __name__ == '__main__':
    unittest.main()

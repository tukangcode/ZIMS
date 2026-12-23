"""Local capability fixtures exercising the real crawl/WARC stages.

Only the terminal libzim packager is mocked. Tests document limits, not claims
of live third-party site compatibility.
"""
import gzip
import sys
import tempfile
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'luna'))
from engines.m2_warc_mirror import warc_mirror as m

PAGES = {
    '/robots.txt': ('text/plain', 'User-agent: *\nAllow: /'),
    '/docs/': ('text/html', '<title>Static docs</title><a href="/docs/ssr">Article</a>'
                           '<link rel="stylesheet" href="/style.css"><img src="/image.png">'),
    '/docs/ssr': ('text/html', '<title>SSR</title><h1>Server rendered text</h1>'),
    '/style.css': ('text/css', 'body{background:url(/image.png)}'),
    '/image.png': ('image/png', 'fixture-image-data'),
    '/spa': ('text/html', '<title>SPA</title><div id="root"></div><script src="/bundle.js"></script>'),
    '/bundle.js': ('application/javascript', 'fetch("/api/data").then(r=>r.json())'),
    '/api/data': ('application/json', '{"article":"API only text"}'),
    '/documents/': ('text/html', '<title>PDF Library</title><a href="/book.pdf">Book</a>'),
    '/book.pdf': ('application/pdf', '%PDF-1.4 fixture'),
}


class WarcCapabilities(unittest.TestCase):
    def setUp(self):
        hits=self.hits=[]
        class Site(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if self.path not in PAGES:
                    self.send_error(404); return
                ct,data=PAGES[self.path]
                self.send_response(200)
                self.send_header('Content-Type', ct)
                self.end_headers()
                self.wfile.write(data.encode())
            def log_message(self,*args): pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Site)
        Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.root=f'http://127.0.0.1:{server.server_port}'
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(m,WORKSPACES=str(self.tmp),OUT_DIR=str(self.tmp)))
        client=m.CrawlClient
        self.enterContext(patch.object(m,'CrawlClient',side_effect=lambda **kw:
            client(dict(delay_sec=0,bypass_antibot=False,retry_max=0,proxy_chain='',proxy='',respect_robots=True),**kw)))
        self.pack=self.enterContext(patch.object(m,'package_workspace_to_zim',return_value={}))

    def crawl(self,path,slug,full=False,**kwargs):
        fn=m.build_full_site_mirror if full else m.build_polite_mirror
        if full: kwargs.setdefault('use_sitemap',False)
        result=fn(self.root+path,slug,slug,max_depth=1,max_pages=5,delete_warc_cache=False,
                  enable_ftindex=False,log=lambda *_:None,**kwargs)
        self.assertTrue(self.pack.called)
        return result

    def files(self,slug):
        ws=self.tmp/slug
        return {p.relative_to(ws).as_posix():p.read_bytes() for p in ws.rglob('*') if p.is_file()}

    def test_static_ssr_assets_and_rewritten_links(self):
        res=self.crawl('/docs/','docs')
        self.assertEqual(res['pages'],2)
        files=self.files('docs')
        page=files['site/127.0.0.1/docs/index.html']
        self.assertIn(b'href="ssr.html"',page)
        self.assertIn(b'../style.css',page)
        self.assertIn(b'Server rendered text',files['site/127.0.0.1/docs/ssr.html'])
        self.assertIn('site/127.0.0.1/image.png',files)
        self.assertTrue(Path(res['warc_path']).is_file())

    def test_spa_shell_is_not_full_archive(self):
        res=self.crawl('/spa','spa',full=True)
        self.assertEqual(res['pages'],1)
        self.assertIn('/bundle.js',self.hits)
        self.assertNotIn('/api/data',self.hits)
        self.assertFalse(any(b'API only text' in v for v in self.files('spa').values()))

    def test_pdf_link_only_full_mirror(self):
        res=self.crawl('/documents/','library',full=True,include_pdfs=True)
        self.assertIn('/book.pdf',self.hits)
        self.assertIn('site/127.0.0.1/book.pdf',self.files('library'))

    def test_wacz_import_supported_records_only(self):
        warc=self.tmp/'input.warc.gz'
        m._write_warcinfo(str(warc))
        m._write_warc_response(str(warc),self.root+'/ok',200,'text/html',b'<title>OK</title>')
        m._write_warc_response(str(warc),self.root+'/redirect',302,'text/html',b'redirect')
        m._write_warc_response(str(warc),self.root+'/partial.mp4',206,'video/mp4',b'partial')
        m._append_warc_record(str(warc), [('WARC-Type','revisit'),('WARC-Target-URI',self.root+'/revisit')],b'')
        wacz=self.tmp/'input.wacz'
        with zipfile.ZipFile(wacz,'w') as z: z.write(warc,'archive/capture.warc.gz')
        res=m.build_from_warc(str(wacz),'wacz','WACZ',delete_warc_cache=False,log=lambda *_:None)
        self.assertEqual(res['resources'],1)
        files=self.files('wacz')
        self.assertIn('site/127.0.0.1/ok.html',files)
        self.assertFalse(any('partial' in f or 'redirect' in f or 'revisit' in f for f in files))

    def test_json_resource_without_extension_current_limit(self):
        warc=self.tmp/'api.warc.gz'
        m._write_warc_response(str(warc),self.root+'/api/data',200,'application/json',b'{"article":"text"}')
        dest=self.tmp/'raw'; dest.mkdir()
        with gzip.open(warc,'rb') as stream:
            self.assertEqual(m._extract_warc_stream(stream,str(dest),{},[]),1)
        # Current converter uses .html fallback for extensionless JSON; not replay-safe.
        self.assertTrue((dest/'site/127.0.0.1/api/data.html').is_file())


if __name__ == '__main__':
    unittest.main()

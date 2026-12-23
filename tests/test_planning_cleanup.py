import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / 'luna'))
from lilith import pipeline as p
from lilith import server as lserver
from engines.m2_warc_mirror import estimator


class Cleanup(unittest.TestCase):
    def test_selected_online_cache_only(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(p,'WORKSPACES',tmp):
            ws=Path(p.prepare_workspace('cleanup'))
            vid='abcdefghijk'; other='12345678901'; local='loc_1234567890'
            original=Path(tmp,'original.mp4'); original.write_bytes(b'original')
            p.save_workspace_plan(str(ws),'Title','',[dict(id=vid),dict(id=other),dict(id=local,local_path=str(original))],[])
            for d in ('comments','v'): (ws/d).mkdir(exist_ok=True)
            for d,suffix in [('videos','.mp4'),('src','.info.json'),('meta','.comments.json'),('subs','.en.vtt'),('thumbs','.jpg'),('v','.html'),('comments','.json')]:
                (ws/d/(vid+suffix)).write_bytes(b'cached')
            for key in (other,local):(ws/'videos'/(key+'.mp4')).write_bytes(b'keep')
            (ws/'manifest.json').write_text('{}'); (ws/'data.js').write_text('metadata')
            out=Path(tmp,'archive.zim');out.write_bytes(b'archive')
            r=p.clean_archived_cache(str(ws),[vid,local,'../../bad'])
            self.assertGreaterEqual(r['removed'],9)
            self.assertFalse((ws/'videos'/(vid+'.mp4')).exists())
            self.assertFalse((ws/'comments'/(vid+'.json')).exists())
            self.assertTrue((ws/'videos'/(other+'.mp4')).exists())
            self.assertTrue((ws/'videos'/(local+'.mp4')).exists())
            self.assertEqual(original.read_bytes(),b'original')
            self.assertEqual(out.read_bytes(),b'archive')
            self.assertEqual({x['id'] for x in p.load_workspace_plan(str(ws))['videos']},{other,local})
            stop=threading.Event();stop.set()
            p.clean_archived_cache(str(ws),[other],stop)
            self.assertTrue((ws/'videos'/(other+'.mp4')).exists())

    def test_cleanup_only_after_success_and_countdown_cancel(self):
        vid='abcdefghijk'
        manifest=dict(count=1,chipOrder=[],videos=[dict(id=vid)])
        result=dict(size=4000,items=3,path='sample.zim')
        for mode in ('keep','now','countdown','failure'):
            with self.subTest(mode=mode), patch.object(lserver,'JOB',lserver._fresh_job()),                  patch.object(lserver,'STOP_EVENT',threading.Event()),                  patch.object(p,'build_manifest',return_value=manifest),                  patch.object(p,'build_zim',return_value=result) as build,                  patch.object(p,'clean_archived_cache',return_value=dict(freed=1,removed=1,errors=[],cancelled=False)) as clean:
                if mode=='failure':build.side_effect=RuntimeError('invalid archive')
                call=lambda:lserver._finish_manifest_and_zim('ws','sample','Title','',[dict(id=vid)],[],{},options={'cleanup_mode':'now' if mode=='failure' else mode})
                if mode=='failure':
                    with self.assertRaises(RuntimeError):call()
                elif mode=='countdown':
                    def keep(seconds):lserver.STOP_EVENT.set();return True
                    with patch.object(lserver.STOP_EVENT,'wait',side_effect=keep):call()
                    self.assertEqual(lserver.JOB['cleanup']['state'],'kept')
                else:call()
                self.assertEqual(clean.call_count,1 if mode=='now' else 0)
                if mode!='failure':self.assertEqual(lserver.JOB['state'],'done')


class LibraryEstimate(unittest.TestCase):
    def test_exact_and_bounded(self):
        def short(cmd,stop_event,line_cb):
            for i in range(10):line_cb(json.dumps({'id':str(i).zfill(11),'duration':60,'playlist_count':10}))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=short):
            r=p.estimate_youtube_library('@sample/videos',quality='360p')
            self.assertTrue(r['complete']);self.assertEqual(r['observed'],10)
            self.assertEqual(r['known_seconds'],600);self.assertGreater(r['size_bytes'][1],0)
        def large(cmd,stop_event,line_cb):
            self.assertIn('1:101',cmd)
            for i in range(10000):line_cb(json.dumps({'id':str(i).zfill(11),'duration':None}))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=large):
            r=p.estimate_youtube_library('@sample/videos',cap=100)
            self.assertFalse(r['complete']);self.assertEqual(r['observed'],100)
            self.assertIsNone(r['provider_total']);self.assertIsNone(r['size_bytes'])


class SiteEstimate(unittest.TestCase):
    def test_sitemap_and_depth(self):
        hits=[]
        class Site(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                hits.append(self.path)
                pages={
                    '/robots.txt':('text/plain','User-agent: *\nDisallow: /docs/next\nSitemap: http://'+self.headers['Host']+'/map.xml'),
                    '/map.xml':('application/xml','<urlset>'+''.join('<url><loc>http://'+self.headers['Host']+x+'</loc></url>' for x in ('/docs/','/docs/next','/docs/deeper','/outside'))+'</urlset>'),
                    '/docs/':('text/html','<title>Docs</title><a href="/docs/next">Next</a><a href="/outside">Other</a><img src="/asset.png">'),
                    '/docs/next':('text/html','<title>Next</title><a href="/docs/deeper">Deeper</a>'),
                    '/docs/deeper':('text/html','<title>Done</title>'),
                }
                if self.path not in pages:self.send_error(404);return
                kind,body=pages[self.path];self.send_response(200);self.send_header('Content-Type',kind);self.end_headers();self.wfile.write(body.encode())
        with ThreadingHTTPServer(('127.0.0.1',0),Site) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                url=f'http://127.0.0.1:{server.server_port}/docs/'
                client=estimator.CrawlClient
                with patch.object(estimator,'CrawlClient',side_effect=lambda cfg,**kw:client(dict(cfg,delay_sec=0,proxy='',proxy_chain=''),**kw)):
                    r=estimator.estimate_site(url,limit=2)
                self.assertEqual(r['sitemap_urls'],3)
                self.assertEqual(r['sampled_pages'],2)
                self.assertEqual(r['sample_depth'],1)
                self.assertGreaterEqual(r['suggested_depth'],2)
                self.assertTrue(r['more_links'])
                self.assertIn('/docs/next',hits)
                self.assertNotIn('/asset.png',hits)
                self.assertNotIn('/outside',hits)
            finally:server.shutdown()

if __name__=='__main__':
    unittest.main()

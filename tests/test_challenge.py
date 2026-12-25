"""Exercise the real Luna HTTP job API, challenge handling, and ZIM packager."""
import copy
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from libzim.reader import Archive
_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / 'luna'))
from core import config
from core.crawl_net import CrawlClient, ChallengeError
from engines.m2_warc_mirror import warc_mirror as mirror
from luna import server as luna


class ChallengeWorkflow(unittest.TestCase):
    def setUp(self):
        self.hits = []
        self.released = threading.Event()
        case = self

        class Site(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                case.hits.append((self.path, self.headers.get('User-Agent')))
                status = 200
                kind = 'text/html'
                if self.path == '/robots.txt':
                    kind, body = 'text/plain', 'User-agent: *\nDisallow: /private\n'
                elif self.path == '/docs/':
                    body = '<title>Docs</title><a href="/docs/held">Next</a><a href="/private">Private</a>'
                elif self.path in ('/docs/held', '/challenge200') and not case.released.is_set():
                    status = 200 if self.path == '/challenge200' else 403
                    body = '<title>Just a moment...</title>Checking your browser'
                else:
                    body = '<title>Authorized page</title><p>Page saved.</p>'
                self.send_response(status)
                self.send_header('Content-Type', kind)
                self.end_headers()
                self.wfile.write(body.encode())

        self.root = self.start_server(Site)
        self.api = self.start_server(luna.H)
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cfg = copy.deepcopy(config.DEFAULT_CONFIG)
        cfg['crawl'].update(respect_robots=True, delay_sec=0, proxy='', proxy_chain='',
                            retry_max=2, challenge_plugin='session_handoff')
        self.enterContext(patch.object(config, 'load_config', return_value=cfg))
        self.enterContext(patch.multiple(mirror, WORKSPACES=str(self.tmp), OUT_DIR=str(self.tmp)))
        self.enterContext(patch.multiple(config, WORKSPACES=str(self.tmp), OUT_DIR=str(self.tmp)))
        luna.STOP_EVENT.clear()
        luna.RESUME_EVENT.clear()
        with luna.JOB_LOCK:
            luna.JOB.clear()
            luna.JOB.update(luna._fresh_job())
        self.addCleanup(self.cancel_if_active)

    def start_server(self, handler):
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_port}'

    def request(self, route, data=None, status=200, origin=None):
        headers = {'X-ZMK-Requested-With':'1','Content-Type':'application/json'}
        if origin: headers['Origin']=origin
        req=urllib.request.Request(self.api+'/api/'+route,
                                   data=json.dumps(data).encode() if data is not None else None,
                                   headers=headers)
        try:
            res=urllib.request.urlopen(req,timeout=4)
        except urllib.error.HTTPError as e:
            res=e
        with res:
            self.assertEqual(res.code,status)
            return json.load(res)

    def wait_for(self, expected, timeout=20):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            job=self.request('job')
            if job['state'] in expected:
                return job
            if job['state'] in ('done','cancelled','error'):
                self.fail(str(job))
            time.sleep(.05)
        self.fail('Timed out waiting for '+str(expected))

    def cancel_if_active(self):
        if luna.JOB['state'] in ('paused','running'):
            luna.STOP_EVENT.set()
            deadline=time.monotonic()+5
            while luna.JOB['state'] in ('paused','running') and time.monotonic()<deadline:
                time.sleep(.05)

    def start_crawl(self):
        data=dict(url=self.root+'/docs/', slug='challenge', title='Challenge fixture',
                  max_pages=5,max_depth=1,ftindex=False,use_sitemap=False)
        self.assertTrue(self.request('m2/mirror',data)['started'])
        return data

    def test_pause_resume_and_archive(self):
        data=self.start_crawl()
        job=self.wait_for({'paused'})
        cid=job['challenge']['id']
        self.assertEqual(job['challenge']['status'],403)
        self.assertEqual([p for p,_ in self.hits].count('/docs/held'),1)
        # A second job cannot replace a paused one, and a stale/cross-origin retry is rejected.
        self.request('m2/mirror',data,status=409)
        self.request('job/resume',{'challenge_id':'stale'},status=409)
        self.request('job/resume',{'challenge_id':cid},status=403,origin='https://example.org')
        time.sleep(.15)
        self.assertEqual([p for p,_ in self.hits].count('/docs/held'),1)
        self.released.set()
        self.request('job/resume',{'challenge_id':cid})
        job=self.wait_for({'done'})
        self.assertIsNone(job['challenge'])
        self.assertEqual([p for p,_ in self.hits].count('/docs/held'),2)
        self.assertNotIn('/private',[p for p,_ in self.hits])
        self.assertTrue(Archive(str(self.tmp/'challenge.zim')).entry_count)
        self.request('job/resume',{'challenge_id':cid},status=409)

    def test_cancel_paused(self):
        self.start_crawl()
        self.wait_for({'paused'})
        self.request('cancel',{})
        job=self.wait_for({'cancelled'})
        self.assertIsNone(job['challenge'])
        self.assertEqual([p for p,_ in self.hits].count('/docs/held'),1)

    def test_denied_after_manual_retry(self):
        calls=[]
        client=CrawlClient(dict(challenge_plugin='session_handoff'),challenge_handler=lambda e:calls.append(e) or True)
        with self.assertRaises(ChallengeError):
            client.fetch(self.root+'/challenge200')
        self.assertEqual(len(calls),1)
        self.assertEqual([p for p,_ in self.hits].count('/challenge200'),2)
        self.assertEqual(len({ua for _,ua in self.hits}),1)

    def test_default_stops_without_retry(self):
        client=CrawlClient(dict(challenge_plugin='disabled'))
        with self.assertRaises(ChallengeError) as caught:
            client.fetch(self.root+'/docs/held')
        self.assertEqual(caught.exception.event['action'],'stop')
        self.assertEqual([p for p,_ in self.hits].count('/docs/held'),1)


if __name__ == '__main__':
    unittest.main()

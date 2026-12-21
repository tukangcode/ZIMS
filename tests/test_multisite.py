import json
import shutil
import subprocess
import tempfile
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from libzim.reader import Archive
from lilith import pipeline as p


class Multisite(unittest.TestCase):
    def test_import(self):
        url = 'https://vimeo.com/123456?ref=https://youtu.be/abcdefghijk'
        self.assertEqual(p.extract_video_id('https://youtu.be/abcdefghijk'), 'abcdefghijk')
        self.assertTrue(p.extract_video_id(url).startswith('g_'))
        data = json.dumps([dict(id='abcdefghijk', url=url), url])
        rows = p.parse_import_data(data, 'items.json')['videos']
        self.assertEqual([(r['id'], r['url']) for r in rows], [(p.extract_video_id(url), url)])
        with patch.object(p, '_run') as run:
            self.assertEqual(p.fetch_missing_metadata([rows[0]['id']])['resolved'], {})
            run.assert_not_called()

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('yt-dlp'), 'requires ffmpeg and yt-dlp')
    def test_direct_media(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(p, 'WORKSPACES', tmp):
            clip = Path(tmp, 'sample.mp4')
            subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=size=160x120',
                            '-f','lavfi','-i','sine','-t','1','-c:v','libx264','-c:a','aac',str(clip)], check=True)
            with ThreadingHTTPServer(('127.0.0.1',0), partial(SimpleHTTPRequestHandler,directory=tmp)) as server:
                Thread(target=server.serve_forever, daemon=True).start()
                try:
                    url = f'http://127.0.0.1:{server.server_port}/sample.mp4'
                    row = p.parse_import_data(url, 'urls.txt')['videos'][0]
                    vid = row['id']
                    self.assertEqual(p.list_videos(url)['videos'][0]['id'], vid)
                    self.assertIn(url, p.fetch_missing_metadata([url])['resolved'])
                    ws = p.prepare_workspace('sample')
                    p.fetch_video(vid, ws, source_url=row['url'])
                    p.build_manifest(ws, 'Sample', videos_spec=[row])
                    out = p.build_zim(str(Path(tmp,'demo.zim')), ws, 'Sample', 'sample')
                    self.assertTrue(Archive(out['path']).has_entry_by_path(f'videos/{vid}.mp4'))
                finally:
                    server.shutdown()

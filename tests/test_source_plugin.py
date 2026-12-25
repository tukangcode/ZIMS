"""Source adapter regression tests; no remote services or libzim required."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lilith import pipeline as p
from lilith.plugins import multisite as m

class SourcePlugin(unittest.TestCase):
    URL = 'https://vimeo.com/123'
    def test_ids_and_imports(self):
        self.assertEqual(p.extract_video_id('https://youtu.be/abcdefghijk'), 'abcdefghijk')
        self.assertEqual(p.extract_video_id('https://www.youtube.com/watch?v=abcdefghijk&t=1'), 'abcdefghijk')
        self.assertTrue(p.extract_video_id('https://example.org/?next=https://youtu.be/abcdefghijk').startswith('g_'))
        self.assertIsNone(p.extract_video_id('https://user:pass@example.org/video'))
        self.assertIsNone(p._normalize_video_entry(m.cache_id(self.URL)))
        for name, content in [('a.csv', self.URL+',Lesson,35'), ('a.txt',self.URL),
                              ('a.json',json.dumps([{'id':'abcdefghijk','url':self.URL}]))]:
            with self.subTest(name=name):
                row = p.parse_import_data(content,name)['videos'][0]
                self.assertEqual((row['id'],row['url']), (m.cache_id(self.URL),self.URL))

    def test_adapter_selection_and_listing(self):
        with patch.object(p,'_run_cancellable') as run:
            with self.assertRaisesRegex(ValueError, 'Multi-site'):
                p.list_videos(self.URL,source_plugin='youtube')
            with self.assertRaisesRegex(ValueError, 'YouTube'):
                p.list_videos('https://youtu.be/abcdefghijk',source_plugin='multisite')
            run.assert_not_called()
        def fake(cmd,stop_event,line_cb):
            self.assertIn('--no-flat-playlist',cmd)
            self.assertNotIn('--flat-playlist',cmd)
            self.assertIn('3:4',cmd)
            for row in [
                {'id':'abcdefghijk','webpage_url':self.URL,'title':'Lesson'},
                {'id':'abcdefghijk','webpage_url':'https://www.dailymotion.com/video/x1','title':'Other'},
                {'id':'x','url':'https://cdn.example.org/signed.mp4'},
                {'id':'live','webpage_url':'https://example.org/live','is_live':True},
                {'id':'drm','webpage_url':'https://example.org/drm','has_drm':True},
            ]:
                line_cb(json.dumps(row))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=fake):
            result=p.list_videos(self.URL,source_plugin='multisite',page=2,limit=2)
        self.assertEqual(result['source_plugin'],'multisite')
        self.assertEqual(len({v['id'] for v in result['videos']}),2)
        self.assertEqual(result['videos'][0]['url'],self.URL)

    def test_unsupported_entry_filters(self):
        for entry in [{'url': self.URL}, {'webpage_url': self.URL, 'is_live':True},
                      {'webpage_url':self.URL,'has_drm':True},
                      {'webpage_url':self.URL,'_type':'playlist'},
                      {'webpage_url':self.URL,'availability':'private'},
                      {'webpage_url':self.URL,'live_status':'is_upcoming'}]:
            self.assertIsNone(m.item_source(entry))
        self.assertEqual(m.item_source({'webpage_url':self.URL}), (m.cache_id(self.URL),self.URL))

    def test_youtube_default(self):
        def fake(cmd,stop_event,line_cb):
            self.assertIn('--flat-playlist',cmd)
            self.assertNotIn('--no-flat-playlist',cmd)
            line_cb(json.dumps({'id':'abcdefghijk','title':'Sample'}))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=fake) as run:
            result=p.list_videos('https://youtube.com/@sample',source_plugin='youtube')
        self.assertEqual(run.call_count,2)
        self.assertEqual(result['videos'][0]['id'],'abcdefghijk')
        self.assertEqual(result['count'],1)

    def test_metadata_uses_url(self):
        class R:
            returncode=0
            stdout='{"title":"Lecture"}'
        with patch.object(p,'_run',return_value=R()) as run:
            result=p.fetch_missing_metadata([self.URL,m.cache_id(self.URL)])
        self.assertEqual(result['resolved'][self.URL]['title'],'Lecture')
        self.assertEqual(result['failed'],[m.cache_id(self.URL)])
        self.assertEqual(run.call_args.args[0][-1],self.URL)
        self.assertNotIn('--ignore-no-formats-error',run.call_args.args[0])

    def test_no_youtube_fallback_for_generic_and_no_fake_url(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(p,'WORKSPACES',tmp):
            ws=p.prepare_workspace('test')
            url='https://example.org/youtube-lecture'
            vid=m.cache_id(url)
            with patch.object(p,'_run_cancellable',return_value=(1,'ERROR: HTTP 403')) as run:
                with self.assertRaisesRegex(RuntimeError,'403'):
                    p.fetch_video(vid,ws,source_url=url,log=lambda *_:None)
                self.assertEqual(run.call_count,1)
                self.assertEqual(run.call_args.args[0][-1],url)
                self.assertNotIn('--extractor-args',run.call_args.args[0])
                self.assertIn('--ignore-config',run.call_args.args[0])
            with self.assertRaisesRegex(ValueError,'Original HTTP'):
                p.fetch_video(vid,ws)

    @unittest.skipUnless(__import__('shutil').which('ffmpeg'), 'ffmpeg required')
    def test_ffmpeg_generic_video_and_manifest(self):
        import subprocess
        import shutil
        with tempfile.TemporaryDirectory() as tmp, patch.object(p,'WORKSPACES',tmp):
            source=Path(tmp,'fixture.mp4')
            subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=size=160x120',
                            '-f','lavfi','-i','sine','-t','1','-c:v','libx264','-c:a','aac',str(source)],check=True)
            real_run=p._run_cancellable
            def fake(cmd,stop_event=None,line_cb=None):
                if cmd[0]==p.YTDLP:
                    path=Path(cmd[cmd.index('-o')+1].replace('%(ext)s','mp4'))
                    shutil.copyfile(source,path)
                    path.with_suffix('.info.json').write_text(json.dumps(
                        {'title':'Fixture','duration':1,'vcodec':'avc1','acodec':'mp4a',
                         'ext':'mp4','uploader':'Fixture publisher'}))
                    return 0,''
                return real_run(cmd,stop_event,line_cb)
            row=p._normalize_video_entry(self.URL)
            ws=p.prepare_workspace('fixture')
            with patch.object(p,'_run_cancellable',side_effect=fake):
                result=p.fetch_video(row['id'],ws,source_url=row['url'],log=lambda *_:None)
            self.assertGreater(result['size'],2000)
            manifest=p.build_manifest(ws,'Sample',videos_spec=[row])
            self.assertEqual(manifest['videos'][0]['title'],'Fixture')
            self.assertEqual(p.load_workspace_plan(ws),None)
            p.save_workspace_plan(ws,'Sample','',[row],[])
            self.assertEqual(p.load_workspace_plan(ws)['videos'][0]['url'],self.URL)

    def test_server_dispatch(self):
        from lilith import server
        with patch.object(p,'list_videos',return_value={'videos':[]}) as listing:
            server._list_page({'url':self.URL,'source_plugin':'multisite'})
            self.assertEqual(listing.call_args.kwargs['source_plugin'],'multisite')
            self.assertFalse(server.LIST_JOB)
            server._list_page({'url':'https://youtube.com/@sample'})
            self.assertEqual(listing.call_args.kwargs['source_plugin'],'auto')


if __name__ == '__main__':
    unittest.main()

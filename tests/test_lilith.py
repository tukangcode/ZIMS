import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from lilith import pipeline as p
from libzim.reader import Archive


class Listing(unittest.TestCase):
    def test_channel_date_inclusive_and_video_resolution(self):
        def run(cmd,stop_event,line_cb=None):
            if '--no-playlist' in cmd:
                return 0,'UC'+'a'*22
            self.assertIn('/channel/UC'+'a'*22+'/',cmd[-1])
            self.assertNotIn('--flat-playlist',cmd)
            self.assertIn('20261217',cmd)
            self.assertIn('--break-on-reject',cmd)
            video='a' if cmd[-1].endswith('videos') else 'b'
            for digit,date in enumerate(['20261217','20261216',None]):
                line_cb(json.dumps(dict(id=video*10+str(digit),upload_date=date)))
            return 101,''
        with patch.object(p,'_run_cancellable',side_effect=run):
            d=p.list_videos('https://youtu.be/abcdefghijk',from_video=True,scope='since',since='2026-12-17')
            self.assertEqual(d['tab_counts'],dict(videos=1,shorts=1))
            self.assertEqual([v['source_tab'] for v in d['videos']],['videos','shorts'])
            self.assertEqual(len(d['warnings']),2)

    def test_all_ignores_page_and_separates_tabs(self):
        def run(cmd,stop_event,line_cb):
            self.assertIn('1:10001',cmd)
            self.assertIn('--flat-playlist',cmd)
            for i in range(151):
                line_cb(json.dumps(dict(id=str(i).zfill(11))))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=run):
            d=p.list_videos('@sample/shorts',scope='all',page=3,limit=10)
            self.assertEqual(d['tab_counts'],dict(shorts=151))
        with self.assertRaises(ValueError):
            p.list_videos('@sample',scope='since',since='2026-02-30')

    def test_exact_handle_recovery(self):
        def run(cmd,stop_event,line_cb):
            if cmd[-1].startswith('ytsearch'):
                line_cb(json.dumps(dict(channel_id='UC'+'x'*22,uploader_id='@other')))
                line_cb(json.dumps(dict(channel_id='UC'+'y'*22,uploader_id='@DEMO')))
            elif '/@demo/' in cmd[-1]:
                return 1,'ERROR: Failed to resolve url'
            else:
                self.assertIn('/channel/UC'+'y'*22+'/',cmd[-1])
                line_cb(json.dumps(dict(id='a'*11 if cmd[-1].endswith('videos') else 'b'*11)))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=run) as runner:
            result=p.list_videos('@demo',scope='all')
            self.assertEqual(result['tab_counts'],dict(videos=1,shorts=1))
            self.assertEqual(runner.call_count,4)

    def test_bad_handle_help(self):
        with patch.object(p,'_run_cancellable',return_value=(1,'ERROR: Failed to resolve url')):
            with self.assertRaisesRegex(ValueError,'Channel from video link'):
                p.list_videos('@missing',scope='all')

    def test_both_tabs_range_filter_and_dedup(self):
        def run(cmd,stop_event,line_cb):
            self.assertIn('--lazy-playlist',cmd)
            self.assertIn('3:4',cmd)
            self.assertNotIn('-J',cmd)
            for row in [{'id':'UCchannel','title':'Channel'},
                        {'id':'channel1234','ie_key':'YoutubeTab'},
                        {'id':'aaaaaaaaaaa','availability':'private'},
                        {'id':'bbbbbbbbbbb','title':'V','playlist_channel':'A'},
                        {'id':'ccccccccccc' if cmd[-1].endswith('shorts') else 'ddddddddddd'}]:
                line_cb(json.dumps(row))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=run) as m:
            result=p.list_videos('https://m.youtube.com/@foo?si=abc',page=2,limit=2)
            self.assertEqual([c.args[0][-1] for c in m.call_args_list],
                             ['https://www.youtube.com/@foo/videos','https://www.youtube.com/@foo/shorts'])
            self.assertEqual(result['channel'],'A')
            self.assertEqual(result['count'],3)

    def test_unavailable_tab(self):
        def run(cmd,stop_event,line_cb):
            if cmd[-1].endswith('videos'):
                return 1,'ERROR: no videos'
            line_cb('{"id":"abcABC-1234"}')
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=run):
            d=p.list_videos('https://youtube.com/channel/UC123')
            self.assertEqual(len(d['warnings']),1)
            self.assertEqual(d['count'],1)

    def test_limits_and_cancel(self):
        with self.assertRaises(ValueError):
            p.list_videos('@foo',limit=101)
        stop=threading.Event()
        stop.set()
        with self.assertRaises(p.BuildCancelled):
            p.list_videos('@foo',stop_event=stop)
        self.assertEqual(p._channel_sources('https://youtube.com/@foo/shorts','auto')[1][0][0],'shorts')
        for url in ['https://youtu.be/abcABC-1234','https://youtube.com/playlist?list=foo',
                    'https://youtube.com/shorts/abcABC-1234']:
            self.assertEqual(p._channel_sources(url,'both')[1][0][1],url)

    def test_overflow(self):
        def run(cmd,stop_event,line_cb):
            for n in range(10000):
                line_cb(json.dumps({'id':str(n).zfill(11)}))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=run):
            self.assertEqual(p.list_videos('@x/videos',limit=50)['count'],50)

    def test_playlist_urls_bulk_and_watch_with_list(self):
        self.assertEqual(p._channel_sources('PL6B3937A5D230E335','auto')[1],
                         [('playlist','https://www.youtube.com/playlist?list=PL6B3937A5D230E335')])
        def run_all(cmd,stop_event,line_cb):
            self.assertIn('--yes-playlist',cmd)
            self.assertNotIn('--no-playlist',cmd)
            self.assertIn('1:10001',cmd)
            for i in range(3):
                line_cb(json.dumps(dict(id=f'vid0000000{i}',title=f'Item {i}',
                                        playlist_title='Open Movies',playlist_channel='Blender')))
            return 0,''
        for u in [
            'https://www.youtube.com/playlist?list=PL6B3937A5D230E335',
            'https://www.youtube.com/watch?v=aqz-KE-bpKQ&list=PL6B3937A5D230E335',
            'https://youtu.be/aqz-KE-bpKQ?list=PL6B3937A5D230E335',
            'PL6B3937A5D230E335',
        ]:
            with patch.object(p,'_run_cancellable',side_effect=run_all):
                d=p.list_videos(u,scope='all')
                self.assertEqual(d['count'],3)
                self.assertEqual(d['tab_counts'],dict(playlist=3))
                self.assertEqual(d['playlist_title'],'Open Movies')
        # Date filter on playlists must NOT pass --break-on-reject (playlists aren't date-sorted).
        def run_since(cmd,stop_event,line_cb):
            self.assertIn('--yes-playlist',cmd)
            self.assertIn('--dateafter',cmd)
            self.assertNotIn('--break-on-reject',cmd)
            line_cb(json.dumps(dict(id='a'*11,upload_date='20250101')))
            line_cb(json.dumps(dict(id='b'*11,upload_date='20261220')))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=run_since):
            d=p.list_videos('https://www.youtube.com/playlist?list=PL6B3937A5D230E335',
                            scope='since',since='2026-12-01')
            self.assertEqual([v['id'] for v in d['videos']],['b'*11])
        # Plain single video URL (without list=) still uses --no-playlist and rejects bulk.
        def run_single(cmd,stop_event,line_cb):
            self.assertIn('--no-playlist',cmd)
            self.assertNotIn('--yes-playlist',cmd)
            line_cb(json.dumps(dict(id='aqz-KE-bpKQ',title='Single')))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=run_single):
            self.assertEqual(p.list_videos('https://youtu.be/aqz-KE-bpKQ')['count'],1)
        with self.assertRaises(ValueError):
            p.list_videos('https://youtu.be/aqz-KE-bpKQ',scope='all')
        # playlist_all ignores channel tab, page, limit and from_video settings.
        def run_pl_all(cmd,stop_event,line_cb):
            self.assertIn('--yes-playlist',cmd)
            self.assertIn('1:10001',cmd)
            for i in range(125):
                line_cb(json.dumps(dict(id=f'pl{str(i).zfill(9)}',title=f'Video {i}',playlist_title='Big List')))
            return 0,''
        with patch.object(p,'_run_cancellable',side_effect=run_pl_all):
            d=p.list_videos('https://www.youtube.com/watch?v=aqz-KE-bpKQ&list=PL6B3937A5D230E335',
                            mode='shorts',page=4,limit=10,scope='page',from_video=True,playlist_all=True)
            self.assertEqual(d['count'],125)
            self.assertEqual(d['playlist_title'],'Big List')
        with self.assertRaises(ValueError):
            p.list_videos('https://www.youtube.com/@demo',playlist_all=True)


class Extras(unittest.TestCase):
    def test_opt_in_and_repackage(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(p,'WORKSPACES',tmp):
            ws=Path(p.prepare_workspace('test'))
            vid='abcdefghijk'
            (ws/'videos'/f'{vid}.m4a').write_bytes(b'x'*4000)
            (ws/'meta'/f'{vid}.json').write_text(json.dumps(dict(description='extra description',view_count=47)))
            (ws/'subs'/f'{vid}.en.vtt').write_text('WEBVTT\n\n00:00.000 --> 00:01.000\nHello')
            (ws/'v').mkdir(exist_ok=True)
            (ws/'v'/'stale.html').write_text('old comments')
            def run(cmd,stop_event,line_cb):
                self.assertIn('--write-comments',cmd)
                line_cb(json.dumps({'comments':[{'text':'<script>','author':'A','parent':'root'}]*120}))
                return 0,''
            with patch.object(p,'_run_cancellable',side_effect=run) as mock:
                p.fetch_video(vid,str(ws),audio_only=True,comments=True)
                self.assertEqual(mock.call_count,1)
            for enabled in (True,False):
                options=dict(comments_enabled=enabled,subs_enabled=enabled,metadata_enabled=enabled)
                v=p.build_manifest(str(ws),'Example',videos_spec=[{'id':vid}],options=options)['videos'][0]
                self.assertEqual(v['commentCount'],100 if enabled else 0)
                self.assertEqual(bool(v['desc']),enabled)
                self.assertEqual(bool(v['views']),enabled)
                page=(ws/'v'/f'{vid}.html').read_text('utf8')
                self.assertEqual('&lt;script&gt;' in page,enabled)
                out=p.build_zim(str(ws/(str(enabled)+'.zim')),str(ws),'Example','example')
                archive=Archive(out['path'])
                self.assertEqual(archive.has_entry_by_path('subs/'+vid+'.en.vtt'),enabled)
                self.assertEqual(archive.has_entry_by_path('comments/'+vid+'.json'),enabled)
                if enabled:
                    rows=json.loads(bytes(archive.get_entry_by_path('comments/'+vid+'.json').get_item().content))
                    self.assertEqual(len(rows),100)
                    self.assertEqual(rows[0]['text'],'<script>')
                self.assertFalse(archive.has_entry_by_path('v/stale.html'))
                del archive


class PauseAndDelay(unittest.TestCase):
    def test_clamp_delay_and_cancel_sleep(self):
        from lilith import server as ls
        self.assertEqual(ls._clamp_delay(None), 0.0)
        self.assertEqual(ls._clamp_delay(''), 0.0)
        self.assertEqual(ls._clamp_delay(float('nan')), 0.0)
        self.assertEqual(ls._clamp_delay(-5), 0.0)
        self.assertEqual(ls._clamp_delay(5.5), 5.5)
        self.assertEqual(ls._clamp_delay(999), 120.0)

        ls.STOP_EVENT.clear()
        ls.PAUSE_EVENT.clear()
        ls.STOP_EVENT.set()
        try:
            with self.assertRaises(p.BuildCancelled):
                ls._sleep_between_downloads(5.0, jitter=False, vid='v1', vtitle='Test')
        finally:
            ls.STOP_EVENT.clear()

    def test_pause_resume_and_cancel_while_paused(self):
        import time
        from lilith import server as ls
        ls.STOP_EVENT.clear()
        ls.PAUSE_EVENT.clear()
        with ls.JOB_LOCK:
            ls.JOB.clear()
            ls.JOB.update(ls._fresh_job())
            ls.JOB.update(state='running', phase='downloading')

        ls.PAUSE_EVENT.set()
        done = threading.Event()
        def worker():
            ls._wait_if_paused('v1', 'Demo')
            done.set()
        t = threading.Thread(target=worker, daemon=True)
        t.start()
        for _ in range(40):
            with ls.JOB_LOCK:
                if ls.JOB['state'] == 'paused':
                    break
            time.sleep(0.02)
        with ls.JOB_LOCK:
            self.assertEqual(ls.JOB['state'], 'paused')
        ls.PAUSE_EVENT.clear()
        t.join(timeout=3)
        self.assertTrue(done.is_set())
        with ls.JOB_LOCK:
            self.assertEqual(ls.JOB['state'], 'running')

        # Cancelling while paused must wake up and raise BuildCancelled.
        ls.PAUSE_EVENT.set()
        cancelled = []
        def worker_cancel():
            try:
                ls._wait_if_paused('v2', 'Demo2')
            except p.BuildCancelled:
                cancelled.append(True)
        t2 = threading.Thread(target=worker_cancel, daemon=True)
        t2.start()
        time.sleep(0.05)
        ls.STOP_EVENT.set()
        t2.join(timeout=3)
        ls.STOP_EVENT.clear()
        ls.PAUSE_EVENT.clear()
        self.assertEqual(cancelled, [True])


if __name__=='__main__':
    unittest.main()

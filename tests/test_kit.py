import sys, os, tempfile, threading, unittest, socket, hashlib
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from hub import sneakernet as sn, server
from luna.core.zim_builder import package_workspace_to_zim, JobCancelled
from lilith.pipeline import build_zim, BuildCancelled
from libzim.reader import Archive

class Kit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root/'Book.zim'
        self.src.write_bytes(b'0123456789')
        self.dest = self.root/'usb'
        self.ws = self.root/'web'
        self.ws.mkdir()
        (self.ws/'index.html').write_bytes(b'<html><title>Hello</title><p>Offline</p></html>')
    def sync(self):
        return sn.build_sneakernet_bundle(str(self.dest),[str(self.src)],include_portable_reader=False,log=lambda s:None)
    def test_silent_corruption(self):
        self.sync()
        self.assertEqual(self.sync()['skipped'],1)
        dst=self.dest/'library'/self.src.name
        dst.write_bytes(b'x'*10)
        self.assertEqual(self.sync()['copied'],1)
        self.assertEqual(dst.read_bytes(),self.src.read_bytes())
    def test_blank_and_collisions(self):
        for target,paths in [(' ',[str(self.src)]),(str(self.dest),[str(self.src)]*2)]:
            with self.assertRaises(ValueError):
                sn.build_sneakernet_bundle(target,paths)
        self.assertFalse(self.dest.exists())
    @patch.object(sn,'SPLIT_CHUNK_SIZE',5)
    @patch.object(sn,'FAT32_LIMIT',9)
    @patch.object(sn,'_detect_fs_for_path',lambda _:dict(is_fat32=True,fstype='FAT32'))
    def test_exact_split(self):
        self.assertEqual(self.sync()['split'],1)
        self.sync()
        parts=sorted((self.dest/'library').iterdir())
        self.assertEqual([p.name for p in parts],['Book.zimaa','Book.zimab'])
        self.assertEqual(b''.join(p.read_bytes() for p in parts),self.src.read_bytes())
    def test_cancelled_copy(self):
        flag=threading.Event()
        flag.set()
        target=self.root/'old'
        target.write_bytes(b'old')
        with self.assertRaises(RuntimeError):
            sn._copy_file_cancellable(self.src,target,'',flag)
        self.assertEqual(target.read_bytes(),b'old')
    def test_luna(self):
        self.check_build(package_workspace_to_zim,JobCancelled)
    def test_lilith(self):
        self.check_build(build_zim,BuildCancelled)
    def check_build(self,func,exc):
        args=[str(self.ws),str(self.src)] if func==package_workspace_to_zim else [str(self.src),str(self.ws)]
        func(*args,title='Sample',name='sample')
        a=Archive(str(self.src))
        self.assertTrue(a.check())
        self.assertEqual(a.get_metadata('Title'),b'Sample')
        self.assertIn(b'Offline',bytes(a.get_entry_by_path('index.html').get_item().content))
        del a
        self.assertTrue(sn.verify_zim(str(self.src))['ok'])
        before=self.src.read_bytes()
        flag=threading.Event()
        with self.assertRaises(exc):
            func(*args,title='New',name='new',progress_cb=lambda *_:flag.set(),stop_event=flag)
        self.assertEqual(before,self.src.read_bytes())
        self.assertFalse(list(self.root.glob('.zmk-*')))
    def test_low_memory_is_scoped_to_new_service(self):
        with patch.dict(os.environ, ZIMS_LOW_MEMORY='0'), \
                patch.dict(server.SERVICES['luna'], proc=None), \
                patch.object(server, 'DATA_ROOT', str(self.root)), \
                patch.object(server, '_port_open', return_value=False), \
                patch.object(server, '_listening', return_value=True), \
                patch.object(server.subprocess, 'Popen') as spawn:
            spawn.return_value.poll.return_value = None
            self.assertTrue(server.start_service('luna', low_memory=True)['ok'])
            self.assertEqual(spawn.call_args.kwargs['env']['ZIMS_LOW_MEMORY'], '1')
            self.assertEqual(os.environ['ZIMS_LOW_MEMORY'], '0')
            self.assertTrue(server.start_service('luna', low_memory=False)['already_running'])
            self.assertTrue(server.SERVICES['luna']['low_memory'])
            spawn.assert_called_once()

    def test_port_conflict(self):
        with socket.socket() as other:
            other.bind(('127.0.0.1',0))
            other.listen(8)
            with patch.dict(server.SERVICES['terra'],port=other.getsockname()[1]):
                self.assertIn('in use',server.start_service('terra')['error'])
                self.assertEqual(server.stop_service('terra')['released'],0)
                self.assertTrue(server._port_open(other.getsockname()[1]))
    def test_missing_home(self):
        (self.ws/'index.html').rename(self.ws/'other.html')
        with self.assertRaises(ValueError):
            package_workspace_to_zim(str(self.ws),str(self.src),'Test','test')
        self.assertEqual(self.src.read_bytes(),b'0123456789')
if __name__=='__main__':
    unittest.main()


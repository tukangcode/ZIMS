"""Tests for 64-bit libzim writer compatibility across platforms and engines."""
import ctypes
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hub import libzim_compat
from libzim.reader import Archive
from lilith.pipeline import build_zim
from luna.core.zim_builder import package_workspace_to_zim


class LargeZimCompatTests(unittest.TestCase):
    def test_ensure_large_zim_support_current_platform(self):
        res1 = libzim_compat.ensure_large_zim_support()
        self.assertTrue(res1['ok'], res1)
        if sys.platform == 'win32' and ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertIn(res1['status'], ('patched', 'native_64bit', 'no_32bit_stdio'))
        elif ctypes.sizeof(ctypes.c_long) >= 8:
            self.assertEqual(res1['status'], 'native_64bit')

        # Idempotent on repeated calls
        res2 = libzim_compat.ensure_large_zim_support()
        self.assertEqual(res1, res2)

    def test_platform_branch_detection(self):
        saved = libzim_compat._RESULT
        try:
            libzim_compat._RESULT = None
            with patch.object(libzim_compat.sys, 'platform', 'linux'), \
                 patch.object(libzim_compat.ctypes, 'sizeof', return_value=8):
                r = libzim_compat.ensure_large_zim_support()
                self.assertEqual(r['status'], 'native_64bit')
                self.assertTrue(r['ok'])

            libzim_compat._RESULT = None
            with patch.object(libzim_compat.sys, 'platform', 'linux'), \
                 patch.object(libzim_compat.ctypes, 'sizeof', return_value=4):
                r = libzim_compat.ensure_large_zim_support()
                self.assertEqual(r['status'], 'platform_32bit')
                self.assertFalse(r['ok'])

            libzim_compat._RESULT = None
            with patch.object(libzim_compat.sys, 'platform', 'win32'), \
                 patch.object(libzim_compat.ctypes, 'sizeof', return_value=4):
                r = libzim_compat.ensure_large_zim_support()
                self.assertEqual(r['status'], 'win32_32bit')
                self.assertFalse(r['ok'])
        finally:
            libzim_compat._RESULT = saved

    @unittest.skipUnless(os.environ.get('ZIMS_TEST_LARGE_ZIM') == '1',
                         'Set ZIMS_TEST_LARGE_ZIM=1 to run multi-GiB end-to-end ZIM build tests')
    def test_over_2gib_lilith_and_luna_builds(self):
        with tempfile.TemporaryDirectory(prefix='zims-2gib-') as tmp:
            root = Path(tmp)
            # Build 8 x 300 MiB = 2.4 GiB (> 2 GiB signed 32-bit ftell limit)
            blob_size = 300 * 1024 * 1024
            chunk = os.urandom(1024 * 1024)
            sample_mp4 = root / 'sample.mp4'
            with sample_mp4.open('wb') as fh:
                for _ in range(300):
                    fh.write(chunk)

            # 1) Luna build (>2 GiB) using hardlinks to avoid extra disk usage
            luna_ws = root / 'luna_ws'
            (luna_ws / 'videos').mkdir(parents=True)
            (luna_ws / 'index.html').write_text(
                '<html><head><title>Large Luna</title></head><body><h1>Large Luna</h1></body></html>',
                encoding='utf-8',
            )
            for i in range(8):
                os.link(sample_mp4, luna_ws / 'videos' / f'clip{i}.mp4')

            luna_zim = root / 'large_luna.zim'
            res_luna = package_workspace_to_zim(
                str(luna_ws), str(luna_zim),
                title='Large Luna Test', name='large_luna_test',
                enable_ftindex=False,
            )
            self.assertGreater(res_luna['size'], 2 * 1024**3)
            self._verify_large_archive(luna_zim, 'videos/clip7.mp4', blob_size, chunk[:32])
            luna_zim.unlink()

            # 2) Lilith build (>2 GiB)
            lilith_ws = root / 'lilith_ws'
            (lilith_ws / 'videos').mkdir(parents=True)
            (lilith_ws / 'v').mkdir(parents=True)
            (lilith_ws / 'index.html').write_text(
                '<html><head><title>Large Lilith</title></head><body><h1>Large Lilith</h1></body></html>',
                encoding='utf-8',
            )
            import json
            videos = []
            for i in range(8):
                vid = f'vid0000000{i}'
                os.link(sample_mp4, lilith_ws / 'videos' / f'{vid}.mp4')
                (lilith_ws / 'v' / f'{vid}.html').write_text(
                    f'<html><head><title>Video {i}</title></head><body><video src="../videos/{vid}.mp4"></video></body></html>',
                    encoding='utf-8',
                )
                videos.append({
                    'id': vid, 'title': f'Video {i}', 'channel': 'Test', 'desc': '',
                    'date': '20261225', 'dur': 10, 'size': blob_size, 'views': 1,
                    'tags': ['Test'], 'subs': [], 'subTracks': [], 'is_audio': False,
                    'thumb': '', 'src': f'videos/{vid}.mp4', 'commentCount': 0,
                })
            (lilith_ws / 'manifest.json').write_text(
                json.dumps({'title': 'Large Lilith', 'channel': 'Test', 'template': 'youtube',
                            'count': len(videos), 'chipOrder': ['Test'], 'videos': videos}),
                encoding='utf-8',
            )

            lilith_zim = root / 'large_lilith.zim'
            res_lilith = build_zim(
                str(lilith_zim), str(lilith_ws),
                title='Large Lilith Test', name='large_lilith_test',
                embed_project=False,
            )
            self.assertGreater(res_lilith['size'], 2 * 1024**3)
            self._verify_large_archive(lilith_zim, 'videos/vid00000007.mp4', blob_size, chunk[:32])
            lilith_zim.unlink()

    def _verify_large_archive(self, zim_path, sample_entry, expected_item_size, head_bytes):
        file_size = zim_path.stat().st_size
        with zim_path.open('rb') as fh:
            hdr = fh.read(80)
        magic, _maj, _min, _uuid, _ac, _cc, url_ptr, _tp, cluster_ptr, _mp, _main, _lay, csum_pos = (
            struct.unpack('<IHH16sIIQQQQIIQ', hdr)
        )
        self.assertEqual(magic, 0x044D495A)
        self.assertEqual(csum_pos + 16, file_size)
        self.assertLess(url_ptr, file_size)
        self.assertLess(cluster_ptr, file_size)

        arch = Archive(str(zim_path))
        try:
            self.assertTrue(arch.has_main_entry)
            self.assertTrue(arch.check())
            self.assertEqual(arch.filesize, file_size)
            item = arch.get_entry_by_path(sample_entry).get_item()
            self.assertEqual(item.size, expected_item_size)
            self.assertEqual(bytes(memoryview(item.content)[:len(head_bytes)]), head_bytes)
            del item
        finally:
            del arch


if __name__ == '__main__':
    unittest.main(verbosity=2)

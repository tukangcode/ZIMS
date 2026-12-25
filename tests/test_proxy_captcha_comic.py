"""Tests for the ZIMSparkt enhancements: SOCKS5 proxies, CAPTCHA solver
integration, Hanime theme wiring, and CBZ/ZIP comic-archive support."""
import base64
import copy
import io
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'luna'))

from libzim.reader import Archive

from core import config as lcfg
from core.crawl_net import CrawlClient, parse_proxy_chain
from core.captcha_resolvers import (CaptchaResolver, CaptchaSolverError, detect_captcha_kind,
                                    extract_turnstile_sitekey, get_resolver,
                                    test_captcha_provider)
from core.challenge_plugins import get_challenge_plugin
from lilith import pipeline as lp


def _fake_socks_server(reply, port_box):
    """One-shot TCP server that replies with `reply` (simulates a SOCKS proxy)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', 0))
    srv.listen(1)
    port_box.append(srv.getsockname()[1])

    def serve():
        try:
            conn, _ = srv.accept()
            conn.recv(1024)
            conn.sendall(reply)
            conn.close()
        finally:
            srv.close()
    threading.Thread(target=serve, daemon=True).start()


def _start_socks5_relay(expected_auth=None):
    """Minimal local RFC 1928/1929 SOCKS5 TCP relay for end-to-end tests."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', 0))
    srv.listen(8)
    port = srv.getsockname()[1]
    stop = threading.Event()
    stats = {'connects': 0}

    def _recv_n(conn, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                break
            buf.extend(chunk)
        return bytes(buf)

    def _pipe(src, dst):
        try:
            while True:
                data = src.recv(4096)
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def _handle(conn):
        upstream = None
        try:
            conn.settimeout(5)
            hdr = _recv_n(conn, 2)
            if len(hdr) < 2 or hdr[0] != 0x05:
                return
            methods = _recv_n(conn, hdr[1])
            if expected_auth is not None:
                if 0x02 not in methods:
                    conn.sendall(b'\x05\xff')
                    return
                conn.sendall(b'\x05\x02')
                av = _recv_n(conn, 2)
                if len(av) < 2 or av[0] != 0x01:
                    return
                user = _recv_n(conn, av[1]).decode('utf-8', errors='replace')
                plen = _recv_n(conn, 1)
                pwd = _recv_n(conn, plen[0]).decode('utf-8', errors='replace') if plen else ''
                if (user, pwd) != expected_auth:
                    conn.sendall(b'\x01\x01')
                    return
                conn.sendall(b'\x01\x00')
            else:
                if 0x00 not in methods:
                    conn.sendall(b'\x05\xff')
                    return
                conn.sendall(b'\x05\x00')

            req = _recv_n(conn, 4)
            if len(req) < 4 or req[0] != 0x05 or req[1] != 0x01:
                return
            atyp = req[3]
            if atyp == 0x01:
                dst_host = socket.inet_ntoa(_recv_n(conn, 4))
            elif atyp == 0x03:
                dlen = _recv_n(conn, 1)[0]
                dst_host = _recv_n(conn, dlen).decode('utf-8')
            else:
                conn.sendall(b'\x05\x08\x00\x01\x00\x00\x00\x00\x00\x00')
                return
            dst_port = int.from_bytes(_recv_n(conn, 2), 'big')
            upstream = socket.create_connection((dst_host, dst_port), timeout=5)
            stats['connects'] += 1
            conn.sendall(b'\x05\x00\x00\x01\x7f\x00\x00\x01' + dst_port.to_bytes(2, 'big'))
            t1 = threading.Thread(target=_pipe, args=(conn, upstream), daemon=True)
            t2 = threading.Thread(target=_pipe, args=(upstream, conn), daemon=True)
            t1.start()
            t2.start()
            t1.join(5)
            t2.join(5)
        except OSError:
            pass
        finally:
            if upstream is not None:
                try:
                    upstream.close()
                except OSError:
                    pass
            try:
                conn.close()
            except OSError:
                pass

    def _serve():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=_handle, args=(conn,), daemon=True).start()
        srv.close()

    threading.Thread(target=_serve, daemon=True).start()
    return port, stop, stats


class ProxyNormalization(unittest.TestCase):
    def test_luna_normalize_formats(self):
        self.assertEqual(lcfg.normalize_proxy_url('1.2.3.4:3128'), 'http://1.2.3.4:3128')
        self.assertEqual(lcfg.normalize_proxy_url('user:pass@1.2.3.4:1080'),
                         'http://user:pass@1.2.3.4:1080')
        self.assertEqual(lcfg.normalize_proxy_url('1.2.3.4:1080:u:p'),
                         'http://u:p@1.2.3.4:1080')
        self.assertEqual(lcfg.normalize_proxy_url('socks5://u:p@h:1080'), 'socks5://u:p@h:1080')
        self.assertEqual(lcfg.normalize_proxy_url('socks5h://h:1080'), 'socks5h://h:1080')
        self.assertEqual(lcfg.normalize_proxy_url('socks4a://h:1080'), 'socks4a://h:1080')
        self.assertIsNone(lcfg.normalize_proxy_url(''))
        self.assertIsNone(lcfg.normalize_proxy_url('# comment'))
        self.assertIsNone(lcfg.normalize_proxy_url('socks5://noport'))
        self.assertIsNone(lcfg.normalize_proxy_url('ftp://h:21'))

    def test_chain_parsing_mixed_schemes(self):
        chain = parse_proxy_chain('socks5://u:p@h1:1080, 1.2.3.4:3128\nsocks5h://h2:1080;http://h3:8080')
        self.assertEqual(chain, ['socks5://u:p@h1:1080', 'http://1.2.3.4:3128',
                                 'socks5h://h2:1080', 'http://h3:8080'])

    def test_lilith_normalize_and_socks_alias(self):
        self.assertEqual(lp.normalize_proxy_url('socks://h:1080'), 'socks5://h:1080')
        self.assertEqual(lp.normalize_proxy_url('1.2.3.4:1080:u:p'), 'http://u:p@1.2.3.4:1080')
        self.assertEqual(lp.normalize_proxy_url('socks5://h:1080'), 'socks5://h:1080')
        self.assertEqual(lp.parse_proxy_list('socks5://a:1080\nsocks5://a:1080\nb:1080'),
                         ['socks5://a:1080', 'http://b:1080'])

    def test_socks5_handshake_probe(self):
        ports = []
        _fake_socks_server(b'\x05\x00', ports)  # ver 5, no-auth (0x00) accepted
        res = lp.test_proxy_pool([f'socks5://127.0.0.1:{ports[0]}'], timeout=5)
        self.assertEqual(res['ok'], 1)
        self.assertEqual(res['results'][0]['protocol'], 'socks5')
        self.assertTrue(res['results'][0]['ok'])

    def test_socks5_authenticated_handshake_probe(self):
        port, stop, _ = _start_socks5_relay(expected_auth=('alice', 's3cr3t'))
        self.addCleanup(stop.set)
        ok_res = lp.test_proxy_pool([f'socks5://alice:s3cr3t@127.0.0.1:{port}'], timeout=5)
        self.assertEqual(ok_res['ok'], 1, ok_res)
        self.assertTrue(ok_res['results'][0]['ok'])
        bad_res = lp.test_proxy_pool([f'socks5://alice:wrong@127.0.0.1:{port}'], timeout=5)
        self.assertEqual(bad_res['ok'], 0, bad_res)
        self.assertIn('authentication', bad_res['results'][0]['error'].lower())

    def test_non_socks_listener_rejected(self):
        ports = []
        _fake_socks_server(b'\x09\x00', ports)  # wrong version byte
        res = lp.test_proxy_pool([f'socks5://127.0.0.1:{ports[0]}'], timeout=5)
        self.assertEqual(res['ok'], 0)
        self.assertIn('SOCKS5', res['results'][0]['error'])

    def test_build_opener_and_crawl_client_real_socks5(self):
        class Target(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.end_headers()
                self.wfile.write(b'<html><title>SOCKS OK</title><p>Hello via SOCKS5</p></html>')

        http_srv = ThreadingHTTPServer(('127.0.0.1', 0), Target)
        threading.Thread(target=http_srv.serve_forever, daemon=True).start()
        self.addCleanup(http_srv.server_close)
        self.addCleanup(http_srv.shutdown)
        target_url = f'http://127.0.0.1:{http_srv.server_port}/hello'

        proxy_port, stop_proxy, stats = _start_socks5_relay(expected_auth=('bob', 'pw123'))
        self.addCleanup(stop_proxy.set)
        proxy_url = f'socks5h://bob:pw123@127.0.0.1:{proxy_port}'

        cfg = copy.deepcopy(lcfg.DEFAULT_CONFIG)
        cfg['crawl']['proxy'] = proxy_url
        with patch.object(lcfg, 'load_config', return_value=cfg):
            opener, c = lcfg.build_opener()
            self.assertEqual(c['proxy'], proxy_url)
            with opener.open(target_url, timeout=5) as resp:
                self.assertIn(b'Hello via SOCKS5', resp.read())
            client = CrawlClient(dict(proxy=proxy_url, delay_sec=0, retry_max=0), log=lambda *_: None)
            res = client.fetch(target_url)
            self.assertEqual(res.status, 200)
            self.assertIn('Hello via SOCKS5', res.text)
        self.assertGreaterEqual(stats['connects'], 2)


class CaptchaResolverUnits(unittest.TestCase):
    def test_detect_kinds(self):
        self.assertEqual(detect_captcha_kind('<div class="cf-turnstile"></div>'), 'turnstile')
        self.assertEqual(detect_captcha_kind('<script src="https://www.google.com/recaptcha/api.js"></script>'),
                         'recaptcha_v2')
        self.assertEqual(detect_captcha_kind('<div class="h-captcha" data-sitekey="x"></div>'), 'hcaptcha')
        self.assertEqual(detect_captcha_kind('<p>nothing special</p>'), 'turnstile')

    def test_sitekey_extraction(self):
        self.assertEqual(extract_turnstile_sitekey('<div data-sitekey="0x4AAAAATESTKEY0123456"></div>'),
                         '0x4AAAAATESTKEY0123456')
        self.assertEqual(extract_turnstile_sitekey("turnstile = { sitekey: '0x4AAAAAJSKEY012345678' };"),
                         '0x4AAAAAJSKEY012345678')
        self.assertEqual(extract_turnstile_sitekey('<p>no key here</p>'), '')

    def test_solve_flow_mocked(self):
        replies = [
            {'errorId': 0, 'taskId': 't1'},
            {'errorId': 0, 'status': 'processing'},
            {'errorId': 0, 'status': 'ready', 'solution': {'token': 'Faketoken123'}},
        ]
        with patch('core.captcha_resolvers._post_json', side_effect=replies) as m:
            resolver = get_resolver(provider='2captcha', api_key='k', cfg={})
            token = resolver.solve('sitekey', 'https://example.org', kind='turnstile',
                                   timeout=30, poll_interval=0.01)
        self.assertEqual(token, 'Faketoken123')
        self.assertEqual(m.call_count, 3)
        self.assertEqual(m.call_args_list[0][0][1]['task']['type'], 'TurnstileTaskProxyless')

    def test_provider_error_surfaces(self):
        with patch('core.captcha_resolvers._post_json',
                   return_value={'errorId': 1, 'errorDescription': 'Key does not exist'}):
            resolver = CaptchaResolver('bad-key', base_url='https://api.example.com')
            with self.assertRaises(CaptchaSolverError):
                resolver.create_task('sk', 'https://x')

    def test_test_provider_balance(self):
        with patch('core.captcha_resolvers._post_json',
                   return_value={'errorId': 0, 'balance': 1.5, 'currency': 'USD'}):
            res = test_captcha_provider(provider='capsolver', api_key='k')
        self.assertTrue(res['ok'])
        self.assertEqual(res['balance'], 1.5)

    def test_upgradein_provider_defaults(self):
        r = get_resolver(provider='upgradein', api_key='local-key', cfg={})
        self.assertEqual(r.name, 'upgradein')
        self.assertEqual(r.base_url, 'http://149.41.200.200:8082')
        self.assertEqual(r.task_types['turnstile'], 'TurnstileTaskProxyless')
        self.assertEqual(r.task_types['recaptcha_v2'], 'ReCaptchaV2TaskProxyless')
        # default provider falls back to upgradein when config is empty
        r2 = get_resolver(provider=None, api_key='k', cfg={})
        self.assertEqual(r2.name, 'upgradein')

    def test_unknown_provider_and_custom_url(self):
        with self.assertRaises(CaptchaSolverError):
            get_resolver(provider='nope', api_key='k', cfg={})
        with self.assertRaises(CaptchaSolverError):
            get_resolver(provider='custom', api_key='k', cfg={})  # needs base_url
        r = get_resolver(provider='custom', api_key='k', cfg={'base_url': 'https://solve.example'})
        self.assertEqual(r.base_url, 'https://solve.example')


class CaptchaSolverIntegration(unittest.TestCase):
    """CrawlClient + captcha_solver plugin against a local Turnstile-style site."""

    def setUp(self):
        self.state = {'posted': False, 'post_body': ''}
        case = self

        class Site(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == '/protected' and not case.state['posted']:
                    body = ('<html><title>Just a moment...</title>'
                            '<div class="cf-turnstile" data-sitekey="0x4AAAAATESTSITEKEY0123"></div></html>')
                    self.send_response(403)
                else:
                    body = '<html><title>Cleared</title><p>Page saved.</p></html>'
                    self.send_response(200)
                self.send_header('Content-Type', 'text/html')
                self.end_headers()
                self.wfile.write(body.encode())

            def do_POST(self):
                length = int(self.headers.get('Content-Length') or 0)
                case.state['post_body'] = self.rfile.read(length).decode()
                case.state['posted'] = True
                self.send_response(200)
                self.send_header('Content-Type', 'text/html')
                self.send_header('Set-Cookie', 'cf_clearance=fake; Path=/')
                self.end_headers()
                self.wfile.write(b'<html><title>Cleared</title></html>')

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.root = f'http://127.0.0.1:{self.server.server_port}'

        cfg = copy.deepcopy(lcfg.DEFAULT_CONFIG)
        cfg['crawl'].update(challenge_plugin='captcha_solver', delay_sec=0, retry_max=1)
        cfg['captcha'].update(api_key='test-key', provider='2captcha')
        self.cfg_patch = patch.object(lcfg, 'load_config', return_value=cfg)
        self.cfg_patch.start()
        self.addCleanup(self.cfg_patch.stop)

    def test_auto_solve_turnstile_flow(self):
        with patch('core.captcha_resolvers.solve_turnstile', return_value='Faketoken123') as solver:
            client = CrawlClient(dict(challenge_plugin='captcha_solver'), log=lambda *_: None)
            res = client.fetch(self.root + '/protected')
        self.assertEqual(res.status, 200)
        self.assertIn('Cleared', res.text)
        solver.assert_called_once()
        # sitekey + kind must come from the challenge HTML, not hardcoded
        self.assertEqual(solver.call_args[0][0], '0x4AAAAATESTSITEKEY0123')
        self.assertEqual(solver.call_args[1].get('kind'), 'turnstile')
        self.assertIn('cf-turnstile-response=Faketoken123', self.state['post_body'])

    def test_plugin_without_key_stops(self):
        cfg = copy.deepcopy(lcfg.DEFAULT_CONFIG)
        cfg['captcha']['api_key'] = ''
        with patch.object(lcfg, 'load_config', return_value=cfg):
            plugin = get_challenge_plugin('captcha_solver')
            ev = plugin.on_challenge('https://x', 403).to_dict()
        self.assertEqual(ev['action'], 'stop')
        self.assertIn('no API key', ev['hint'])

    def test_plugin_budget_cap(self):
        plugin = get_challenge_plugin('captcha_solver',
                                      {'api_key': 'k', 'provider': '2captcha', 'max_solves_per_job': 2})
        with patch('core.captcha_resolvers.solve_turnstile', return_value='tok'):
            for _ in range(2):
                ev = plugin.on_challenge('https://x', 403).to_dict()
                self.assertEqual(ev['action'], 'captcha_solved')
            ev = plugin.on_challenge('https://x', 403).to_dict()
        self.assertEqual(ev['action'], 'stop')
        self.assertIn('budget', ev['hint'])


class CaptchaSolverPluginUnits(unittest.TestCase):
    def test_plugin_uses_html_for_kind_and_sitekey(self):
        plugin = get_challenge_plugin('captcha_solver',
                                      {'api_key': 'k', 'provider': '2captcha',
                                       'max_solves_per_job': 5})
        html = '<div class="cf-turnstile" data-sitekey="0x4AAAAAHTMLKEY012345"></div>'
        with patch('core.captcha_resolvers.solve_turnstile', return_value='tok') as solver:
            ev = plugin.on_challenge('https://x', 403, html=html).to_dict()
        self.assertEqual(ev['action'], 'captcha_solved')
        self.assertEqual(solver.call_args[0][0], '0x4AAAAAHTMLKEY012345')
        self.assertEqual(solver.call_args[1]['kind'], 'turnstile')
        self.assertIn('2captcha', ev['hint'])

    def test_plugin_detects_recaptcha_v2_from_html(self):
        plugin = get_challenge_plugin('captcha_solver', {'api_key': 'k'})
        html = '<script src="https://www.google.com/recaptcha/api.js"></script>'
        with patch('core.captcha_resolvers.solve_turnstile', return_value='tok') as solver:
            ev = plugin.on_challenge('https://y', 403, html=html).to_dict()
        self.assertEqual(ev['action'], 'captcha_solved')
        self.assertEqual(solver.call_args[1]['kind'], 'recaptcha_v2')

    def test_plugin_auto_solve_disabled_stops(self):
        plugin = get_challenge_plugin('captcha_solver', {'api_key': 'k', 'auto_solve': False})
        ev = plugin.on_challenge('https://x', 403, html='<div class="cf-turnstile"></div>').to_dict()
        self.assertEqual(ev['action'], 'stop')
        self.assertIn('auto_solve', ev['hint'])

    def test_plugin_passes_instance_cfg_to_solver(self):
        plugin = get_challenge_plugin('captcha_solver',
                                      {'api_key': 'inst-key', 'provider': 'yescaptcha',
                                       'timeout_sec': 42,
                                       'base_url': 'https://inst-solve.example'})
        with patch('core.captcha_resolvers.solve_turnstile', return_value='tok') as solver:
            plugin.on_challenge('https://z', 403)
        self.assertEqual(solver.call_args[1]['provider'], 'yescaptcha')
        self.assertEqual(solver.call_args[1]['api_key'], 'inst-key')
        self.assertEqual(solver.call_args[1]['timeout'], 42)
        self.assertEqual(solver.call_args[1]['base_url'], 'https://inst-solve.example')

    def test_solve_turnstile_forwards_base_url(self):
        class _StubResolver:
            name = 'custom'

            def solve(self, sitekey, pageurl, kind='turnstile', timeout=120, **kw):
                return 'tok123'
        with patch('core.config.load_config',
                   return_value={'captcha': {'api_key': 'disk-key', 'provider': 'custom'}}), \
             patch('core.captcha_resolvers.get_resolver', return_value=_StubResolver()) as gr:
            from core.captcha_resolvers import solve_turnstile
            token = solve_turnstile('sk', 'https://x', base_url='https://override.example')
        self.assertEqual(token, 'tok123')
        self.assertEqual(gr.call_args[1]['cfg']['base_url'], 'https://override.example')

    def test_explicit_provider_ignores_stale_disk_base_url(self):
        disk = {'captcha': {'provider': 'custom', 'base_url': 'http://stale.example',
                            'api_key': 'disk-key'}}

        class _StubResolver:
            name = 'capsolver'

            def solve(self, sitekey, pageurl, kind='turnstile', timeout=120, **kw):
                return 'tok'
        from core.captcha_resolvers import solve_turnstile
        with patch('core.config.load_config', return_value=disk), \
             patch('core.captcha_resolvers.get_resolver', return_value=_StubResolver()) as gr:
            solve_turnstile('sk', 'https://x', provider='capsolver', api_key='k', base_url='')
        # explicit built-in provider must not inherit the stale disk endpoint
        self.assertEqual(gr.call_args[1]['cfg']['base_url'], '')
        with patch('core.config.load_config', return_value=disk), \
             patch('core.captcha_resolvers.get_resolver', return_value=_StubResolver()) as gr2:
            solve_turnstile('sk', 'https://x')
        # disk-driven call keeps the saved base_url (it is the user's own setting)
        self.assertEqual(gr2.call_args[1]['cfg']['base_url'], 'http://stale.example')


class ConfigSaveFixes(unittest.TestCase):
    def test_save_config_keeps_captcha_solver_mode_and_fields(self):
        cfg = copy.deepcopy(lcfg.DEFAULT_CONFIG)
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / 'luna_config.json')
            with patch.object(lcfg, 'load_config', return_value=cfg), \
                 patch.object(lcfg, 'CONFIG_PATH', path):
                saved = lcfg.save_config({
                    'crawl': {'challenge_plugin': 'captcha_solver'},
                    'captcha': {'provider': 'custom', 'base_url': ' https://solve.example ',
                                'auto_solve': False}})
        self.assertEqual(saved['crawl']['challenge_plugin'], 'captcha_solver')
        self.assertEqual(saved['captcha']['provider'], 'custom')
        self.assertEqual(saved['captcha']['base_url'], 'https://solve.example')
        self.assertFalse(saved['captcha']['auto_solve'])

    def test_default_config_captcha_has_base_url(self):
        self.assertIn('base_url', lcfg.DEFAULT_CONFIG['captcha'])
        self.assertEqual(lcfg.DEFAULT_CONFIG['captcha']['base_url'], '')


def _make_cbz(bytes_io, images, color=(200, 30, 90)):
    """Build a CBZ (zip of images) in memory; images = [(name, PIL-format)]."""
    from PIL import Image
    import zipfile
    with zipfile.ZipFile(bytes_io, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name, fmt in images:
            buf = io.BytesIO()
            Image.new('RGB', (40, 60), color).save(buf, format=fmt)
            zf.writestr(name, buf.getvalue())
        zf.writestr('notes.txt', 'not an image, should be skipped')
        zf.writestr('__MACOSX/._page1.jpg', b'junk')
    return bytes_io.getvalue()


class ComicArchiveSupport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from engines.m5_documents import documents
        cls.documents = documents

    def test_parse_comic_archive(self):
        from engines.m5_documents.documents import _parse_comic_archive
        with tempfile.TemporaryDirectory() as d:
            cbz = Path(d) / 'doujin.cbz'
            cbz.write_bytes(_make_cbz(io.BytesIO(), [
                ('ch2/page1.png', 'PNG'), ('ch1/page10.jpg', 'JPEG'),
                ('ch1/page2.jpg', 'JPEG'), ('ch1/page1.jpeg', 'JPEG'),
            ]))
            assets = Path(d) / 'assets'
            res = _parse_comic_archive(str(cbz), str(assets))
            self.assertEqual(res['pages'], 4)
            self.assertEqual(res['body_html'].count('<figure class="cr-page"'), 4)
            self.assertIn('data-cr="next"', res['body_html'])
            self.assertIn('ArrowLeft', res['body_html'])  # keyboard nav
            self.assertTrue(Path(res['cover_source']).exists())
            # full-path natural order: ch1/page1.jpeg, ch1/page2.jpg, ch1/page10.jpg, ch2/page1.png
            names = sorted(p.name for p in assets.iterdir())
            self.assertTrue(names[0].startswith('comic_doujin_') and names[0].endswith('_0001.jpeg'), names)
            self.assertTrue(names[-1].startswith('comic_doujin_') and names[-1].endswith('_0004.png'), names)

    def test_multiple_cbz_archives_do_not_overwrite_each_other(self):
        from PIL import Image
        from engines.m5_documents.documents import build_documents_library
        with tempfile.TemporaryDirectory() as d:
            ws, out = Path(d) / 'ws', Path(d) / 'out'
            cbz_red = _make_cbz(io.BytesIO(), [('p1.png', 'PNG'), ('p2.png', 'PNG')], color=(220, 20, 20))
            cbz_blue = _make_cbz(io.BytesIO(), [('p1.png', 'PNG'), ('p2.png', 'PNG')], color=(20, 40, 220))
            with patch.multiple(self.documents, WORKSPACES=str(ws), OUT_DIR=str(out)):
                res = build_documents_library(
                    'multi-comics', 'Multi Comics',
                    uploaded_files=[
                        {'name': 'vol1.cbz', 'content_b64': base64.b64encode(cbz_red).decode()},
                        {'name': 'vol2.cbz', 'content_b64': base64.b64encode(cbz_blue).decode()},
                    ],
                    use_ai=False, language='eng', enable_ftindex=False,
                    log=lambda *_: None, ui_theme='hanime', thumbnails=True)
            self.assertEqual(res['pages'], 2)
            archive = Archive(res['path'])
            paths = [e.path for e in archive.iter_by_path()] if hasattr(archive, 'iter_by_path') else []
            v1_pages = [p for p in paths if p.startswith('assets/comic_vol1_')]
            v2_pages = [p for p in paths if p.startswith('assets/comic_vol2_')]
            self.assertEqual(len(v1_pages), 2, paths)
            self.assertEqual(len(v2_pages), 2, paths)
            # Verify pixels actually belong to red vs blue (no overwrite)
            img1 = Image.open(io.BytesIO(bytes(archive.get_entry_by_path(v1_pages[0]).get_item().content)))
            img2 = Image.open(io.BytesIO(bytes(archive.get_entry_by_path(v2_pages[0]).get_item().content)))
            self.assertGreater(img1.getpixel((5, 5))[0], 180)
            self.assertGreater(img2.getpixel((5, 5))[2], 180)
            del archive

    def test_build_documents_library_with_cbz(self):
        import tempfile
        from engines.m5_documents.documents import build_documents_library
        with tempfile.TemporaryDirectory() as d:
            ws, out = Path(d) / 'ws', Path(d) / 'out'
            with patch.multiple(self.documents, WORKSPACES=str(ws), OUT_DIR=str(out)):
                cbz = _make_cbz(io.BytesIO(), [('p1.jpg', 'JPEG'), ('p2.png', 'PNG')])
                res = build_documents_library(
                    'doujin-shelf', 'Doujin Shelf',
                    uploaded_files=[{'name': 'sample.cbz', 'content_b64':
                                     base64.b64encode(cbz).decode()}],
                    use_ai=False, language='eng', enable_ftindex=False,
                    log=lambda *_: None, ui_theme='hanime', thumbnails=True)
            self.assertEqual(res['pages'], 1)
            self.assertTrue(Path(res['path']).exists())
            archive = Archive(res['path'])
            paths = [e.path for e in archive.iter_by_path()] if hasattr(archive, 'iter_by_path') else []
            self.assertIn('articles/sample.html', paths)
            self.assertTrue(any(p.startswith('assets/comic_') for p in paths), paths)
            self.assertTrue(any(p == 'books/sample.cbz' for p in paths), paths)
            article = (ws / 'doujin_shelf' / 'articles' / 'sample.html').read_text(encoding='utf-8')
            self.assertIn('data-ui="hanime"', article)   # Hanime doc theme applied
            self.assertIn('cr-page', article)             # comic reader embedded
            del archive

    def test_zip_comic_also_supported(self):
        import tempfile
        from engines.m5_documents.documents import build_documents_library
        with tempfile.TemporaryDirectory() as d:
            ws, out = Path(d) / 'ws', Path(d) / 'out'
            with patch.multiple(self.documents, WORKSPACES=str(ws), OUT_DIR=str(out)):
                zipped = _make_cbz(io.BytesIO(), [('cover.jpg', 'JPEG')])
                res = build_documents_library(
                    'zip-comic', 'Zip Comic',
                    uploaded_files=[{'name': 'album.zip', 'content_b64':
                                     base64.b64encode(zipped).decode()}],
                    use_ai=False, enable_ftindex=False, log=lambda *_: None)
            self.assertEqual(res['pages'], 1)
            article = (ws / 'zip_comic' / 'articles' / 'album.html').read_text(encoding='utf-8')
            self.assertIn('cr-page', article)

    def test_cbz_and_markdown_with_headings_together(self):
        from engines.m5_documents.documents import build_documents_library
        with tempfile.TemporaryDirectory() as d:
            ws, out, src = Path(d) / 'ws', Path(d) / 'out', Path(d) / 'books'
            src.mkdir()
            (src / 'guide.md').write_text('# Main Heading\n\n## Sub Section\n\nBody text.', encoding='utf-8')
            (src / 'vol1.cbz').write_bytes(_make_cbz(io.BytesIO(), [('001.png', 'PNG')]))
            with patch.multiple(self.documents, WORKSPACES=str(ws), OUT_DIR=str(out)):
                res = build_documents_library(
                    'mixed-shelf', 'Mixed Shelf', folder_path=str(src),
                    use_ai=False, enable_ftindex=False, ui_theme='hanime',
                    log=lambda *_: None)
            self.assertEqual(res['pages'], 2)
            archive = Archive(res['path'])
            data = bytes(archive.get_entry_by_path('data.js').get_item().content).decode('utf-8')
            self.assertIn('Main Heading', data)
            self.assertIn('vol1', data)
            del archive


if __name__ == '__main__':
    unittest.main(verbosity=2)

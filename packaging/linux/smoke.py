"""Exercise the packaged Hub in a disposable XDG directory, without a desktop."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return str(sock.getsockname()[1])


def request(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data, headers={
        'Content-Type': 'application/json', 'X-ZMK-Requested-With': '1'})
    with urllib.request.urlopen(req, timeout=45) as response:
        return response.read()


def api(url, body=None):
    return json.loads(request(url, body))


image = str(Path(sys.argv[1]).resolve())
with tempfile.TemporaryDirectory(prefix='ZIMS preview ') as folder:
    env = dict(os.environ, XDG_DATA_HOME=folder)
    for key in ('ZIMS_DATA_DIR', 'DISPLAY', 'WAYLAND_DISPLAY', 'BROWSER'):
        env.pop(key, None)
    root = Path(folder, 'zims', 'data')
    for attempt in range(2):
        for name in ('HUB', 'LUNA', 'LILITH', 'TERRA'):
            env['ZMK_' + name + '_PORT'] = port()
        hub = 'http://127.0.0.1:' + env['ZMK_HUB_PORT'] + '/'
        endpoint = hub + 'api/hub/'
        proc = subprocess.Popen([image, '--headless'], env=env)
        ready = False
        try:
            for _ in range(450):
                assert proc.poll() is None, proc.returncode
                try:
                    assert b'ZIM Maker Kit' in request(hub)
                    ready = True
                    break
                except OSError:
                    time.sleep(.2)
            assert ready, 'Hub startup timeout'
            if not attempt:
                for name in ('lilith', 'luna'):
                    service = api(endpoint+'service/start', {'id': name})
                    assert service['ok'], service
                    url = service['url'].rstrip('/')
                    assert b'data-theme="dark"' in request(url+'/')
                job = api(url+'/api/m1/stitch', dict(slug='sample', title='Sample classroom',
                    files=[dict(name='lesson.html', content='<html><body><h1>Planets</h1><p>This local classroom lesson describes the planets in our solar system.</p></body></html>')]))
                assert job.get('started'), job
                for _ in range(120):
                    state = api(url+'/api/job')
                    if state['state'] in ('done', 'error'):
                        break
                    time.sleep(.25)
                assert state['state']=='done', state
                print('Luna created ZIM and both studio UIs loaded', flush=True)
            assert (root/'luna/out/sample.zim').is_file()
            assert 'sample.zim' in str(api(endpoint+'zims'))
            if attempt:
                service = api(endpoint+'service/start', {'id':'terra'})
                assert service['ok'], service
                terra = service['url'].rstrip('/')
                assert b'Sample classroom' in request(terra+'/catalog/v2/entries')
                print('Restart, persistent library, Terra and OPDS OK', flush=True)
        finally:
            if ready and proc.poll() is None:
                api(endpoint+'shutdown', {})
            if not ready and proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=40)
        assert proc.returncode == 0

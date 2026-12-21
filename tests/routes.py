"""Exercise requests without requiring a TCP client."""
from pathlib import Path
import io,json,sys,types
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hub.server import HubHandler
class Client:
    def __init__(self,data):
        self.body=io.BytesIO(data)
        self.response=b''
    def makefile(self,*args,**kwargs):
        return self.body
    def sendall(self,b):
        self.response+=b
def get(path):
    c=Client(f'GET {path} HTTP/1.0\r\nHost: 127.0.0.1:8780\r\n\r\n'.encode())
    HubHandler(c,('127.0.0.1',1234),types.SimpleNamespace(server_port=8780))
    header,body=c.response.split(b'\r\n\r\n',1)
    assert b'200 OK' in header,header
    print(path,len(body))
    return body
page = get('/')
assert b'About me' in page and b'data-theme="dark"' in page
assert b'/*ZIMS_LOCALIZATION*/' not in page
assert b'Stop all &amp; exit' in page
for name in ('Español', '简体中文', 'Русский'):
    assert name.encode('utf-8') in page
if sys.platform == 'win32':
    health = json.loads(get('/api/hub/health'))
    assert 0 <= health['cpu'] <= 100 and 0 <= health['memory'] <= 100
    assert health['free'] >= 0 and set(health['services']) == {'lilith','luna','terra'}
assert get('/family.png').startswith(b'\x89PNG')
assert b'<svg' in get('/api/hub/qr.svg?text=test')
assert json.loads(get('/api/hub/status'))['version']=='2.3.2'
assert 'zims' in json.loads(get('/api/hub/zims'))

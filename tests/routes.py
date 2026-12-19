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
assert b'About me' in get('/')
assert get('/family.png').startswith(b'\x89PNG')
assert b'<svg' in get('/api/hub/qr.svg?text=test')
assert json.loads(get('/api/hub/status'))['version']=='2.1.0'
assert 'zims' in json.loads(get('/api/hub/zims'))

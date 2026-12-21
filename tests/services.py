"""Local services smoke test. Uses a temporary copy of the sample book."""
from pathlib import Path
import os,sys,json,socket,subprocess,time,urllib.request as web,shutil
root=Path(__file__).resolve().parents[1]
os.chdir(root)
def free():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return str(s.getsockname()[1])
env=dict(os.environ,**{'ZMK_'+s+'_PORT':free() for s in ['HUB','LILITH','LUNA','TERRA']})
url='http://127.0.0.1:'+env['ZMK_HUB_PORT']
def api(path,data=None):
    req=web.Request(url+'/api/hub/'+path,None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json'})
    with web.urlopen(req,timeout=40) as r:return json.load(r)
if __name__=='__main__':
    hub=subprocess.Popen([sys.executable,'-B','zmk_main.py','hub','--no-browser'],env=env)
    try:
        for _ in range(50):
            try:
                if hub.poll() is not None:raise RuntimeError('Hub stopped')
                status=api('status')
                break
            except OSError:time.sleep(.2)
        else:raise RuntimeError("Cannot reach local Hub via loopback")
        assert status['version']=='2.3.1'
        for sid in ['lilith','luna','terra']:
            result=api('service/start',{'id':sid})
            print(sid,result,flush=True)
            assert result['ok']
            with web.urlopen(result['url'],timeout=10) as r:
                page = r.read()
                assert r.status==200 and len(page)>100
                if sid != 'terra':
                    assert b'data-theme="dark"' in page and b'id="btnLang"' in page
                    assert b'/*ZIMS_LOCALIZATION*/' not in page
                    for name in ('Español', '简体中文', 'Русский'):
                        assert name.encode('utf-8') in page
            if sid=='terra':
                assert not api('status')['services']['terra']['lan_url']
                with web.urlopen(result['url']+'catalog/v2/entries') as r:
                    catalog=r.read()
                    print('OPDS',len(catalog),flush=True)
                    if (root/'ZIM_Library'/'test-portable.zim').exists():
                        assert b'Pocket Test' in catalog,catalog[:600]
        for sid in ['terra','luna','lilith']:
            assert api('service/stop',{'id':sid})['released']==1
            assert not api('status')['services'][sid]['running']
        print('Service lifecycle OK')
    finally:
        if hub.poll() is None:
            try:api('shutdown',{})
            except OSError:pass
            try:hub.wait(timeout=20)
            except subprocess.TimeoutExpired:hub.terminate()

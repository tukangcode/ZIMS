"""Exercise the actual processes, even on a machine with loopback clients blocked."""
import os,sys,socket
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
os.chdir(root)
from hub import server
if __name__=='__main__':
    # A live listener must still be detected when it allows address reuse.
    with socket.socket() as live:
        if os.name == 'posix':
            live.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        live.bind(('127.0.0.1', 0))
        live.listen()
        assert server._port_open(live.getsockname()[1])
    try:
        for sid,svc in server.SERVICES.items():
            with socket.socket() as s:
                s.bind(('127.0.0.1',0))
                svc['port']=s.getsockname()[1]
            result=server.start_service(sid)
            print(sid,result,flush=True)
            assert result['ok']
            assert server._listening(svc)
            assert not server._hub_status()['services'][sid]['lan_url']
    finally:
        server.stop_all_services()
    for svc in server.SERVICES.values():
        assert not server._port_open(svc['port'])
    print('All managed listeners stopped.')

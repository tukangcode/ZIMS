"""
zmk_main.py — Unified Slim Single-Binary Entrypoint for ZIM Maker Kit v2.0 (GPL-3.0-or-later).

Usage:
  ZIMMakerKit.exe              -> Launch Unified Control Hub (http://127.0.0.1:8780)
  ZIMMakerKit.exe hub [...]    -> Launch Unified Control Hub with CLI flags
  ZIMMakerKit.exe lilith [...] -> Launch Lilith Video/Audio Studio (:8788)
  ZIMMakerKit.exe luna [...]   -> Launch Luna Web/Wiki/Docs/PDF-EPUB Studio (:8789)
  ZIMMakerKit.exe terra [...]  -> Launch Terra Offline ZIM HTTPS/Sneakernet Server (:8443)
"""
import os
import sys

if getattr(sys, 'frozen', False):
    _MEI = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(sys.executable)))
    if hasattr(os, 'add_dll_directory') and os.path.isdir(_MEI):
        os.add_dll_directory(_MEI)
    _SRC_ROOT = _MEI
else:
    _SRC_ROOT = os.path.dirname(os.path.abspath(__file__))

for _p in (_SRC_ROOT, os.path.join(_SRC_ROOT, 'luna'), os.path.join(_SRC_ROOT, 'lilith'), os.path.join(_SRC_ROOT, 'terra')):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def main():
    os.environ['PATH'] = os.path.join(_SRC_ROOT, 'bin') + os.pathsep + os.environ.get('PATH', '')
    os.environ['PYTHONUTF8'] = '1'
    os.environ['ZMK_ROOT'] = _SRC_ROOT
    args = sys.argv[1:]
    mode = 'hub'
    rest = args
    if args and args[0].lower() in ('hub', 'lilith', 'luna', 'terra'):
        mode = args[0].lower()
        rest = args[1:]

    if mode == 'lilith':
        from lilith import server as lilith_server
        lilith_server.main(rest)
    elif mode == 'luna':
        from luna import server as luna_server
        luna_server.main(rest)
    elif mode == 'terra':
        from terra import server as terra_server
        terra_server.main(rest)
    else:
        from hub import server as hub_server
        hub_server.main(rest)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        if getattr(sys, 'frozen', False):
            import time
            import traceback
            log_p = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), 'zmk_error.log')
            with open(log_p, 'a', encoding='utf-8') as fh:
                fh.write(f'\n--- {time.strftime("%Y-%m-%d %H:%M:%S")} ({sys.argv}) ---\n')
                traceback.print_exc(file=fh)
        raise

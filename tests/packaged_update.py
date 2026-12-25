"""Exercise an installed launcher through a local audio update, without network access."""
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import wave


def main(launcher):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        src = root / 'media'
        src.mkdir()
        before, after = root / 'first.zim', root / 'next.zim'

        def run(*args):
            result = subprocess.run([*launcher, *map(str, args)], capture_output=True, timeout=120,
                                    env=dict(os.environ, ZIMS_DATA_DIR=folder, LILITH_DATA_DIR=folder))
            if result.returncode:
                raise RuntimeError((args, result.stdout[-1500:], result.stderr[-1500:]))
            return result.stdout.decode('utf-8', errors='replace')

        def preview(path):
            text = run('update', path, src, '--json')
            # AppRun prints its writable data directory before forwarding the command.
            start = next(i for i, line in enumerate(text.splitlines()) if line.strip() == '{')
            return json.loads('\n'.join(text.splitlines()[start:]))

        def tone(name, hz):
            with wave.open(str(src / name), 'wb') as out:
                out.setparams((1, 2, 16000, 0, 'NONE', ''))
                samples = (int(8000 * math.sin(2 * math.pi * hz * i / 16000)) for i in range(16000))
                out.writeframes(struct.pack('<16000h', *samples))

        tone('one.wav', 440)
        run('build', 'media', src, '--audio-only', '-o', before)
        old = before.read_bytes()
        tone('two.wav', 550)
        (src / 'copy.wav').write_bytes((src / 'one.wav').read_bytes())
        plan = preview(before)
        assert plan['counts'] == dict(new=1, unchanged=1, duplicate=1, title=0, changed=0, unverified=0), plan
        run('update', before, src, '--apply', '--expect', plan['token'], '-o', after)
        run('verify', after)
        check = preview(after)
        assert check['revision'] == 2 and check['counts']['unchanged'] == 2, check
        assert old == before.read_bytes()
        print('Packaged Lilith update passed. Original intact, duplicate skipped, revision 2 verified.')


if __name__ == '__main__':
    main(sys.argv[1:])

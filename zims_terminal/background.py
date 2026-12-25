"""Detached ZIMS builds. A private sidecar records results independently of log text."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from . import jobs


def directory():
    return Path.home() / '.local' / 'state' / 'zims'


def clean(value):
    return ''.join(c if c.isprintable() else ' ' for c in str(value))


def save(path, record):
    # Readers should see either the previous record or a complete new one.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w') as tmp:
        json.dump(record, tmp)
    try:
        os.replace(tmp.name, path.with_suffix('.json'))
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def start(argv, args):
    state = directory()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    launcher = Path(__file__).resolve().parents[1] / 'zims.py'
    appimage = os.environ.get('APPIMAGE') if os.name != 'nt' else None
    if appimage and os.path.isfile(appimage):
        # Re-enter the AppImage so APPIMAGE_EXTRACT_AND_RUN=1 keeps its own mount alive.
        cmd = [appimage, '--terminal', *argv]
    else:
        cmd = [sys.executable, '-B', '-u', '-X', 'utf8', str(launcher), *argv]
    options = {'start_new_session': True}
    if os.name == 'nt':
        options = {'creationflags': subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    output = (args.output or jobs.default_output(args.kind, args.source)).expanduser().absolute()
    with tempfile.NamedTemporaryFile(dir=state, prefix='build-', suffix='.log', delete=False) as log:
        path = Path(log.name)
        record = dict(start=time.time(), kind=args.kind, output=str(output))
        save(path, record)
        try:
            process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                       env=dict(os.environ, ZIMS_BUILD_LOG=path.name), close_fds=True, **options)
        except OSError:
            save(path, dict(record, status='Failed'))
            raise
    print(f'Started background build (PID {process.pid}). Check with zims jobs {path.stem[6:]}')
    print(f'Log: {path}')


def identity(pid):
    # Android may restrict access to /proc. Never infer success from a missing PID.
    try:
        import psutil
        proc = psutil.Process(pid)
        return proc.create_time() if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE else 0
    except (ImportError, OSError, RuntimeError):
        return None
    except psutil.NoSuchProcess:
        return 0
    except psutil.Error:
        return None


def run(name, args):
    if not re.fullmatch(r'build-[a-zA-Z0-9_-]+\.log', name):
        raise ValueError('Invalid job name')
    path = directory() / name
    record = json.loads(path.with_suffix('.json').read_text(encoding='utf8'))
    record.update(pid=os.getpid(), created=identity(os.getpid()))
    save(path, record)
    status = 'Failed'
    try:
        jobs.build(args)
        status = 'Completed'
    except KeyboardInterrupt:
        status = 'Interrupted'
        raise
    finally:
        save(path, dict(record, status=status, end=time.time()))


def read(path):
    try:
        record = json.loads(path.with_suffix('.json').read_text(encoding='utf8'))
        if not isinstance(record, dict):
            raise ValueError()
    except (OSError, ValueError):
        return dict(status='Log only')
    if 'status' not in record:
        pid = record.get('pid')
        if not pid:
            record['status'] = 'Starting' if time.time() - record.get('start', 0) < 30 else 'Interrupted'
        else:
            created = identity(pid)
            if created is None:
                record['status'] = 'Unknown'
            elif not created or record.get('created') not in (None, created):
                record['status'] = 'Interrupted'
            else:
                record['status'] = 'Running'
    return record


def history():
    rows = [(p, read(p)) for p in directory().glob('build-*.log') if p.is_file() and not p.is_symlink()]
    return sorted(rows, key=lambda row: (row[1]['status'] in ('Running', 'Starting'),
                                         row[1].get('start', 0)), reverse=True)


def details(path, record, lines=12):
    with path.open('rb') as stream:
        stream.seek(max(0, os.fstat(stream.fileno()).st_size - 32768))
        tail = stream.read().decode('utf8', errors='replace').splitlines()
    heading = f"{record['status']}  {record.get('kind', '')}  PID {record.get('pid', '-')}"
    info = [clean(heading)]
    if record.get('start'):
        elapsed = max(0, int(record.get('end', time.time()) - record['start']))
        started = time.strftime('%d %b %H:%M', time.localtime(record['start']))
        info.append(f'{started}  {elapsed}s' if 'end' in record or record['status'] == 'Running' else started)
    info.append(clean(record.get('output', path.name)))
    return info + [clean(line) for line in tail[-lines:]]


def show(identifier, lines):
    rows = history()
    if identifier:
        for path, record in rows:
            if identifier == path.stem[6:]:
                print(*details(path, record, lines), sep='\n')
                print('Log:', clean(path))
                return
        raise ValueError('Unknown job. Run zims jobs for the list.')
    if not rows:
        print('No background builds yet. Use zims build ... --background')
    for path, record in rows:
        print(clean(f"{path.stem[6:]}  {record['status']:12}  PID {record.get('pid', '-')}  "
                    f"{record.get('kind', '')}  {record.get('output', path.name)}"))

"""Termux integration and detached jobs. No Android SDK or root required."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def is_termux():
    return os.environ.get('PREFIX', '').rstrip('/').endswith('/com.termux/files/usr')


def downloads():
    directory = Path.home() / 'storage' / 'downloads'
    return directory if directory.is_dir() and os.access(directory, os.W_OK) else None


def require_writer():
    """Reject reader-only wheels before doing any network or conversion work."""
    try:
        from libzim.writer import Creator, FileProvider, Hint  # noqa: F401
    except (ImportError, OSError) as exc:
        fix = ('Run bash install-termux.sh in the checkout.' if is_termux()
               else 'Install a writer-enabled libzim from requirements.txt.')
        raise RuntimeError(f'Cannot create ZIMs. libzim.writer unavailable ({exc}). {fix}') from exc


def open_archive(path):
    path = path.expanduser().resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != '.zim':
        raise ValueError('Choose a .zim file')
    opener = shutil.which('termux-open')
    if not opener:
        raise RuntimeError('Opening a ZIM in Android requires termux-open. Install Kiwix Android on your phone.')
    subprocess.run([opener, '--view', '--chooser', '--content-type', 'application/octet-stream',
                    str(path)], check=True)
    print('Choose Kiwix in Android to read the archive.')


def background(argv):
    """Keep shell quoting and caller paths intact. Never run a command string."""
    state = Path.home() / '.local' / 'state' / 'zims'
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    launcher = Path(__file__).resolve().parents[1] / 'zims.py'
    cmd = [sys.executable, '-B', '-u', '-X', 'utf8', str(launcher), *argv]
    options = {'start_new_session': True}
    if os.name == 'nt':
        options = {'creationflags': subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    with tempfile.NamedTemporaryFile(dir=state, prefix='build-', suffix='.log', delete=False) as log:
        process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                   close_fds=True, **options)
    print(f'Started background build (PID {process.pid}). Check the log for the final result.')
    print(f'Log: {log.name}')

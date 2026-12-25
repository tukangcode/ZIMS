"""Termux integration and detached jobs. No Android SDK or root required."""
import os
from pathlib import Path
import shutil
import subprocess
import time


def is_termux():
    return os.environ.get('PREFIX', '').rstrip('/').endswith('/com.termux/files/usr')


def downloads():
    directory = Path.home() / 'storage' / 'downloads'
    return directory if accessible(directory, write=True) else None


def accessible(directory, *, write=False):
    mode = os.R_OK | os.X_OK | (os.W_OK if write else 0)
    return directory.is_dir() and os.access(directory, mode)


def storage_status():
    directory = Path.home() / 'storage' / 'downloads'
    if downloads():
        return 'Ready'
    if accessible(directory):
        return 'Read only'
    return 'Check permission' if directory.is_symlink() or directory.exists() else 'Not set up'


def setup(action):
    if not is_termux():
        raise RuntimeError('Setup is only available inside Termux.')
    if action == 'storage':
        if downloads():
            print('Downloads ready:', downloads())
            return 0
        tool = shutil.which('termux-setup-storage')
        if not tool:
            raise RuntimeError('Missing termux-setup-storage. Run pkg install termux-tools')
        storage = Path.home() / 'storage'
        if storage.is_symlink() or (storage.is_dir() and any(not p.is_symlink() for p in storage.iterdir())):
            raise RuntimeError('Move personal files out of ~/storage before rebuilding its shortcuts. '
                               'You can also check Termux permissions in Android Settings.')
        print('Allow storage access in Android. Termux may ask to rebuild ~/storage shortcuts.', flush=True)
        if subprocess.call([tool]) != 0:
            raise RuntimeError('Storage setup was cancelled or failed. You can still work in ~.')
        # The Android permission activity can finish after the shell tool returns.
        for _ in range(20):
            if downloads():
                print('Downloads ready:', downloads())
                return 0
            time.sleep(0.4)
        raise RuntimeError('Downloads still unavailable. Check Android Settings > Apps > Termux > '
                           'Permissions, then refresh Setup. Files under ~ still work.')
    if action not in ('basic', 'full'):
        raise ValueError('Unknown install option')
    root = Path(__file__).resolve().parents[1]
    command = ['bash', str(root / 'install-termux.sh')]
    if action == 'full':
        command.append('--full')
    # Use the system Python for venv creation even when called from the ZIMS venv.
    env = dict(os.environ, PATH=os.path.join(os.environ['PREFIX'], 'bin') + os.pathsep + os.environ['PATH'])
    return subprocess.call(command, cwd=root, env=env)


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

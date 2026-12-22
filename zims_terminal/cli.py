"""One parser for both scripted jobs and interactive command previews."""
import argparse
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from . import jobs, mobile

ROOT = Path(__file__).resolve().parents[1]
TERMUX_READER = ROOT / '.venv-termux' / 'bin' / 'zims-reader'
BUILDERS = {
    'books': 'Books and documents (PDF, EPUB, Markdown, TXT)',
    'web': 'Website from an HTTP(S) URL',
    'html': 'Saved HTML and Markdown',
    'warc': 'WARC, WARC.GZ or WACZ capture',
    'media': 'Video and audio (folder, URL or @channel)',
}
THEMES = ('kindle', 'minimal', 'openlibrary', 'gutenberg')


def bounded(low, high):
    def parse(s):
        n = int(s)
        if not low <= n <= high:
            raise argparse.ArgumentTypeError(f'expected {low} to {high}')
        return n
    return parse


def parser():
    root = argparse.ArgumentParser(prog='zims', description='ZIM Maker Studio | Linux, Windows and Termux',
                                   epilog='Run zims without arguments for the interactive menu.')
    commands = root.add_subparsers(dest='command', required=True)
    commands.add_parser('tui', help='Open the terminal menu')
    commands.add_parser('doctor', help='Check dependencies and optional tools')
    gui = commands.add_parser('gui', help='Launch the existing browser Hub')
    gui.add_argument('--no-browser', action='store_true')
    gui.add_argument('--port', type=bounded(1, 65535))
    verify = commands.add_parser('verify', help='Check a ZIM and print SHA-256')
    verify.add_argument('archive', type=Path)
    if mobile.is_termux():
        opener = commands.add_parser('open', help='Open a ZIM with Kiwix via the Android chooser')
        opener.add_argument('archive', type=Path)
    serve = commands.add_parser('serve', help='Serve one library with Terra and Kiwix')
    serve.add_argument('folder', type=Path)
    serve.add_argument('--port', type=bounded(1, 65535), default=8443, help='Preferred port (8443)')
    hosts = serve.add_mutually_exclusive_group()
    hosts.add_argument('--host', choices=['127.0.0.1'], default='127.0.0.1', help='Local only (default)')
    hosts.add_argument('--lan', action='store_true', help='Share over HTTP on all IPv4 interfaces without a password')
    build = commands.add_parser('build', help='Build and verify a new ZIM')
    types = build.add_subparsers(dest='kind', required=True)
    for name, description in BUILDERS.items():
        # Detached jobs must be able to strip the exact --background option.
        p = types.add_parser(name, allow_abbrev=False, help=description, description=description)
        p.add_argument('source', help={'web': 'Starting URL', 'warc': 'Capture file',
                       'media': 'Media folder, HTTP(S) URL or @channel'}.get(name, 'Source folder'))
        p.add_argument('-o', '--output', type=Path, help='Destination .zim (default ./<source>.zim)')
        p.add_argument('--title', help='Archive title (default output stem)')
        p.add_argument('--force', action='store_true', help='Replace an existing ZIM only after verification')
        p.add_argument('--low-memory', action=argparse.BooleanOptionalAction, default=mobile.is_termux(),
                       help='One ZIM worker, one video encoding thread, no book covers (default on Termux)')
        p.add_argument('--background', action='count', default=0, help='Run separately and print a private log path')
        if name == 'books':
            p.add_argument('--theme', choices=THEMES, default=THEMES[0])
            p.add_argument('--pick', action='append', help='Include a relative document path (repeatable)')
        elif name == 'web':
            p.add_argument('--max-pages', type=bounded(1, 5000), default=20, help='Page limit (default 20)')
            p.add_argument('--depth', type=bounded(0, 8), default=2, help='Link depth, 0 for seed only (default 2)')
        elif name == 'media':
            p.add_argument('--audio-only', action='store_true', help='Encode audio as AAC')
            p.add_argument('--limit', type=bounded(1, 100), help='Maximum items (online default 10, local default all)')
            p.add_argument('--pick', action='append', help='Include a media ID from the menu (repeatable)')
    return root


def doctor():
    print('Python', sys.version.split()[0], sys.executable)
    missing = []
    for module in ('libzim', 'lxml', 'PIL', 'cryptography', 'psutil', 'pypdf', 'yt_dlp', 'prompt_toolkit'):
        present = importlib.util.find_spec(module) is not None
        if not present:
            missing.append(module)
        print(f'  {module:16} {"OK" if present else "missing"}')
    try:
        mobile.require_writer()
        print('  libzim.writer    OK')
    except RuntimeError as exc:
        missing.append('libzim.writer')
        print(f'  {exc}')
    if mobile.is_termux():
        print('Android downloads:', mobile.downloads() or 'Unavailable. Run termux-setup-storage for access.')
    print('External tools (only needed for the indicated features)')
    tools = [('ffmpeg', 'media'), ('yt-dlp', 'online media')]
    if mobile.is_termux():
        tools.append((str(TERMUX_READER), 'serve'))
    else:
        tools.extend([('kiwix-serve', 'serve'), ('kiwix-manage', 'library metadata')])
    for tool, feature in tools:
        print(f'  {Path(tool).name:16} {shutil.which(tool) or "missing"} ({feature})')
    if missing:
        print('Run bash install-termux.sh' if mobile.is_termux() else
              'Install source dependencies with python -m pip install -r requirements.txt')
    return int(bool(missing))


def serve(args):
    folder = args.folder.expanduser().resolve(strict=True)
    if not folder.is_dir():
        raise ValueError('Select a folder containing ZIM files')
    reader = None
    if mobile.is_termux():
        reader = shutil.which(str(TERMUX_READER))
        if not reader:
            raise RuntimeError('Install the Termux reader with bash install-termux.sh --full')
    if args.lan:
        print('Sharing on all IPv4 interfaces without authentication. Use a trusted LAN only.', flush=True)
    # Keep the transient catalog separate from the Hub and its library watcher.
    with tempfile.TemporaryDirectory(prefix='zims-serve-') as tmp:
        os.environ['TERRA_DATA_DIR'] = str(Path(tmp) / 'terra')
        from terra import server
        server.main(['--no-browser', '--http', '--port', str(args.port),
                     '--host', '0.0.0.0' if args.lan else args.host],
                    library_dir=str(folder), termux_reader=reader)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cli = parser()
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if not argv and not interactive:
        cli.print_help()
        return 0
    args = cli.parse_args(argv or ['tui'])
    try:
        if args.command == 'tui':
            if not interactive:
                cli.error('the menu needs an interactive terminal. Use zims --help for scripted commands.')
            from . import tui
            return tui.run()
        if args.command == 'doctor':
            return doctor()
        if args.command == 'gui':
            return subprocess.call([sys.executable, '-B', '-X', 'utf8', str(ROOT / 'zmk_main.py'),
                                    'hub', *argv[1:]])
        if args.command == 'serve':
            serve(args)
        elif args.command == 'verify':
            jobs.verify(args.archive.expanduser())
        elif args.command == 'open':
            mobile.open_archive(args.archive)
        elif args.command == 'build':
            mobile.require_writer()
            if args.background:
                # Remove only the option, never a positional argument after --.
                for _ in range(args.background):
                    argv.remove('--background')
                mobile.background(argv)
            else:
                jobs.build(args)
        return 0
    except KeyboardInterrupt:
        print('Cancelled.', file=sys.stderr)
        return 130
    except ImportError as exc:
        print(f'ZIMS: {exc}. Run zims doctor and install requirements.txt.', file=sys.stderr)
        return 1
    except Exception as exc:
        print(f'ZIMS: {exc}', file=sys.stderr)
        return 1

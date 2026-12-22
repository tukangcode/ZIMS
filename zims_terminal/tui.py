"""Keyboard menus which preview and run the same commands as the CLI."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

from prompt_toolkit import prompt
from prompt_toolkit.application import Application
from prompt_toolkit.completion import PathCompleter
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, Layout
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import CheckboxList, Label, RadioList
from prompt_toolkit.utils import get_cwidth

from . import jobs, mobile
from .cli import BUILDERS, ROOT, THEMES

STYLE = Style.from_dict({
    'heading': 'bold ansicyan', 'hint': 'ansigreen',
    'radio-selected': 'reverse bold', 'checkbox-selected': 'reverse bold',
})
HOME = [
    ('books', 'PDF & EPUB books      Luna'),
    ('web',   'Website               Luna'),
    ('media', 'Video & audio         Lilith'),
    ('html',  'HTML & Markdown       Luna'),
    ('warc',  'WARC & WACZ           Luna'),
    ('verify', 'Verify an archive     Hub'),
    ('serve',  'Serve a library       Terra'),
    ('doctor', 'Check dependencies'),
    ('gui',    'Open the browser Hub'),
]


PHONE_HOME = [
    ('books', 'Books / PDF / EPUB'), ('web', 'Website'), ('media', 'Video / audio'),
    ('html', 'HTML / Markdown'), ('warc', 'WARC / WACZ'), ('verify', 'Verify ZIM'),
    ('serve', 'Serve library'), ('doctor', 'Check setup'), ('open', 'Open in Kiwix'),
]


def compact():
    return mobile.is_termux() or shutil.get_terminal_size().columns < 56


def fit(text, cells):
    """Do not let long filenames or wide characters push controls off screen."""
    if get_cwidth(text) <= cells:
        return text
    # Keep short labels and file extensions visible on the same line.
    prefix = text[:7] if cells >= 20 else ''
    suffix = []
    cells -= get_cwidth(prefix) + 1
    for char in reversed(text):
        cells -= get_cwidth(char)
        if cells < 0:
            break
        suffix.append(char)
    return prefix + '…' + ''.join(reversed(suffix))


class Back(Exception):
    pass


def menu(title, options, *, checked=None, help_text=''):
    """Use real terminal widgets for scrolling, Windows keys and Unicode input."""
    multiple = checked is not None
    if not options:
        raise ValueError('No supported files found')
    options = [(key, ''.join(c if c.isprintable() else ' ' for c in text)) for key, text in options]
    if compact():
        cells = max(8, shutil.get_terminal_size().columns - 8)
        options = [(key, fit(text, cells)) for key, text in options]
    if multiple:
        widget = CheckboxList(values=options, default_values=checked)
    else:
        options = [(value, f'{n}  {label}') for n, (value, label) in enumerate(options, 1)]
        widget = RadioList(values=options, select_on_focus=True, open_character='',
                           select_character='>', close_character='')
    keys = KeyBindings()
    hint = ('Space toggle' if multiple else 'Number select') + '  |  Up/Down  Enter  Esc back  ? help  Q quit'
    if compact():
        hint = ('Space mark' if multiple else 'Enter OK') + '  Esc back  ?  Q'
    footer = Label(hint, style='class:hint')

    @keys.add('?', eager=True)
    def explain(event):
        footer.text = (help_text or 'Use arrows to move and Enter to accept. Press Esc to go back.') if footer.text == hint else hint

    @keys.add('escape')
    def back(event):
        event.app.exit(exception=Back())

    @keys.add('c-c', eager=True)
    @keys.add('c-d', eager=True)
    @keys.add('q', eager=True)
    @keys.add('Q', eager=True)
    def quit_menu(event):
        event.app.exit(exception=EOFError())

    @keys.add('enter', eager=True)
    def accept(event):
        if multiple and not widget.current_values:
            footer.text = 'Select at least one item with Space or press Esc.'
            return
        event.app.exit(result=list(widget.current_values) if multiple else widget.current_value)

    if not multiple:
        def number(event):
            event.app.exit(result=options[int(event.data) - 1][0])
        for n in range(1, min(9, len(options)) + 1):
            keys.add(str(n), eager=True)(number)

    layout = HSplit([Label('ZIMS / ' + title, style='class:heading'), widget, footer])
    app = Application(layout=Layout(layout, focused_element=widget), style=STYLE,
                      key_bindings=keys, erase_when_done=True)
    return app.run()


def ask(label, default='', path=False):
    keys = KeyBindings()

    @keys.add('escape')
    def cancel(event):
        event.app.exit(exception=Back())

    while True:
        value = prompt(label + ' > ', default=default, key_bindings=keys,
                       completer=PathCompleter(expanduser=True) if path else None,
                       complete_while_typing=False).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if value and all(c.isprintable() for c in value):
            return value
        print('Enter a value or press Esc.')


def path_prompt(label, default='', *, output=False):
    folder = mobile.downloads() if mobile.is_termux() else None
    if folder:
        choice = menu(label, [('type', 'Type path or URL' if 'URL' in label else 'Type path'),
                              ('downloads', 'Downloads'), ('shared', 'Shared storage')])
        if choice != 'type':
            base = folder if choice == 'downloads' else Path.home() / 'storage' / 'shared'
            default = os.path.join(base, Path(default).name if output else '')
    hint = ' [Tab]' if compact() else ' [Tab completes, Esc back]'
    return ask(label + hint, default, path=True)


def command_text(argv):
    local = ROOT == Path.cwd()
    if mobile.is_termux():
        return shlex.join(['bash', 'zims' if local else str(ROOT / 'zims'), *argv])
    if os.name == 'nt':
        # Render PowerShell syntax. Execution below always uses an argument list.
        def quote(s):
            return "'" + s.replace("'", "''") + "'"
        launcher = r'.\zims.cmd' if local else str(ROOT / 'zims.cmd')
        return '& ' + ' '.join(quote(s) for s in [launcher, *argv])
    return shlex.join(['./zims' if local else str(ROOT / 'zims'), *argv])


def execute(argv):
    child = subprocess.Popen([sys.executable, '-B', '-X', 'utf8', str(ROOT / 'zims.py'), *argv])
    try:
        status = child.wait()
    except KeyboardInterrupt:
        # The foreground child receives the same Ctrl+C. Let it clean up.
        status = child.wait()
    if status:
        print(f'Command exited with status {status}.')
    return status


def choose_items(kind, source, limit, picks):
    if kind == 'books':
        choices = [(key, key) for key in jobs.documents(Path(source).expanduser())]
    else:
        print('Listing media...', flush=True)
        with jobs.cancellable() as stop:
            media = jobs.media_items(source, limit, stop)
        choices = [(key, item['title']) for key, item in media.items()]
    values = menu('Select items', choices, checked=picks or [k for k, _ in choices],
                  help_text='Space includes or excludes an item. Enter returns to the review.')
    # Keep the exact reviewed IDs if an online channel changes before download.
    if kind == 'media' and jobs.online(source):
        return values
    return [] if len(values) == len(choices) else values


def build_menu(kind, source):
    output = str(jobs.default_output(kind, source))
    title, theme, picks = '', THEMES[0], []
    audio = False
    phone = mobile.is_termux()
    low_memory, background = phone, False
    limit = 10 if kind == 'media' and jobs.online(source) else None
    pages, depth = 20, 2
    while True:
        argv = ['build', kind, source, '-o', output]
        if title:
            argv += ['--title', title]
        exists = Path(output).expanduser().exists()
        choices = [('run', 'Replace existing archive...' if exists else 'Build and verify'),
                   ('output', 'Output   ' + output), ('title', 'Title    ' + (title or Path(output).stem))]
        if kind == 'books':
            argv += ['--theme', theme]
            choices.append(('theme', 'Theme    ' + theme))
        if kind == 'web':
            argv += ['--max-pages', str(pages), '--depth', str(depth)]
            choices.append(('limits', f'Limits   {pages} pages, depth {depth}'))
        if kind == 'media':
            if audio:
                argv.append('--audio-only')
            choices.append(('format', 'Format   ' + ('Audio only' if audio else 'Video + audio')))
            if limit:
                argv += ['--limit', str(limit)]
                choices.append(('limit', f'Limit    {limit} items'))
        if kind in ('books', 'media'):
            argv.extend('--pick=' + key for key in picks)
            choices.append(('pick', 'Items    ' + (str(len(picks)) + ' selected' if picks else 'All in range')))
        if phone:
            choices.append(('low', 'Low RAM  ' + ('On' if low_memory else 'Off')))
            choices.append(('background', 'Background  ' + ('On' if background else 'Off')))
            if not low_memory:
                argv.append('--no-low-memory')
            if background:
                argv.append('--background')
        if exists:
            argv.append('--force')
        preview = command_text(argv)
        limit_width = max(18, shutil.get_terminal_size().columns - 2) if compact() else 220
        if get_cwidth(preview) > limit_width:
            preview = fit(preview, limit_width)
            choices.append(('show', 'Show full command'))
        action = menu('Review\n' + preview, choices, help_text=BUILDERS[kind] + '. Esc changes the source.')
        try:
            if action == 'run':
                confirm = [(False, 'Keep existing file'), (True, 'Replace after verification')]
                if exists and not menu('Replace ' + output + '?', confirm):
                    continue
                status = execute(argv)
                if phone and status == 0 and not background and shutil.which('termux-open'):
                    if menu('Verified', [(False, 'Home'), (True, 'Open in Kiwix')]):
                        execute(['open', output])
                return
            if action == 'low':
                low_memory = not low_memory
            if action == 'background':
                background = not background
            if action == 'show':
                print(command_text(argv))
            if action == 'output':
                output = path_prompt('Output .zim', output, output=True)
            if action == 'title':
                title = ask('Title', title or Path(output).stem)
            if action == 'theme':
                theme = menu('Bookshelf theme', [(t, t) for t in THEMES])
            if action == 'limits':
                pages, depth = menu('Crawl limit', [((1, 0), 'Starting page only'),
                                     ((20, 2), '20 pages, depth 2'), ((100, 3), '100 pages, depth 3')])
            if action == 'format':
                audio = not audio
            if action == 'limit':
                limit = menu('Maximum online items', [(n, str(n)) for n in (1, 5, 10, 25, 50, 100)])
                picks = []
            if action == 'pick':
                picks = choose_items(kind, source, limit, picks)
        except Back:
            continue
        except (OSError, ValueError, RuntimeError) as exc:
            jobs.log(exc)


def task(kind):
    if kind in ('doctor', 'gui'):
        execute([kind])
        return
    labels = {'web': 'Website URL', 'warc': 'Capture file', 'media': 'Folder, URL or @channel',
              'verify': 'ZIM file', 'open': 'ZIM file', 'serve': 'Library folder'}
    source = ''
    while True:
        label = labels.get(kind, 'Source folder')
        if compact() and kind == 'media':
            label = 'Path, URL or @handle'
        source = ask(label + ' [Esc back]', source) if kind == 'web' else path_prompt(label, source)
        try:
            if kind in BUILDERS:
                build_menu(kind, source)
            else:
                argv = [kind, source]
                if kind == 'serve':
                    lan = menu('Access', [(False, 'This computer only'),
                                          (True, 'Trusted LAN / public to network, no password')])
                    if lan:
                        argv.append('--lan')
                preview = command_text(argv)
                if compact():
                    preview = fit(preview, max(18, shutil.get_terminal_size().columns - 2))
                if menu('Review\n' + preview, [(True, 'Start'), (False, 'Change source')]):
                    execute(argv)
                else:
                    continue
            return
        except Back:
            continue


def run():
    # Imports bind engine data paths. Only the listing modules use this scratch
    # area, so a Hub started from the menu keeps the user's original data paths.
    with tempfile.TemporaryDirectory(prefix='zims-menu-') as tmp:
        with jobs.engine_dirs(tmp):
            from lilith import pipeline  # noqa: F401
            from engines.m5_documents import documents  # noqa: F401
        return home()


def home():
    try:
        while True:
            try:
                phone = mobile.is_termux()
                kind = menu('Termux' if phone else 'Home', PHONE_HOME if phone else HOME,
                            help_text='Press a number or use arrows and Enter. Esc goes back.')
            except Back:
                return 0
            try:
                task(kind)
            except Back:
                continue
            except (OSError, ValueError, RuntimeError) as exc:
                jobs.log(exc)
    except EOFError:
        return 0

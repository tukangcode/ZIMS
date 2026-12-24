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

from . import background as history, jobs, mobile
from .cli import BUILDERS, ROOT, THEMES, TABS, QUALITY, TERMUX_READER, parser

STYLE = Style.from_dict({
    'heading': 'bold ansicyan', 'hint': 'ansigreen',
    'radio-selected': 'reverse bold', 'checkbox-selected': 'reverse bold',
})
HOME = [
    ('books', 'PDF, EPUB & CBZ books Luna'),
    ('web',   'Website               Luna'),
    ('media', 'Video & audio         Lilith'),
    ('html',  'HTML & Markdown       Luna'),
    ('warc',  'WARC & WACZ           Luna'),
    ('verify', 'Verify an archive     Hub'),
    ('serve',  'Serve a library       Terra'),
    ('doctor', 'Check dependencies'),
    ('gui',    'Open the browser Hub'), ('jobs', 'Background jobs'),
    ('inspect', 'Inspect / extract ZIM'),
]


PHONE_HOME = [
    ('books', 'Books / PDF / EPUB / CBZ'), ('web', 'Website'), ('media', 'Video / audio'),
    ('html', 'HTML / Markdown'), ('warc', 'WARC / WACZ'), ('verify', 'Verify ZIM'),
    ('serve', 'Serve library'), ('setup', 'Setup & install'), ('open', 'Open in Kiwix'), ('jobs', 'Background jobs'),
    ('inspect', 'Inspect / extract ZIM'),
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


def menu(title, options, *, checked=None, help_text='', allow_empty=False):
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
        def shortcut(n, value):
            if n <= 10:
                return str(n % 10)
            return 'I' if value == 'inspect' else ' '
        options = [(value, f'{shortcut(n, value)}  {label}')
                   for n, (value, label) in enumerate(options, 1)]
        widget = RadioList(values=options, select_on_focus=True, open_character='',
                           select_character='>', close_character='')
    keys = KeyBindings()
    hint = ('Space toggle' if multiple else 'Number select') + '  |  Up/Down  Enter  Esc back  ? help  Q quit'
    if compact():
        hint = ('Space mark' if multiple else 'Enter OK') + '  Esc back  ?  Q'
    if title in ('Home', 'Termux') and not multiple:
        hint = 'I Inspect  0 Jobs  8 Setup  ?  Q' if title == 'Termux' else 'I Inspect  0 Jobs  ? Help  Q'

        @keys.add('i', eager=True)
        @keys.add('I', eager=True)
        def inspect(event):
            event.app.exit(result='inspect')
    footer = Label(hint, style='class:hint')

    if multiple:
        hint = 'Space mark  A all/none  Enter OK'
        footer.text = hint

        @keys.add('a', eager=True)
        @keys.add('A', eager=True)
        def toggle_all(event):
            values = [key for key, _ in options]
            widget.current_values[:] = [] if len(widget.current_values) == len(values) else values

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
        if multiple and not allow_empty and not widget.current_values:
            footer.text = 'Select at least one item with Space or press Esc.'
            return
        event.app.exit(result=list(widget.current_values) if multiple else widget.current_value)

    if not multiple:
        def number(event):
            event.app.exit(result=options[(int(event.data) or 10) - 1][0])
        for n in range(1, min(10, len(options)) + 1):
            keys.add(str(n % 10), eager=True)(number)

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
    appimage = os.environ.get('APPIMAGE')
    if appimage:
        return shlex.join([appimage, '--terminal', *argv])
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


def setup_menu():
    while True:
        free = shutil.disk_usage(Path.home()).free / 2**30
        title = f'Setup · {free:.1f} GiB free\nDownloads: {mobile.storage_status()}'
        missing = [name for name, path in [('FFmpeg', 'ffmpeg'), ('Reader', str(TERMUX_READER))]
                   if not shutil.which(path)]
        title += '\n' + ('Missing: ' + ', '.join(missing) if missing else 'FFmpeg + Reader ready')
        action = menu(title, [('storage', 'Set up storage'), ('doctor', 'Check dependencies'),
                              ('basic', 'Install / repair basic'), ('full', 'Install full + media'),
                              ('refresh', 'Refresh'), ('back', 'Back')])
        if action == 'back':
            return
        try:
            if action == 'doctor':
                execute(['doctor'])
            elif action != 'refresh':
                note = ('Allow Android storage?\nMay rebuild ~/storage links' if action == 'storage'
                        else 'Install ' + action + ' packages?\nUses network and disk space')
                if menu(note, [(False, 'Cancel'), (True, 'Continue')]):
                    execute(['setup', action])
        except Back:
            continue


def job_menu():
    while True:
        rows = history.history()
        choices = [(path, record['status'] + '  ' + Path(record.get('output', path.name)).name)
                   for path, record in rows]
        path = menu('Jobs' if rows else 'Jobs · no builds yet', choices + [('refresh', 'Refresh'), ('back', 'Back')])
        if path == 'back':
            return
        if path == 'refresh':
            continue
        try:
            while True:
                record = history.read(path)
                width, height = shutil.get_terminal_size()
                info = history.details(path, record, max(1, min(8, height - 11)))
                title = 'Job ' + path.stem[6:] + '\n' + '\n'.join(fit(line, max(10, width - 2)) for line in info)
                actions = [('refresh', 'Refresh'), ('log', 'Show full paths and log tail')]
                if record['status'] == 'Completed' and Path(record['output']).is_file():
                    actions.append(('verify', 'Verify ZIM'))
                    if mobile.is_termux():
                        actions.append(('open', 'Open in Kiwix'))
                action = menu(title, actions + [('back', 'Back')])
                if action == 'back':
                    break
                if action == 'log':
                    history.show(path.stem[6:], 30)
                if action in ('verify', 'open'):
                    execute([action, record['output']])
        except Back:
            continue


def fetch_settings(tab, page, limit, from_video, all_playlist=False):
    while True:
        opts = [('all_playlist', 'All playlist videos  ' + ('On' if all_playlist else 'Off'))]
        if not all_playlist:
            opts += [('tab', 'Tab  ' + tab), ('page', f'Page  {page}'),
                     ('limit', f'Items per page  {limit}'),
                     ('channel', 'Channel from video  ' + ('On' if from_video else 'Off'))]
        opts.append(('done', 'Apply'))
        action = menu('YouTube / media', opts)
        if action == 'done':
            return tab, page, limit, from_video, all_playlist
        if action == 'all_playlist':
            all_playlist = not all_playlist
            if all_playlist:
                from_video = False
        if action == 'tab':
            tab = menu('Channel tab', [(t, t.title()) for t in TABS])
        if action == 'channel':
            from_video = not from_video
        if action in ('page', 'limit'):
            value = ask(action.title() + ' (1-100)')
            if not value.isdecimal() or not 1 <= int(value) <= 100:
                jobs.log('Enter a number from 1 to 100.')
                continue
            if action == 'page':
                page = int(value)
            else:
                limit = int(value)


def build_menu(kind, source):
    output = str(jobs.default_output(kind, source))
    title, theme, picks = '', THEMES[0], []
    quality, subs = 'auto', False
    tab, page, from_video = 'auto', 1, False
    all_playlist = kind == 'media' and jobs.is_playlist_source(source)
    phone = mobile.is_termux()
    low_memory, background = phone, False
    delay, alarm = 0, False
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
        listing = ['list', kind, source]
        if kind == 'web':
            listing += ['--max-pages', str(pages), '--depth', str(depth)]
            choices.append(('limits', f'Limits   {pages} pages, depth {depth}'))
        if kind == 'media':
            if quality == 'audio':
                argv.append('--audio-only')
            elif quality != 'auto':
                argv += ['--quality', quality]
            choices.append(('format', 'Quality  ' + quality))
            if limit:
                if all_playlist:
                    listing.append('--all-playlist')
                    choices.append(('settings', 'Fetch settings  All playlist videos'))
                else:
                    listing += ['--limit', str(limit), '--page', str(page), '--tab', tab]
                    if from_video:
                        listing.append('--from-video')
                    choices.append(('settings', f'Fetch settings  {tab} p{page} ×{limit}'))
                if subs:
                    argv.append('--subs')
                choices.append(('subs', 'Subtitles EN/ID  ' + ('On' if subs else 'Off')))
                if delay > 0:
                    argv += ['--delay', str(delay)]
                choices.append(('delay', 'Download delay   ' + (f'{delay}s (+jitter)' if delay else 'Off')))
        argv.extend(listing[3:])
        if kind in ('books', 'media', 'web'):
            argv.extend('--pick=' + key for key in picks)
            label = {'books': 'Items', 'media': 'Fetch / select videos', 'web': 'Fetch / select pages'}[kind]
            choices.insert(0 if kind != 'books' else len(choices),
                           ('pick', label + (f' ({len(picks)})' if picks else '')))
        if phone:
            choices.append(('low', 'Low RAM  ' + ('On' if low_memory else 'Off')))
        choices.append(('alarm', 'Sound alarm  ' + ('On' if alarm else 'Off')))
        choices.append(('background', 'Background  ' + ('On' if background else 'Off')))
        if phone and not low_memory:
            argv.append('--no-low-memory')
        if alarm:
            argv.append('--alarm')
        if background:
            argv.append('--background')
        if exists:
            argv.append('--force')
        preview = history.clean(command_text(argv))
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
            if action == 'alarm':
                alarm = not alarm
            if action == 'background':
                background = not background
            if action == 'show':
                print(history.clean(command_text(argv)))
            if action == 'output':
                output = path_prompt('Output .zim', output, output=True)
            if action == 'title':
                title = ask('Title', title or Path(output).stem)
            if action == 'theme':
                theme = menu('Bookshelf theme', [(t, t) for t in THEMES])
            if action == 'limits':
                pages, depth = menu('Crawl limit', [((1, 0), 'Starting page only'),
                                     ((20, 2), '20 pages, depth 2'), ((100, 3), '100 pages, depth 3')])
                picks = []
            if action == 'format':
                quality = menu('Quality', [('auto', 'Auto / smart copy'), ('audio', 'Audio only')] +
                               [(q, q) for q in QUALITY])
            if action == 'subs':
                subs = not subs
            if action == 'delay':
                pick_d = menu('Delay between online downloads (+ random jitter)',
                              [(0, 'Off (0s)'), (2, '2s (Light)'), (5, '5s (Safe)'),
                               (10, '10s (Slow)'), ('custom', 'Custom (0-120s)')])
                if pick_d == 'custom':
                    delay = int_prompt('Delay seconds (0-120)', delay, 0, 120)
                else:
                    delay = int(pick_d)
            if action == 'settings':
                tab, page, limit, from_video, all_playlist = fetch_settings(tab, page, limit, from_video, all_playlist)
                picks = []
            if action == 'pick':
                if kind == 'books':
                    items = [(key, key) for key in jobs.documents(Path(source).expanduser())]
                else:
                    items = jobs.list_items(parser().parse_args(listing))
                options = [(key, label + '  ' + key) for key, label in items] if kind == 'web' else items
                selected = menu(f'{len(items)} items · Space toggles', options,
                                checked=picks or [key for key, _ in items],
                                help_text='Space marks items. Enter saves. Esc discards.')
                if kind == 'web':
                    source = items[0][0]
                picks = selected if kind == 'web' or limit or len(selected) != len(items) else []
        except Back:
            continue
        except (OSError, ValueError, RuntimeError) as exc:
            jobs.log(exc)


def archive_menu(source):
    from itertools import islice
    from hub.zim_reader import inventory, open_archive

    if execute(['inspect', source]):
        return
    while True:
        action = menu('Archive', [('extract', 'Select files to extract'),
                                  ('update', 'Check Lilith updates'),
                                  ('virtual', 'Link Lilith media to this ZIM'),
                                  ('recover', 'Copy Lilith media to a workspace'),
                                  ('links', 'Check HTML / CSS links'), ('back', 'Done')])
        if action == 'back':
            return
        if action == 'update':
            try:
                from lilith import updates
                from .archives import show_update
                incoming = path_prompt('Media folder, URL or @channel')
                plan = updates.scan(source, incoming)
                show_update(plan.report)
                counts = plan.report['counts']
                options = [(flag, text) for key, flag, text in [
                    ('changed', '--replace-changed', 'Replace changed local media'),
                    ('unverified', '--replace-unverified', 'Replace unverified local matches'),
                    ('title', '--refresh-titles', 'Use updated online titles'),
                ] if counts[key]]
                if counts['changed'] or counts['unverified']:
                    print('Replacing media drops its old captions and comments.')
                flags = menu('Optional changes', options, checked=[], allow_empty=True) if options else []
                if (counts['new'] or flags) and menu('Publish a new edition?',
                                                     [(False, 'Back'), (True, 'Apply updates')]):
                    execute(['update', source, incoming, '--apply', '--expect', plan.report['token'], *flags])
            except Back:
                pass
            except (OSError, ValueError, RuntimeError) as exc:
                jobs.log(exc)
            continue
        if action in ('virtual', 'recover'):
            execute(['recover', source] + (['--virtual'] if action == 'virtual' else []))
            continue
        if action == 'links':
            execute(['inspect', source, '--check-links'])
            continue
        try:
            archive = open_archive(source)
            try:
                prefix = ''
                while True:
                    rows = (row for row in inventory(archive, prefix) if row['redirect'] is None)
                    page = list(islice(rows, 301))
                    if 0 < len(page) <= 300:
                        break
                    label = 'No matches' if not page else 'Over 300 files'
                    prefix = ask(label + ' / Enter a path prefix', prefix)
            finally:
                archive = None
            choices = [(r['path'], f"{r['path']}  ({r['size']:,} B)") for r in page]
            picked = menu('Files', choices, checked=[])
            dest = path_prompt('New output folder', Path(source).stem + '-files', output=True)
            argv = ['extract', source, '--output=' + dest] + ['--pick=' + key for key in picked]
            size = sum(row['size'] for row in page if row['path'] in picked)
            if menu(f'{len(picked)} files · {size:,} bytes', [(True, 'Extract'), (False, 'Back')]):
                execute(argv)
        except Back:
            continue
        except (OSError, ValueError, RuntimeError) as exc:
            jobs.log(exc)
            continue


def task(kind):
    if kind == 'setup':
        return setup_menu()
    if kind == 'jobs':
        return job_menu()
    if kind in ('doctor', 'gui'):
        execute([kind])
        return
    labels = {'web': 'Website URL', 'warc': 'Capture file', 'media': 'Folder, URL or @channel',
              'inspect': 'ZIM file', 'verify': 'ZIM file', 'open': 'ZIM file', 'serve': 'Library folder'}
    source = ''
    while True:
        label = labels.get(kind, 'Source folder')
        if compact() and kind == 'media':
            label = 'Path, URL or @handle'
        source = ask(label + ' [Esc back]', source) if kind == 'web' else path_prompt(label, source)
        try:
            if kind == 'inspect':
                archive_menu(source)
            elif kind in BUILDERS:
                build_menu(kind, source)
            else:
                argv = [kind, source]
                if kind == 'serve':
                    lan = menu('Access', [(False, 'This computer only'),
                                          (True, 'Trusted LAN / public to network, no password')])
                    if lan:
                        argv.append('--lan')
                preview = history.clean(command_text(argv))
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

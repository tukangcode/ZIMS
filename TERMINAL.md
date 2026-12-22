# ZIMS in the terminal

The experimental terminal frontend runs from a source checkout on Linux and Windows.
Run the launcher with no arguments to open a keyboard menu. Pass a command to run
the same task directly in a script or SSH session. Existing Hub launchers still work.

For **Android ARM64**, use the [Termux setup guide](TERMUX.md). Run `bash install-termux.sh --full` from a checkout under Termux HOME. The installer installs prebuilt Python 3.14 bindings for Termux libzim and checks a real archive before installing the launcher. The Android menu offers storage shortcuts and opening a ZIM with Kiwix.

## First run

Use Python 3.10 or newer. Run these commands from the folder containing `zims.py`.

**Linux**

```sh
sh setup-linux.sh
./zims doctor
./zims
```

If a source ZIP lost the executable bit, use `chmod +x zims` or `sh zims`.
On Debian, install `python3-venv` before setup. Install `ffmpeg` for media and
`kiwix-tools` for the reader.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\zims.cmd doctor
.\zims.cmd
```

Put `ffmpeg.exe`, `kiwix-serve.exe` and `kiwix-manage.exe` in `bin` or on PATH
for their respective features. The launcher prefers the source environment
`.venv`, then a compatible `runtime\python.exe`, then `python` on PATH.
Older prebuilt releases do not include the new terminal files.

To run `zims` from any folder, add the checkout directory to PATH.
The launchers preserve your working directory. You can also use
`python -X utf8 zims.py` inside an activated environment.

## Build your first offline bookshelf

1. Put a few PDF, EPUB, Markdown or TXT files in a folder called `Books`.
2. Open the menu, press **1**, type `Books` and press **Enter**. Use **Tab** to complete a path.
3. Choose **Items** to review documents. Use the arrows to move, **Space** to toggle a document and **Enter** to accept. All files start selected.
4. Set a title, output path or theme. The review shows the command you can reuse next time.
5. Choose **Build and verify**. Wait for the output path and size. Choose **Verify an archive** for a SHA-256 digest.

Use **Esc** to go back, **?** for menu help and **Q** to quit from a menu.
Press **Ctrl+C** to cancel a running build or stop the local server.
Some engine operations take time to finish the current step.

## Examples

These commands assume the checkout is on PATH. Otherwise substitute
`./zims` on Linux or `.\zims.cmd` on Windows for the first word.

```sh
zims --help
zims build books --help
zims list media "@Channel" --tab videos --page 1 --limit 5
zims list web https://example.org/ --max-pages 5 --depth 1
zims jobs
zims build books "./Books" --theme minimal -o "./Library/Books.zim"
zims build books "./Books" --pick "Manual.pdf" --pick "Notes/week 1.md" -o course.zim
zims build html "./Saved Pages" --title "Local lessons" -o lessons.zim
zims build warc "./capture.warc.gz" -o site.zim
zims build web "https://example.org/" --max-pages 20 --depth 2 -o web.zim
zims build media "./Recordings" --audio-only -o audio.zim
zims build media "@Channel" --limit 5 -o channel.zim
zims verify "./Library/Books.zim"
zims serve "./Library" --port 8443
zims gui
```

- **Builds** use an isolated temporary workspace on the destination volume. Leave room for the input, temporary files, the new archive and any previous output. The default output is derived from the source and written in the current directory. Use `-o` for a specific path. An existing archive requires `--force` or confirmation in the menu. The replacement is verified before publication. GUI workspaces, credentials and cached downloads are separate.
- **Books** support the `kindle`, `minimal`, `openlibrary` and `gutenberg` themes. Use forward slashes in relative `--pick` paths.
- **Fetch / select** previews videos or HTML pages. Toggle items with Space and commit the selection with Enter. CLI users can repeat `--pick` with IDs or exact page URLs. Explicit page picks replace recursive crawling. Media supports `--tab`, `--page`, `--from-video`, `--quality` and `--subs`.
- **Web** starts at depth zero. Only archive content you may access. Luna's HTTP crawler stops on access challenges. Use a permitted WARC or WACZ capture for browser-rendered content.
- **Media** accepts a local folder, HTTP(S) media URL or channel handle. The default is all matching local files or up to 10 online items. Online listing uses yt-dlp and depends on the provider. Use **Items** in the menu to select IDs. If selected IDs disappear before download, the build stops.
- **Serve** scans the specified folder and up to two subfolder levels. Desktop sessions watch for changes. On Termux, Kiwix receives an explicit file list. Restart the server to refresh it. Open the printed address to read the library. The default is local HTTP on 127.0.0.1. `--lan` shares the catalog on all IPv4 interfaces without a password. Use only on a trusted network.
- **Low memory** is on by default in Termux. `--low-memory` uses one writer worker and one video encoding thread and skips book thumbnails. `--no-low-memory` restores desktop settings.
- **Background** builds (`--background`) print a process ID and a log path. Press **0** from Home or run `zims jobs` and `zims jobs ID --tail 20` for status and recent logs. Android can reclaim processes. Logs may include URLs or local paths.
- **Doctor** checks writer support and reports missing Python packages and optional external tools. The direct commands do not import the menu library. `zims gui` opens the original Hub.

With redirected input or output, bare `zims` prints help. Explicit `zims tui` needs an interactive terminal.
Exit codes are 0 for success, 1 for an engine or dependency error, 2 for invalid command syntax
and 130 for an interrupted build.

## Test from source

Use the configured Python environment and FFmpeg. The terminal suite uses
generated files and an HTTP server on loopback. Its extra live reader test
requires Kiwix Tools and `ZIMS_TEST_KIWIX=1` on Linux.

```sh
python tests/test_kit.py
python tests/imports.py
python tests/test_terminal.py
python tests/test_mobile.py
```

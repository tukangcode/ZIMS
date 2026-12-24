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

1. Put a few PDF, EPUB, CBZ/ZIP comic, Markdown or TXT files in a folder called `Books`.
2. Open the menu, press **1**, type `Books` and press **Enter**. Use **Tab** to complete a path.
3. Choose **Items** to review documents. Use the arrows to move, **Space** to toggle a document and **Enter** to accept. All files start selected.
4. Set a title, output path or theme. The review shows the command you can reuse next time.
5. Choose **Build and verify**. Wait for the output path and size. Choose **Verify an archive** for a SHA-256 digest.

Use **Esc** to go back, **?** for menu help and **Q** to quit from a menu.
Press **Ctrl+C** to cancel a running build or stop the local server.
Some engine operations take time to finish the current step.

## Inspect and extract an existing ZIM

Press **I** on the desktop or Termux home screen. Choose a ZIM to see its main page,
catalog type, record count and findings. Choose **Select files to extract**, mark
files with **Space** and press **Enter**. For more than 300 entries, narrow the list
with a path prefix such as `videos/` or `articles/intro`. Use a new destination folder.

```sh
zims inspect course.zim
zims inspect course.zim --check-links --json
zims inspect course.zim --entries
zims inspect course.zim --entries --json > inventory.jsonl
zims inspect course.zim --manifest > catalog.json
zims extract course.zim --pick index.html --pick data.js -o catalog-files
zims extract channel.zim --pick videos/ --pick subs/ -o media-files
```

Use the exact paths shown by `--entries`. Each `--pick` selects one file or a
directory ending in `/`. Every selection must exist. Overlapping selections are
copied once. The parent folder must exist. Extraction refuses existing destinations,
redirects, unsafe paths and conflicting filenames. For a redirect, select its target.
The CLI estimates free space before copying and cleans up a partial folder on failure
or Ctrl+C. The bindings can hold one entire item in memory. Large video files may
still exceed a phone's memory. Inspecting the inventory never loads video payloads.

### Reading a report

| Recovery | What you can do |
| --- | --- |
| `catalog` | Read the player catalog with `--manifest`. The requested checks found no issues. |
| `review` | Check the reported paths, counts and catalog copies before reusing data. |
| `inventory-only` | Browse and extract entries. There is no unambiguous supported player catalog. |

Lilith uses manifest.json and data.js. A single readable copy allows recovery with a
warning. Conflicting copies block catalog export. Luna uses data.js for web mirrors,
courses, document libraries and the Wiki Reader shared by several engines. The
[format study](docs/zim-roundtrip-phase-0.md) lists what survives for each layout.
Exported JSON can include original URLs and public metadata. Keep it private if needed.
These commands leave the archive unchanged. They do not restore a full authoring
workspace, contact remote sources or rebuild an archive.

The default check reads metadata and catalog references. `--check-links` also scans
static local HTML and CSS references offline. It skips external links and reports
documents over 2 MiB. Dynamic JavaScript dependencies and playback need separate
testing. Catalog parsing accepts plain JSON or a single supported assignment, up to
8 MiB per file. Use `zims verify` separately for integrity checks. A successful scan
returns 0 even with findings. For automation check `issue_count` in the JSON summary,
which includes the first 50 findings. With `--entries --json` each line is one entry.
Only redirect output to a fresh report filename, since shell redirection can truncate
an existing file before ZIMS opens the archive.

## Embedded Lilith projects

New Lilith media builds store a JSON record in the ZIM metadata field
`ZIMSProject`. It travels with the archive and adds no player page. To view the
summary or export the complete record, run the following commands.

```sh
zims inspect channel.zim --json
zims inspect channel.zim --project > project.json
```

The summary omits the per-item list. The full record uses schema 1 and includes
the Lilith version, player layout version, template, project ID and build revision.
Each successful rebuild from the same workspace advances the revision. Recovery
keeps that history even if the original workspace is gone. Two edits of the same
archive can have the same revision number. Use `revision_id` and `parent_revision`
to distinguish them. A fresh CLI media build starts a separate project.

| JSON `project_status` | Meaning |
| --- | --- |
| `embedded` | The record matches the player catalog. Recovery checks the individual media hashes. |
| `legacy` | The Lilith ZIM has no project record. Recover from the catalog and rebuild to start revision 1. |
| `invalid` or `unsupported` | Inspect the reported issues. Recovery stops to avoid discarding unknown or inconsistent data. |

`--project` returns a nonzero exit code if there is no supported record. The
reader limits the record to 8 MiB. It checks the SHA-256 of the player catalog
(compact UTF-8 JSON with sorted keys) and the order of the media IDs. Each
`items` entry contains the ID, source type (`youtube`, `external`, `local` or
`unknown`) and SHA-256 of the packaged MP4 or M4A. Checksums detect mismatches.
They do not authenticate the publisher. Packaging reads media in 1 MiB blocks
to calculate hashes and reuses hashes already verified during the same job.

Anyone with the archive can read this metadata and link related revisions.
It contains selected encoder defaults for new imports. It excludes source URLs,
original file paths, cookies, proxies, AI configuration and cleanup preferences.
Review public titles, descriptions, comments, subtitles and media separately.
The local `_project.json` tracks the last saved revision in the workspace.

## Check for Lilith updates

In **Lilith → ZIM Library → Check updates**, enter a local folder, URL or
`@channel` and choose **Scan**. Review the matches before choosing **Build
updated ZIM**. The keyboard menu offers **Inspect / extract ZIM → Check Lilith
updates**. Leave optional changes unchecked to add new items only.

The CLI previews by default. These are independent examples.

```sh
zims update channel.zim ./media
zims update channel.zim ./media --apply
zims update channel.zim ./media --apply --replace-changed -o revised.zim
zims update channel.zim @channel --tab videos --page 1 --limit 50 --json
```

| Preview | Meaning | Action with `--apply` |
| --- | --- | --- |
| `new` | A new ID with no known byte match | Import it |
| `changed` | Same local ID with a different input checksum | Keep the old media unless you specify `--replace-changed` |
| `unverified` | Same local ID, no saved input checksum and different packaged bytes | Review before using `--replace-unverified` |
| `title` | Existing online ID with a different title | Keep the old title unless you specify `--refresh-titles` |
| `duplicate` | Repeated ID or identical local bytes under another ID | Skip it |
| `unchanged` | Matching local bytes or matching online ID and title | Reuse it |

Local IDs depend on the absolute path. Moving a file and changing its bytes
at the same time can make it appear new. FFmpeg can change bytes even when
remuxing. To compare original files reliably, new local imports store SHA-256
checksums by media ID in the optional `ZIMSSources` metadata field. Its schema
version and revision ID bind it to the corresponding `ZIMSProject` record.
It contains no paths. Anyone with the archive can use these hashes to identify
matching files. Older editions may have only the packaged media for comparison.

Online scans read listing IDs and titles, up to 50 items per tab by default.
Use `--tab`, `--page` and `--limit` for a different range. A listing cannot
detect a stream replaced under the same ID. Only new online items are downloaded.
Missing items stay in the archive. Replacing local media drops its old captions,
comments and poster. The updated video gets a new thumbnail when available.

Use `--json` to get the preview token and pass it to the same command with
`--apply --expect TOKEN` to reject a changed preview. The GUI and keyboard menu
do this automatically. If nothing is selected, no file is written. Otherwise
the operation writes a complete new edition beside the original, such as
`channel_updated.zim` or `channel_updated_2.zim`. Existing paths are never
overwritten. For subsequent checks, use the newest edition as input.
Updates use a temporary linked workspace and require the single-file layout
and free space described under **Storage and integrity in linked mode**.

## Reopen a Lilith media project

In **Lilith → ZIM Library**, choose how to open an archive. Both modes check the
catalog and checksum, then load your titles, categories, selections and template.

| Editor action | CLI | Where the existing audio and video live |
| --- | --- | --- |
| **Edit linked** | `zims recover channel.zim --virtual` | In the original ZIM. Keep that file at its current location. |
| **Edit ZIM** | `zims recover channel.zim` | In a new independent workspace. You can take the original offline after recovery. |

The keyboard menu offers both options under **Inspect / extract ZIM**.

The original publication contains the included items only. All start selected.

1. Keep the recovered items you want. To add media, use **Append & Dedupe** in Sources.
2. Choose **Start Build ZIM** to import new media. Use **Repackage ZIM Only** when
   every selected item is already linked or cached.
3. Look for the new archive in the library. For example, `channel.zim` becomes
   `channel_edit.zim`. If this name is taken, a number is added. Subsequent successful
   builds of that workspace replace its edited output. The original stays untouched.

For a ZIM outside the library, use the terminal on the same machine as Lilith.
To rebuild from the saved selection without downloading or opening the GUI, use
the workspace slug printed by `recover`. This example changes the archive title.

```sh
zims recover "/path/to/channel.zim" --virtual --json
zims repack channel_edit --title "Channel archive, revised"
```

The second command saves the output to the Lilith library and advances the
workspace revision. Substitute the actual slug if recovery added a number.
`recover --json` includes the workspace location, item count, copied asset bytes
(`size`) and `linked_bytes`. To edit the selection choose **Refresh → Saved
Workspaces → Load into Editor** in Lilith. If you set `LILITH_DATA_DIR`, use that same
directory for both processes. Only files in Lilith's own output folder can be opened
directly by the browser recovery endpoint.

Recovery uses installed templates. It keeps the published thumbnail, caption files,
comments and extra metadata for restored media. The encoder and extras options apply
to new items. For embedded projects, the editor shows the loaded revision and
restores saved quality and encoder controls. Rebuilding verifies selected recovered
assets with SHA-256 before using them. No download URLs or local source paths are inferred. Custom player scripts,
unlisted files, remote credentials and original download settings are not restored.

### Storage and integrity in linked mode

The virtual workspace keeps small supporting files, editable metadata and new
imports locally. Its private `_recovery.json` records the original path, UUID, size
and checksum. Both recovery and repacking read the original archive. Repacking
streams selected MP4/M4A payloads in chunks of at most 1 MiB, checking SHA-256 as
it writes. The output is a complete, independent ZIM. Keep enough space for the
new ZIM, index and temporary build files alongside any previous edition. The
media-size preflight is a lower bound. A linked workspace still needs its original
for subsequent edits, even after you have published a new edition.

Use virtual mode for single-file Lilith ZIM v6 archives with uncompressed media
clusters. For unsupported layouts or compressed media, use full recovery. Full
recovery needs disk space for a media copy and can hold an entire item in memory.
If the linked source is missing or has changed, restore the same file to its
original path or open the replacement as a new workspace. A failed check leaves
the previous edited archive in place.
If the checksum fails, catalogs disagree or required assets are missing, run
`zims inspect archive.zim --check-links` to investigate first.

## Examples

These commands assume the checkout is on PATH. Otherwise substitute
`./zims` on Linux or `.\zims.cmd` on Windows for the first word.

```sh
zims --help
zims build books --help
zims list media "@Channel" --tab videos --page 1 --limit 5
zims list web https://example.org/ --max-pages 5 --depth 1
zims jobs
zims build books "./Books" --theme hanime -o "./Library/Comics.zim"
zims build books "./Books" --pick "Manual.pdf" --pick "Notes/week 1.md" -o course.zim
zims build html "./Saved Pages" --title "Local lessons" -o lessons.zim
zims build warc "./capture.warc.gz" -o site.zim
zims build web "https://example.org/" --max-pages 20 --depth 2 -o web.zim
zims build media "./Recordings" --audio-only -o audio.zim
zims build media "@Channel" --limit 5 --delay 5 --alarm -o channel.zim
zims build media "https://www.youtube.com/playlist?list=PL..." --all-playlist --delay 3 --alarm -o playlist.zim
zims verify "./Library/Books.zim"
zims serve "./Library" --port 8443
zims gui
```

- **Builds** use an isolated temporary workspace on the destination volume. Leave room for the input, temporary files, the new archive and any previous output. The default output is derived from the source and written in the current directory. Use `-o` for a specific path. An existing archive requires `--force` or confirmation in the menu. The replacement is verified before publication. GUI workspaces, credentials and cached downloads are separate.
- **Books** support PDF, EPUB, `.cbz`/`.zip` comics, Markdown and TXT, with the `kindle`, `minimal`, `openlibrary`, `gutenberg` and `hanime` themes. Use forward slashes in relative `--pick` paths.
- **Fetch / select** previews videos or HTML pages. Toggle items with Space and commit the selection with Enter. CLI users can repeat `--pick` with IDs or exact page URLs. Explicit page picks replace recursive crawling. Media supports `--tab`, `--page`, `--from-video`, `--all-playlist` (captures all playlist items, ignoring tab/page/limit), `--quality`, `--subs`, `--delay` (0–120s pause + random jitter between online downloads) and `--alarm` (beeps/rings terminal bell on completion or error).
- **TUI Review options**: the interactive keyboard menu includes **Download delay** (`0s / 2s / 5s / 10s / Custom`), **Sound alarm** (`On / Off`), and **Fetch settings → All playlist videos** alongside the live reusable CLI command preview.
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
python tests/test_lilith_updates.py
python tests/zim_roundtrip_probe.py
python tests/test_mobile.py
```

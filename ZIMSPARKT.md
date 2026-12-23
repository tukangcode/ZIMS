# ZIMSparkt test build

Experimental Lilith round trip based on commit `0ce0c5f`. Use copies of
your media for testing. Keep the original ZIM until the new edition has
been checked in your reader.

## Pick a package

| Package | Requirements | Start |
| --- | --- | --- |
| Windows x64 portable ZIP | Extract the complete folder. Python and media tools come with the kit. | Open `ZIM_Maker_Kit.exe` or use `.\zims.cmd` |
| Linux x86-64 AppImage | Bundled Python 3.12, FFmpeg, yt-dlp and Kiwix tools. Use a graphical browser for the Hub. | `chmod +x ZIMSparkt-x86_64.AppImage` then `./ZIMSparkt-x86_64.AppImage --terminal doctor` |
| Linux source ZIP | Python with venv, pip and internet on first setup. Install FFmpeg for media and kiwix-tools for serving. | Extract and run `sh run-linux.sh` |
| Termux ARM64 tar.gz | Current Termux with Python 3.14 on Android ARM64. Extract under HOME. Internet needed for packages. | Run `bash install-termux.sh --full` in ZIMS-Termux and then `bash zims doctor` |

Use the checksums inside the Actions artifact to verify the inner packages.
On Linux without FUSE, set `APPIMAGE_EXTRACT_AND_RUN=1`. See
[requirements.txt](requirements.txt) for source installs. The Termux installer
uses native packages and bundled wheels. No compiler is required for this target.

## Test the round trip

1. Inspect a Lilith ZIM. Check catalog, revision, main entry and assets.
2. In Library choose **Edit linked** for a small workspace or **Edit ZIM**
   for an independent media copy. **Repackage ZIM Only** rebuilds offline.
3. To import changes directly, use **Check updates** and scan a folder or channel.
   New local imports carry input checksums in ZIMSSources. Older matches can be
   unverified. Online listings compare IDs and titles only.
4. Apply additions. Check the next revision in Kiwix and verify the original
   file is unchanged. Use the new edition for subsequent updates.

The CLI equivalent uses the launcher for your platform.

```sh
zims update channel.zim ./media
zims update channel.zim ./media --apply
zims verify channel_updated.zim
```

Updates require a single-file Lilith ZIM v6 with uncompressed media.
Allow free space for another complete edition plus new imports, indexes and
temporary files. Linked mode reads the original in place. Full recovery also
needs a copy of the existing media. See [TERMINAL.md](TERMINAL.md) for
replacement options, metadata privacy and the checks performed before publication.

## Measured footprint

The initial trial at `843d2f2` produced a 179 MiB Windows ZIP (408 MiB
unpacked), a 202 MiB AppImage, a 4.5 MiB Linux source ZIP and a 5.2 MiB
Termux installer archive. In the ARM64 container the Termux prefix growth
plus the virtual environment was approximately 282 MiB for basic setup or
572 MiB for full setup. This excludes the checkout, the existing Termux
installation and user media. Installed packages and caches affect these values.

A Linux CLI trial with a synthetic 1 GiB uncompressed payload and one short
WAV addition used about 27 MiB peak process RSS for preview and 105 MiB for
apply. These figures exclude child processes and disk cache. Video encoding
can use considerably more memory. This is a streaming test, not a minimum
RAM specification or an Android device benchmark.

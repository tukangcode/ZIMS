# Before Christmas

This test build is for finding crashes, packaging mistakes, unexpected behavior and missing features before changing AppImage updates in #6. The Hub may still display 2.3.3. Use an empty test folder, back up settings and close older instances first. Use sample files and media you have permission to archive.

## What to test

- Windows x64 GUI — extract the inner ZIP to a writable folder. Open ZIM_Maker_Kit.exe, launch the Hub, start Luna, Lilith and Terra, then stop all services. Confirm no processes or locked archives remain.
- Windows CMD and TUI — run `zims.cmd doctor` and `zims.cmd`. Test number keys, Space, A, Enter, Esc and Q. Try a path containing spaces.
- Linux x86-64 — verify the checksums, chmod +x the AppImage and launch it normally for the Hub. Append `--terminal` for the menu or `--terminal doctor` for diagnostics. Test extract-and-run if FUSE is unavailable. The Linux source ZIP requires separate setup.
- Termux 2.0 — extract the tar.gz under HOME, enter ZIMS-Termux, run `bash install-termux.sh --full`, then `bash zims`. Check the prebuilt ARM64 writer on Python 3.14, setup (8), denied and allowed Downloads access, Low RAM and Open in Kiwix. See TERMUX.md.
- All terminals — try Books, HTML, WARC, website and media builds. Preview web pages and choose a subset. Test YouTube tabs, pagination, quality and captions. Verify skipped items stay out. Start a background build and check status and logs with 0 or `jobs`.
- Verify the resulting ZIM, serve it locally and open it offline. Cancel a second build and confirm the original survives. Restart and check settings. Avoid LAN sharing on untrusted networks.

## Report a mishap

Include build commit, platform, OS, entry point, steps, expected result, actual result and a short redacted log. Remove credentials, private paths and sensitive URLs. Report failures at https://github.com/tukangcode/ZIMS/issues. Record untested features separately.

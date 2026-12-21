# ZIMS on Linux · Beta 1

[Download the Windows and Linux pre-release](https://github.com/tukangcode/ZIMS/releases/tag/v2.3.3-beta.1) · [Screenshot gallery](../../SHOWCASE.md) · [Project guide](../../README.md)

## Pick a package

- **AppImage for Intel/AMD x86-64** includes Python, yt-dlp, FFmpeg, Kiwix Tools and PDF cover rendering. No pip setup is needed. Use a normal user account.
- **Linux ZIP** includes the source and launcher. On Debian, install `python3 python3-venv ffmpeg kiwix-tools` with apt. Extract the ZIP, enter the directory containing `run-linux.sh` and run `sh run-linux.sh`. The first run downloads Python packages. For PDF covers, run `.venv/bin/python -m pip install pymupdf`.
- The bundled AppImage was tested in Debian 13 under WSL2. Native desktop integration, other distributions and ARM hardware remain unverified. The x86-64 image cannot run on an ARM TV box.

## First launch

Save the AppImage and the release's `SHA256SUMS.txt` together. Run these commands in that folder. Check that the AppImage line says **OK** before continuing.

```bash
sha256sum -c --ignore-missing SHA256SUMS.txt
chmod +x ZIMS-2.3.3-beta.1-x86_64.AppImage
./ZIMS-2.3.3-beta.1-x86_64.AppImage --check
./ZIMS-2.3.3-beta.1-x86_64.AppImage
```

The Hub prints a local address, normally `http://127.0.0.1:8780/`. Open that address, start Lilith or Luna and click **Open UI**. Test with a small file, run **Archive Integrity Check**, then use Terra to read the archive. The application may display the base version **2.3.3**.

## Headless and WSL

```bash
./ZIMS-2.3.3-beta.1-x86_64.AppImage --headless --port 18780
```

Keep the terminal open. On WSL, open the printed URL in your Windows browser. No XFCE installation is necessary. To run from PowerShell after copying the file into your Debian home directory, use `wsl -d Debian --exec bash -lc '~/ZIMS-2.3.3-beta.1-x86_64.AppImage --headless --port 18780'`.

For a remote Linux server, keep the Hub bound to loopback. From your client, replace `user@host` and forward the ports you use.

```bash
ssh -N -L 18780:127.0.0.1:18780 -L 8788:127.0.0.1:8788 -L 8789:127.0.0.1:8789 -L 8443:127.0.0.1:8443 user@host
```

Open `http://127.0.0.1:18780/` on the client. If a service selects another port, adjust the corresponding tunnel. Only enable Terra LAN sharing on a trusted network. It exposes books without a password.

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| Permission denied | Copy the image to your Linux home directory and repeat `chmod +x`. A drive mounted with `noexec` blocks launches. |
| FUSE or fusermount missing | On Debian 13 install `sudo apt install fuse3`, or use the extraction fallback below. |
| No browser opens or WSL reports an Explorer error | Start with `--headless` and open the URL printed in the terminal. Browser auto-launch can fail in WSL. |
| Connection refused | Confirm the terminal is still running and check `ss -ltnp`. Use the actual printed URL. If a port is busy, pass another port with `--port 18780`. |
| Hub disappears after closing a shell | Closing the launching session or shutting down WSL can end the Hub. Keep the terminal open. A refused connection alone does not establish a crash. |
| Studio does not start | Run `--check` on the AppImage. Check the relevant log under the data directory. For ZIP users, run `command -v ffmpeg kiwix-serve kiwix-manage`. |
| Build stalls or storage runs low | Check `df -h "$HOME" /tmp` and `free -h`. Allow room for the original, temporary files and replacement archive. Try fewer videos or pages. |
| Library seems empty | Check the data path printed at launch. Verify the ZIM, then restart Terra. See the migration instructions below. |

Without FUSE, allow extra temporary disk space and run

```bash
APPIMAGE_EXTRACT_AND_RUN=1 ./ZIMS-2.3.3-beta.1-x86_64.AppImage --headless
```

## Storage, upgrades and shutdown

AppImage data is stored under `$XDG_DATA_HOME/zims/data` or `~/.local/share/zims/data` by default. Override it with an absolute path, for example `ZIMS_DATA_DIR="$HOME/ZIMS-data" ./ZIMS-2.3.3-beta.1-x86_64.AppImage --headless`. Reuse the same path on every launch. The ZIP uses its extracted project directory by default.

- Books and output archives live in `ZIM_Library/`, `luna/out/`, `lilith/out/` and `terra/library/`.
- Logs live in `logs/`. For startup diagnostics, append `> "$HOME/zims-hub.log" 2>&1` to the launch command. Remove private paths, cookies and credentials before posting logs.
- Earlier AppImage previews used `~/.local/share/zims/<commit>/`. Migration is manual. Stop both versions and back up the previous directory. Copy only your archives into the new `ZIM_Library/`. If needed, copy studio workspaces and configuration files separately, preserving their relative paths. Avoid overwriting newer settings. Verify your archives before removing any previous data.
- Wait for active jobs, click **Stop all & exit**, then wait for the terminal prompt before disconnecting a drive. Closing a browser tab leaves the Hub running.

## Building and testing

Use a clean committed checkout on Linux x86-64 with Git, curl, uv, librsvg2-bin, appstream and appimagetool available. Run `bash packaging/linux/build.sh` from the repository root. The build packages HEAD and needs internet. The build output uses the base version in its filenames.

```bash
APPIMAGE_EXTRACT_AND_RUN=1 bash packaging/linux/check.sh ./dist/ZIMS-2.3.3-x86_64.AppImage
```

The check exercises bundled tools, local imports, both studios, a ZIM build, restart, library discovery, Terra OPDS and shutdown. It uses disposable test data. See [third-party notices](../../LICENSES/THIRD_PARTY_NOTICES.md).

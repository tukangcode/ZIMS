# ZIMS experimental Linux x86-64 preview

Push to the build/linux-appimage branch to run Linux preview. The workflow only uploads an Actions artifact. It does not tag or publish a release.

For a local build on x86-64 Linux, install Git, uv, librsvg2-bin, appstream, appimagetool and its prerequisites. From a clean checkout with these files committed, run `bash packaging/linux/build.sh`. Packaging uses HEAD. Internet is required at build time.

Extract the artifact, then run from its directory:

```sh
sha256sum -c SHA256SUMS-Linux.txt
# Debian 13
sudo apt install ffmpeg kiwix-tools
chmod +x ZIMS-*-x86_64.AppImage
./ZIMS-*-x86_64.AppImage
```

Without FUSE, try `APPIMAGE_EXTRACT_AND_RUN=1 ./ZIMS-*-x86_64.AppImage`.
Use the Hub shutdown control before closing the terminal.
The image bundles Python and Python packages. The separate Linux ZIP still needs Python and initial pip setup.

This preview keeps source and writable data under `$XDG_DATA_HOME/zims/<commit>` (default `~/.local/share/zims/<commit>`). Each revision starts separately. Back up archives, workspaces and settings before switching versions. Never delete an old revision until its data has been migrated.

The automated check starts the Hub twice and checks its HTML and shutdown API. Before publishing, test media processing, ZIM creation and Kiwix preview on a clean desktop and review bundled dependency licenses.

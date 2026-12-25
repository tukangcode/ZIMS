#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
app="$work/AppDir"
mkdir -p "$app/src" dist
git archive HEAD -- . ':!.github' ':!packaging' | tar -x -C "$app/src"
mkdir -p "$app/tools"
cp packaging/linux/AppRun "$app/"
id=io.github.tukangcode.ZIMS
install -Dm644 packaging/linux/zims.desktop "$app/usr/share/applications/$id.desktop"
cp "$app/usr/share/applications/$id.desktop" "$app/$id.desktop"
chmod +x "$app/AppRun"
if command -v rsvg-convert >/dev/null; then
    rsvg-convert -w 256 -h 256 packaging/linux/zims.svg -o "$app/zims.png"
else
    cairosvg packaging/linux/zims.svg -o "$app/zims.png" --output-width 256 --output-height 256
fi
install -Dm644 packaging/linux/zims.appdata.xml "$app/usr/share/metainfo/$id.appdata.xml"
version=$(sed -n "s/^APP_VERSION = '\([^']*\)'.*/\1/p" "$app/src/hub/server.py")
test -n "$version"
git archive --format=zip --prefix="ZIMS-$version/" -o "dist/ZIMS-$version-Linux.zip" HEAD -- . ':!.github' ':!packaging'

export UV_PYTHON_INSTALL_DIR="$work/managed"
uv python install 3.12
py=$(uv python find --managed-python --no-project 3.12)
cp -a "$("$py" -c 'import sys; print(sys.prefix)')" "$app/python"
python="$app/python/bin/python3"
uv pip install --python "$python" --target "$app/python/lib/python3.12/site-packages" --only-binary :all: -r "$app/src/requirements.txt" pymupdf imageio-ffmpeg==0.6.0
ff=$("$python" -s -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')
case "$ff" in "$app"/python/*) ;; *) echo "Expected wheel-provided FFmpeg"; exit 1 ;; esac
ln -s "../${ff#"$app"/}" "$app/tools/ffmpeg"
kiwix=kiwix-tools_linux-x86_64-musl-3.8.2
if [ -n "${ZIMS_KIWIX_ARCHIVE:-}" ]; then
    cp "$ZIMS_KIWIX_ARCHIVE" "$work/tools.tgz"
else
    curl --retry 3 -fsSL "https://download.kiwix.org/release/kiwix-tools/$kiwix.tar.gz" -o "$work/tools.tgz"
fi
echo "6a09e5e054b606f03d1705cfca4ddab90cb2417c9effeb8382acb6066843e1fa  $work/tools.tgz" | sha256sum -c -
tar xzf "$work/tools.tgz" --strip-components=1 -C "$app/tools" "$kiwix/kiwix-serve" "$kiwix/kiwix-manage"
uv pip freeze --python "$python" > "$app/python-packages.txt"
printf '%s\n' '#!/bin/sh' 'exec "$(dirname "$0")/../python/bin/python3" -m yt_dlp "$@"' > "$app/tools/yt-dlp"
chmod +x "$app/tools/yt-dlp"
"$python" -s -c 'import libzim, lxml.html, psutil, PIL, cryptography, pypdf, socks, prompt_toolkit, yt_dlp'
"$app/tools/yt-dlp" --version
XDG_DATA_HOME="$work/check" "$app/AppRun" --check
export ARCH=x86_64
out="ZIMS-$version-$ARCH.AppImage"
appimagetool "$app" "dist/$out"
cd dist
sha256sum "$out" "ZIMS-$version-Linux.zip" > SHA256SUMS-Linux.txt

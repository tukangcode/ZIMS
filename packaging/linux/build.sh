#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
app="$work/AppDir"
mkdir -p "$app/src" dist
git archive HEAD -- . ':!.github' ':!packaging' | tar -x -C "$app/src"
git rev-parse HEAD > "$app/revision"
cp packaging/linux/AppRun "$app/"
id=io.github.tukangcode.ZIMS
install -Dm644 packaging/linux/zims.desktop "$app/usr/share/applications/$id.desktop"
cp "$app/usr/share/applications/$id.desktop" "$app/$id.desktop"
chmod +x "$app/AppRun"
rsvg-convert -w 256 -h 256 packaging/linux/zims.svg -o "$app/zims.png"
install -Dm644 packaging/linux/zims.appdata.xml "$app/usr/share/metainfo/$id.appdata.xml"
version=$(sed -n "s/^APP_VERSION = '\([^']*\)'.*/\1/p" "$app/src/hub/server.py")
test -n "$version"
git archive --format=zip --prefix="ZIMS-$version/" -o "dist/ZIMS-$version-Linux.zip" HEAD -- . ':!.github' ':!packaging'

export UV_PYTHON_INSTALL_DIR="$work/managed"
uv python install 3.12
py=$(uv python find --managed-python --no-project 3.12)
cp -a "$("$py" -c 'import sys; print(sys.prefix)')" "$app/python"
python="$app/python/bin/python3"
uv pip install --python "$python" --target "$app/python/lib/python3.12/site-packages" --only-binary :all: -r "$app/src/requirements.txt"
printf '%s\n' '#!/bin/sh' 'exec "$(dirname "$0")/python3" -m yt_dlp "$@"' > "$app/python/bin/yt-dlp"
chmod +x "$app/python/bin/yt-dlp"
"$python" -s -c 'import libzim, lxml.html, psutil, PIL, cryptography, pypdf, yt_dlp'
"$app/python/bin/yt-dlp" --version
export ARCH=x86_64
out="ZIMS-$version-$ARCH.AppImage"
appimagetool "$app" "dist/$out"
cd dist
sha256sum "$out" "ZIMS-$version-Linux.zip" > SHA256SUMS-Linux.txt

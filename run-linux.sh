#!/bin/sh
set -eu
cd "$(dirname "$0")"
for tool in python3 ffmpeg kiwix-serve kiwix-manage; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "Missing $tool. On Debian, run sudo apt install python3 python3-venv ffmpeg kiwix-tools" >&2
        exit 1
    fi
done
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import libzim, lxml.html, psutil, PIL, cryptography, pypdf, socks, prompt_toolkit, yt_dlp' 2>/dev/null; then
    sh setup-linux.sh
fi
exec sh start-linux.sh "$@"

#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' || { echo "Python 3.10+ required"; exit 1; }
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
for tool in ffmpeg kiwix-serve kiwix-manage; do
    command -v "$tool" >/dev/null || echo "Missing $tool. Install ffmpeg and kiwix-tools for media and LAN reading."
done
echo "Start with sh start-linux.sh"

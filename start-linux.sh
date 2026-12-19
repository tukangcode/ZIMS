#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -x .venv/bin/python ]; then
    py=.venv/bin/python
else
    py=python3
fi
if ! "$py" -c 'import libzim, lxml.html, psutil, PIL, cryptography' 2>/dev/null; then
    echo "Run sh setup-linux.sh for the studios, or open ZIM-Maker.html offline." >&2
    exit 1
fi
export PATH="$PWD/.venv/bin:$PWD/bin:$PATH"
exec "$py" -B -X utf8 zmk_main.py hub "$@"

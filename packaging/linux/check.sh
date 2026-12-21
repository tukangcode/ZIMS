#!/usr/bin/env bash
set -euo pipefail
image=$(realpath "$1")
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
"$image" --appimage-extract >/dev/null
app="$work/squashfs-root"
export PATH="$app/tools:$app/python/bin:$PATH"
export XDG_DATA_HOME="$work/state"
unset ZIMS_DATA_DIR DISPLAY WAYLAND_DISPLAY
"$app/AppRun" --check
"$app/python/bin/python3" -B "$app/src/tests/imports.py"
"$app/python/bin/python3" -B "$here/smoke.py" "$image"

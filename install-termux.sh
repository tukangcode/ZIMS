#!/data/data/com.termux/files/usr/bin/bash
# Install native ZIMS in the current checkout. Keep Python packages local.
set -eu
cd -- "$(dirname -- "$0")"
case "${PREFIX:-}" in
  */com.termux/files/usr) ;;
  *) echo "Run this inside Termux. For Linux use sh setup-linux.sh." >&2; exit 1 ;;
esac
case "$(pwd -P)" in
  /storage/*|/sdcard/*|/mnt/media_rw/*) echo 'Clone ZIMS under Termux HOME, outside shared storage.' >&2; exit 1 ;;
esac

case "${1:-}" in
  ""|--full) ;;
  *) echo 'Usage: bash install-termux.sh [--full]' >&2; exit 2 ;;
esac
echo '[1/6] Checking Termux 2.0 ARM64 binaries'
if [ "$(dpkg --print-architecture)" != aarch64 ]; then
    echo 'ZIMS Termux 2.0 requires aarch64 Termux. No packages changed.' >&2
    exit 1
fi
bundle=packaging/termux/arm64
(cd "$bundle" && sha256sum -c SHA256SUMS)
set -- "${1:-}" "$bundle"/libzim-*.whl
if [ "$#" != 2 ] || [ ! -f "$2" ]; then
    echo 'Expected one bundled libzim wheel. Check your Git checkout.' >&2
    exit 1
fi
echo '[2/6] Installing runtime packages only'
apt-get update
# Termux python-cryptography asks pip for CFFI in its package setup hook.
PIP_NO_INDEX=1 PIP_FIND_LINKS="$PWD/$bundle" PIP_ONLY_BINARY=:all: \
apt-get install --no-install-recommends -y python python-pip python-ensurepip-wheels libzim termux-tools \
    python-lxml python-pillow python-psutil python-cryptography
if [ "$1" = --full ]; then
    apt-get install --no-install-recommends -y ffmpeg libkiwix
fi
# The wheel uses abi3 but Termux links the extension to a specific libpython.
if [ "$("$PREFIX/bin/python" -c 'import sys; print(sys.version_info[:2] == (3, 14))')" != True ]; then
    echo 'This ARM64 build requires Termux Python 3.14. Check for a newer ZIMS bundle.' >&2
    exit 1
fi
echo '[3/6] Installing prebuilt libzim writer'
"$PREFIX/bin/python" -m venv --system-site-packages .venv-termux
py=.venv-termux/bin/python
if [ "$1" = --full ]; then
    install -m 755 "$bundle/zims-reader" .venv-termux/bin/zims-reader
fi
"$py" -m pip install --no-index --no-deps --force-reinstall "$2"
"$py" -c 'from libzim.reader import Archive; from libzim.writer import Creator, FileProvider, Hint; print("ZIM reader and writer loaded")'
echo '[4/6] Installing Python packages and checking dependencies'
"$py" -m pip install --find-links "$bundle" --only-binary=:all: --no-cache-dir -r requirements.txt
"$py" -c 'import _cffi_backend; from cryptography.hazmat.bindings import _rust'
"$py" zims.py doctor
# Exercise the whole native writer, not just the Python import.
echo '[5/6] Writing and verifying a test archive'
sample=$(mktemp -d)
trap 'rm -rf -- "$sample"' EXIT
mkdir "$sample/Books"
echo "ZIMS on Termux" > "$sample/Books/hello.txt"
bash zims build books "$sample/Books" -o "$sample/hello.zim"
bash zims verify "$sample/hello.zim"

# Keep existing user commands untouched.
echo '[6/6] Checking launcher'
wrapper="$PREFIX/bin/zims"
if [ ! -e "$wrapper" ] && [ ! -L "$wrapper" ]; then
    (set -C; printf '#!%s/bin/bash\nexec bash %q "$@"\n' "$PREFIX" "$PWD/zims" > "$wrapper")
    chmod 755 "$wrapper"
    echo 'Run zims from any directory.'
else
    echo 'Existing zims command left in place. Use bash zims in this checkout.'
fi
echo 'Setup complete. Use zims setup storage for optional Android Downloads access.'

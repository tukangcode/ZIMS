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
echo '[1/6] Checking Termux packages'
apt-get update
apt-get install --no-install-recommends -y python python-pip python-ensurepip-wheels libzim clang pkg-config termux-tools \
    python-lxml python-pillow python-psutil python-cryptography
if [ "${1:-}" = --full ]; then
    apt-get install --no-install-recommends -y ffmpeg libkiwix
fi
echo '[2/6] Preparing Python and optional Kiwix reader'
python -m venv --system-site-packages .venv-termux
py=.venv-termux/bin/python
if [ "${1:-}" = --full ]; then
    clang++ -std=c++17 -O1 -g0 -I"$PREFIX/include" -L"$PREFIX/lib" \
        packaging/termux/reader.cpp -lkiwix -lzim -o .venv-termux/bin/zims-reader
fi
echo '[3/6] Checking native libzim and building missing bindings'
"$py" -c 'import ctypes.util, platform; print(platform.machine(), "system libzim:", ctypes.util.find_library("zim"))'
# The Android wheels are reader-only. Link the Python bindings to Termux libzim.
if ! "$py" -c 'from libzim.writer import Creator' 2>/dev/null; then
    unset LIBZIM_WITHOUT_WRITER
    export USE_SYSTEM_LIBZIM=1 DONT_DOWNLOAD_LIBZIM=1
    export CFLAGS="-I$PREFIX/include -O1 -g0" CXXFLAGS="-I$PREFIX/include -O1 -g0"
    export LDFLAGS="-L$PREFIX/lib"
    "$py" -m pip install --no-cache-dir --force-reinstall --no-binary=libzim 'libzim==4.1.0'
fi
"$py" -c 'from libzim.reader import Archive; from libzim.writer import Creator, FileProvider, Hint; print("ZIM reader and writer loaded")'
echo '[4/6] Installing Python packages and checking dependencies'
"$py" -m pip install --no-cache-dir -r requirements.txt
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

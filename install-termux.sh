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

apt-get update
apt-get install -y python python-pip python-ensurepip-wheels libzim clang pkg-config \
    python-lxml python-pillow python-psutil python-cryptography
python -m venv --system-site-packages .venv-termux
py=.venv-termux/bin/python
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
"$py" -m pip install -r requirements.txt
"$py" zims.py doctor
echo 'Launch ZIMS with bash zims'

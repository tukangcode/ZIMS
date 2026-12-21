# Third-Party Open-Source Licenses & Notices

**ZIM Maker Kit** is distributed under the **GNU General Public License v3.0 (or later)** (`LICENSE_GPLv3.txt`) and bundles or integrates the following third-party open-source software components. The Python studio sources are included directly in the hub, lilith, luna and terra folders.

| Component | License | Purpose | Source / Reference |
| :--- | :--- | :--- | :--- |
| **kiwix-tools (`kiwix-serve`, `kiwix-manage`)** | GPL-3.0-or-later | Official Kiwix offline HTTP ZIM server & library manager | https://github.com/kiwix/kiwix-tools |
| **python-libzim** | GPL-3.0-or-later | Python bindings for reading, writing, and searching `.zim` archives | https://github.com/openzim/python-libzim |
| **libzim** | GPL-2.0-or-later | Reference C++ implementation of the openZIM specification | https://github.com/openzim/libzim |
| **FFmpeg** *(Windows `bin/ffmpeg.exe`)* | GPL-3.0 (`--enable-gpl --enable-version3`) | Video/audio remuxing, transcoding, and thumbnail extraction | https://ffmpeg.org/ (Windows static build source: https://github.com/BtbN/FFmpeg-Builds) |
| **yt-dlp** *(Windows `bin/yt-dlp.exe`)* | See upstream binary licensing and bundled dependencies | Media & subtitle downloader | https://github.com/yt-dlp/yt-dlp |
| **Python 3.12 Runtime** | PSF-2.0 | Embedded Python interpreter | https://www.python.org/ |
| **lxml** | BSD-3-Clause | Fast HTML/XML parsing & DOM rewriting | https://lxml.de/ |
| **Pillow** | MIT-CMU | Image processing & 48×48 ZIM icon generation | https://python-pillow.org/ |
| **cryptography** | Apache-2.0 OR BSD-3-Clause | Per-install Name-Constrained Local PKI & X.509 certificates | https://cryptography.io/ |
| **psutil** | BSD-3-Clause | Offline network adapter discovery & process inspection | https://github.com/giampaolo/psutil |
| **pypdf** | BSD-3-Clause | Pure-Python PDF text extraction for offline full-text indexing | https://github.com/py-pdf/pypdf |
| **ICU (`icudt74.dll`)** | Unicode-3.0 | Internationalization & Unicode support required by `libzim` | https://icu.unicode.org/ |

## Written Offer for Corresponding Source (GPLv3 §6)
- The complete Python source code, templates, build scripts, and Linux deployment scripts for **Lilith Studio**, **Luna Studio**, **Terra Offline ZIM Server**, and **ZIM Maker Kit Hub** are included directly in the extracted project folder.
- Corresponding source code for the bundled `FFmpeg` binary (`--enable-gpl --enable-version3`), `kiwix-tools`, `libzim`, and `python-libzim` is available from the upstream repositories listed above, and may also be requested directly from the distributor for at least 3 years following distribution in accordance with GNU GPLv3 Section 6.

## Windows binary references

- [FFmpeg source at 11337618b2](https://github.com/FFmpeg/FFmpeg/tree/11337618b2) and [build scripts](https://github.com/BtbN/FFmpeg-Builds). Run `bin/ffmpeg.exe -buildconf` for the build configuration.
- [Kiwix Tools 3.8.1](https://github.com/kiwix/kiwix-tools/tree/3.8.1), [libkiwix 14.1.1](https://github.com/kiwix/libkiwix/tree/14.1.1), [libzim 9.4.0](https://github.com/openzim/libzim/tree/9.4.0).
- [yt-dlp 2026.12.12](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.12.12) and [python-libzim 4.1.0](https://pypi.org/project/libzim/4.1.0/).

## Portable 2.1 additions

Windows uses the supplied v2 tools from bin and a local CPython 3.12 runtime.
See runtime/LICENSE.txt and the package metadata under runtime/packages.
The Windows PDF fallback uses PyMuPDF 1.28.2 and MuPDF. See
runtime/packages/pymupdf-1.28.2.dist-info/COPYING and
https://github.com/pymupdf/PyMuPDF for source and licensing (AGPLv3 or commercial).
The Linux source ZIP uses pypdf. The AppImage also bundles PyMuPDF and MuPDF for PDF covers. Check the licenses and corresponding source requirements before redistribution.
The AI-assisted family portrait (hub/family.png) depicts the ZIMS mascots in the About Me view. No separate distribution license for the artwork is assumed.

## Linux x86-64 AppImage Beta 1

- [Kiwix Tools 3.8.2](https://github.com/kiwix/kiwix-tools/tree/3.8.2) · [Linux musl binary archive](https://download.kiwix.org/release/kiwix-tools/kiwix-tools_linux-x86_64-musl-3.8.2.tar.gz). The build script verifies its SHA-256 digest.
- [imageio-ffmpeg 0.6.0](https://pypi.org/project/imageio-ffmpeg/0.6.0/) supplies the Linux [FFmpeg](https://ffmpeg.org/download.html) executable. The wrapper and the executable have separate licensing. Inspect the executable with `squashfs-root/tools/ffmpeg -version` and `-buildconf`.
- [PyMuPDF](https://github.com/pymupdf/PyMuPDF) and [MuPDF](https://mupdf.com/) are available under AGPLv3 or a commercial license.
- [Python standalone builds](https://github.com/astral-sh/python-build-standalone) provide the runtime. [AppImage type 2 runtime](https://github.com/AppImage/type2-runtime) launches the image.
- Run the image with `--appimage-extract` in an empty folder. See `squashfs-root/python-packages.txt`, package metadata and license files under `squashfs-root/python/lib/python3.12/site-packages/`. The recipe is in [build.sh](../packaging/linux/build.sh).

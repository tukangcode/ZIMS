# ZIMS — ZIM Maker Studio

The portable package and launcher use the name **ZIM Maker Kit**.

[Bahasa Indonesia](README.md) · **English**

A portable toolkit for building, verifying, reading, and sharing offline knowledge archives in the **ZIM** format (read with [Kiwix](https://kiwix.org/)) — from websites, PDF/EPUB books, video, audio, and wikis.

> Status: **v2.1** · License: **GPL-3.0-or-later** · Primary platform: **Windows x64** · Linux: **untested**

---

## Why this tool exists

**Knowledge is a human right.** The right to education and to information should not depend on a stable internet connection, a paid subscription, a platform account, or the policy of a single company.

Most of the internet's knowledge sits on servers run by a handful of corporations and large institutions. Content can disappear, move behind a paywall, get region-blocked, or be throttled by rate limits at any time. Ordinary people — students, teachers, volunteers, village communities, small libraries — often have no practical way to keep their own copy.

ZIM Maker Kit is built on a simple philosophy:

1. **Making a ZIM archive should be fast and easy**, without stitching together five command-line tools.
2. **Collecting (scraping) content should be possible for anyone**, with transparent settings the user controls.
3. **Knowledge you have saved stays yours** — on your own disk, USB drive, or local network, readable forever without internet.
4. **No telemetry, no mandatory login, no cloud.**

---

## What's inside

| Module | Default address | Purpose |
| --- | --- | --- |
| **Hub** | `http://127.0.0.1:8780` | Control panel: start/stop every studio, view logs, check ZIM integrity, and build USB/SD *Sneakernet* packages (**experimental**). |
| **Luna** | `http://127.0.0.1:8789` | Web & document studio: saved-HTML stitcher, website archiving (WARC/WACZ), MediaWiki, courses/docs, and a **PDF & EPUB library maker** with 4 offline themes (*Kindle*, *Open Library*, *Project Gutenberg*, *Minimal*). |
| **Lilith** | `http://127.0.0.1:8788` | Video/audio studio: local media and supported online sources → ZIM. Includes a Tampermonkey userscript for collecting YouTube links. |
| **Terra** | `http://127.0.0.1:8443` | Local Kiwix reader server with optional LAN sharing and QR code. |

Every studio opens in your **default browser**. Lilith and Luna include a **⏹ Stop Preview** button to release `.zim` file locks on Windows.

---

## Requirements

- **Windows 10/11 x64** (the portable bundle ships Python, FFmpeg, yt-dlp, and Kiwix Tools)
- 4 GB RAM or more recommended; enough free disk for both the old and the replacement ZIM when rebuilding
- Internet access is only needed while collecting content from the web

### Dependencies (running from source)

| Component | Version / Notes |
| --- | --- |
| Python | 3.10 or newer |
| `libzim` | `>=4.0,<5` |
| `lxml` | `>=5,<7` |
| `Pillow` | `>=10` |
| `cryptography` | `>=43` |
| `psutil` | `>=7,<8` |
| `pypdf` | `>=5` (Windows alternative: `pymupdf`) |
| `yt-dlp` | latest (needs frequent updates) |
| FFmpeg | audio/video conversion and remuxing (Lilith) |
| Kiwix Tools | `kiwix-serve`, `kiwix-manage` (Terra and verification) |

**Do I need Visual Studio or a C++ compiler?** Not on ordinary Windows x64. Every Python package above ships prebuilt wheels, and the launcher `.exe` compiles with `csc.exe`, which is built into Windows (.NET Framework 4). A C++ toolchain is only needed if you compile `libzim` from source on a platform without wheels.

---

## Installation and usage

### A. Windows portable bundle (easiest)

1. Extract the entire ZIP into a new **writable** folder (do not run it from inside the ZIP).
2. Double-click **`ZIM_Maker_Kit.exe`** (no CMD window) or **`Launch_ZIM_Maker_Kit.bat`**.
3. In the Hub, click **Start** on the studio you want, then **Open UI**.
4. Click **■ Quit All** before unplugging a USB drive or closing the app.

The launcher log is at `logs\hub_launch.log`.

### B. From source (Windows)

The GitHub source ZIP omits the portable runtime and binaries. If you already extracted the source, open PowerShell in the folder containing `zmk_main.py` and start at the virtual environment step.

```powershell
git clone https://github.com/tukangcode/ZIMS.git
cd ZIMS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Put `ffmpeg.exe`, `yt-dlp.exe`, `kiwix-serve.exe`, and `kiwix-manage.exe` in `bin\` (or make sure they are on your `PATH`), then:

```powershell
.\.venv\Scripts\python.exe -B -X utf8 zmk_main.py hub
```

Optional — build the `ZIM_Maker_Kit.exe` launcher yourself (no extra installs):

```bat
build-exe.bat
```

### C. Linux (untested)

> **Honest note:** the Linux scripts have not been tested on a real Linux machine by the author. Bug reports and pull requests are very welcome.

```bash
sudo apt install python3 python3-venv ffmpeg kiwix-tools
sh setup-linux.sh
sh start-linux.sh
```

Check the terminal output for the actual ports.

### D. YouTube userscript (optional, for Lilith)

Install Tampermonkey, then import `Userscript/lilith_harvester.user.js`. It injects **+ Add Video** / **+ Add Playlist** buttons below video titles (Home, Search, Channel, Watch, Shorts, Playlist). For playlists you are asked whether to grab **all videos** or **only the first**. Guide: [`Userscript/Guide.md`](Userscript/Guide.md).

---

## Running the tests

On the Windows portable bundle, replace `python` with `runtime\python.exe`.

For a Windows source checkout, use `.\.venv\Scripts\python.exe` in place of `python`. The import test needs FFmpeg. Both service tests need Kiwix Tools.

```bash
python -B -X utf8 tests/test_kit.py
python -B -X utf8 tests/routes.py
python -B -X utf8 tests/imports.py
python -B -X utf8 tests/listeners.py
python -B -X utf8 tests/services.py
```

---

## ⚠️ Experimental: USB Sneakernet

The Hub's USB/SD *Sneakernet* builder is **experimental**. It has only been tested on **one 16 GB FAT32 flash drive** (small archive, `START_HERE.html` generation, SHA-256 verification, Smart Sync, and synthetic FAT32 file splitting). Multi-GB splits and other filesystems or devices have **not** been tested.

- Use a new empty folder or a backed-up drive.
- Never unplug the device mid-copy.
- Run **ZIM Integrity Check** before distributing the result.

---

## Before you publish or fork

- Do not commit `*_config.json`, cookies, API keys, TLS certificates, `logs/`, `workspace/`, `out/`, or personal `.zim`/`.mp4` files (already covered by `.gitignore`).
- `hub/family.png` is the project's anime mascot artwork; replace it if you fork under your own branding.

---

## Credits

- The original developers and contributors of the tools this project builds on.
- **[Kiwix](https://kiwix.org/)** and **[openZIM / libzim](https://openzim.org/)** for making open offline knowledge practical.
- **FFmpeg**, **yt-dlp**, **lxml**, **Pillow**, **PyMuPDF / pypdf**, and the wider open-source Python ecosystem.

### Sponsors and thanks

<table>
  <tr>
    <td align="center" width="220">
      <img src="assets/nbgate.jpg" alt="NbGate.com 星门" width="140"><br>
      <b>NbGate.com 星门</b><br>
      <sub>Sponsor</sub>
    </td>
    <td align="center" width="220">
      <img src="assets/ascend.jpg" alt="Ascend" width="140"><br>
      <b>Ascend &amp; friends</b><br>
      <sub>Fun stuff, debugging help, and AI tips</sub>
    </td>
  </tr>
</table>

---

## License and legal notice

1. **License.** The project's code is released under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)**; see `LICENSES/`. Third-party software (FFmpeg, yt-dlp, Kiwix Tools, Python libraries) remains under its own licenses.
2. **NO WARRANTY.** THIS SOFTWARE IS PROVIDED **"AS IS"**, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS, CONTRIBUTORS, OR SPONSORS BE LIABLE FOR ANY CLAIM, DAMAGES, DATA LOSS, OR OTHER LIABILITY ARISING FROM THE USE OF THIS SOFTWARE.
3. **User responsibility.** You are **solely responsible** for how you use this software and for any content you download, archive, convert, or redistribute. Comply with copyright law, data-protection and privacy law, intellectual property rights, website terms of service, and the regulations of your jurisdiction. Do not redistribute copyrighted material without proper authorization.
4. **No affiliation.** This is an independent community tool and is **not** affiliated with, endorsed by, or sponsored by Kiwix, openZIM, Google, YouTube, Amazon/Kindle, Open Library/Internet Archive, Project Gutenberg, or any government agency or other trademark holder named solely for descriptive or compatibility purposes. All trademarks belong to their respective owners.
5. **Network security.** Local web interfaces on `127.0.0.1` have no login by default. **Do not** expose them directly to the public internet without authentication and HTTPS. Terra's LAN mode serves every book in the library **without a password**; use it only on a trusted network.
6. **Not legal advice.** This document reflects the developer's views on open access and digital preservation, not legal advice. If you are unsure whether a use is permitted in your country, consult a qualified attorney.

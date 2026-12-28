# ![ZIMS — ZIM Maker Studio](assets/zims-header.png)

### Acknowledgments & special thanks

Thank you to the maintainers and contributors who make it possible to turn websites, books and media into offline libraries.

<table>
  <tr>
    <td align="center" width="140"><a href="https://github.com/yt-dlp/yt-dlp"><img src="https://avatars.githubusercontent.com/u/79589310?v=4" width="40" alt="yt-dlp"><br><b>yt-dlp</b></a><br><sub>Media downloads</sub></td>
    <td align="center" width="140"><a href="https://ffmpeg.org/"><img src="https://avatars.githubusercontent.com/u/729418?v=4" width="40" alt="FFmpeg"><br><b>FFmpeg</b></a><br><sub>Audio and video</sub></td>
    <td align="center" width="140"><a href="https://github.com/openzim/libzim"><img src="assets/libzim-book.svg" width="40" alt="libzim"><br><b>libzim</b></a><br><sub>ZIM reading and writing</sub></td>
    <td align="center" width="140"><a href="https://kiwix.org/"><img src="https://avatars.githubusercontent.com/u/826219?v=4" width="40" alt="Kiwix"><br><b>Kiwix</b></a><br><sub>Offline reading</sub></td>
    <td align="center" width="140"><a href="https://openzim.org/"><img src="https://avatars.githubusercontent.com/u/26540839?v=4" width="40" alt="openZIM"><br><b>openZIM</b></a><br><sub>ZIM format and tools</sub></td>
  </tr>
</table>

<details>
<summary>We also thank the teams behind</summary>

[Python](https://www.python.org/) · [python-libzim](https://github.com/openzim/python-libzim) · [lxml](https://lxml.de/) · [Pillow](https://python-pillow.org/) · [pypdf](https://github.com/py-pdf/pypdf) · [PyMuPDF](https://github.com/pymupdf/PyMuPDF) · [psutil](https://github.com/giampaolo/psutil) · [cryptography](https://cryptography.io/) · [prompt_toolkit](https://github.com/prompt-toolkit/python-prompt-toolkit) · [Termux](https://termux.dev/) · [AppImage](https://appimage.org/).

</details>

---

A portable ZIM file maker, simple as it is. **ZIM Maker Kit**.

[English](README.md) · [Bahasa Indonesia](README.id.md) · [Español](README.es.md) · [简体中文](README.zh-CN.md) · [Русский](README.ru.md)

**[Latest Release · Windows + Linux + Termux · v2.5.0](https://github.com/tukangcode/ZIMS/releases/tag/v2.5.0)** · **[Changelog](CHANGELOG.md)** · [Gallery](SHOWCASE.md) · [Linux troubleshooting](packaging/linux/README.md)

> **New in `v2.5.0`:** Adds **Terra Lite** (optional zero-JS / low-RAM Web UI alongside official `kiwix-serve` for 512 MB Smart TVs & legacy browsers, with automatic multi-folder ZIM scan across `ZIM_Library/`, `terra/library/`, `lilith/out/`, and `luna/out/`, HTTP 206 streaming, Zero-JS Subtitles/CC + TV-safe WebVTT cleaner, and zero-copy PDF/CBZ page readers), **Luna Method 6** (local movies Cinema ZIM + `DirectSource` direct full packing with cancel/resume), **Control Hub Low-Memory Mode**, and Windows port-conflict & security fixes. See **[CHANGELOG.md](CHANGELOG.md)** and **[docs/terra-lite-nonjs.md](docs/terra-lite-nonjs.md)**.

A portable toolkit for building, verifying, reading, and sharing **ZIM** archives (read with [Kiwix](https://kiwix.org/)) — from websites, PDF/EPUB books, video, audio, and wikis.

> Status: **v2.5.0** · License: **GPL-3.0-or-later** · Primary platform: **Windows x64** · Linux & Termux: **supported**

**[Terminal guide for Linux and Windows](TERMINAL.md)** · Experimental source feature. Start the interactive menu with `./zims` or `.\zims.cmd`, or pass a command such as `build books`, `verify` or `serve`.

**[Terra Lite — Zero-JS / Low-RAM TV & Legacy Browser Guide](docs/terra-lite-nonjs.md)** · Optional zero-JavaScript Web UI alongside official `kiwix-serve` for 512 MB Smart TVs (LG webOS), e-ink readers, and legacy browsers — supporting Video/Audio with HTTP 206 streaming, Zero-JS Subtitles/CC + TV-safe WebVTT cleaner, server-rendered PDF pages, 1-page-at-a-time Comics, and sanitized Web/Wiki reading.

**[Android / Termux](TERMUX.md)** · Experimental ARM64 support. Run `bash install-termux.sh --full` inside Termux to install the prebuilt native writer and test it with a small ZIM.

## Quick start

**Source version 2.5.0** · [Recent changes](CHANGELOG.md) · [Previous source (2.2.1)](https://github.com/tukangcode/ZIMS/tree/backup/pre-v2.3.3)

Check the version on [Releases](https://github.com/tukangcode/ZIMS/releases). If the bundle is older, follow the source installation instructions below for 2.5.0. GitHub’s source ZIP omits the portable runtime.

1. **Open the Hub.** On Windows, extract the entire portable bundle and run `ZIM_Maker_Kit.exe`. On Linux, install the dependencies listed below and run `sh run-linux.sh`. Choose your language in each studio. Click **Start** and **Open UI**.
2. **Try a small archive.** In Lilith, paste a channel URL or `@handle`. Choose **Videos** or **Shorts**, then **One page** and **Fetch Videos**. Review the list before building. If a handle fails, paste one public video by the creator and enable **Channel from video link**.
3. **Choose the range.** **Latest to date** includes the selected date and stops at the first older upload on each tab. Out-of-order uploads may be missed. **Fetch all** lists up to 10,000 entries per tab. Use the tab filter to review the results. The filter only changes what you see, so check your selection before building.
4. **For books or sites, open Luna.** Under **PDF & EPUB**, choose a folder, a catalog style and optional thumbnails, then build. For web pages, try 20 pages at depth 2. The starting page is depth 0. Each link adds one level. Check the result before raising the limits.
5. **Verify and read.** Run **Archive Integrity Check** in the Hub. Open the ZIM in Kiwix or add it to Terra. Use LAN sharing only on a trusted network. When jobs finish, click **Stop all & exit**. Closing the browser leaves the services running.

[![Control Hub with launch controls for Lilith, Luna, and Terra and options for LAN sharing](assets/screenshots/hub.png)](assets/screenshots/hub.png)

| [Luna](SHOWCASE.md) | [Lilith](SHOWCASE.md) |
| --- | --- |
| [![Luna](assets/screenshots/luna-bookshelf.webp)](SHOWCASE.md) | [![Lilith](assets/screenshots/lilith-library.webp)](SHOWCASE.md) |

<details>
<summary>View Lilith and Luna screenshots</summary>

**Lilith · Video and audio import**

[![Lilith import options for video links, file lists, and local media folders](assets/screenshots/lilith-import.png)](assets/screenshots/lilith-import.png)

**Luna · HTML Stitcher**

[![Luna HTML Stitcher combining saved HTML, SingleFile pages, and Markdown into a ZIM archive](assets/screenshots/luna-html.png)](assets/screenshots/luna-html.png)

**Luna · WARC & Mirror**

[![Luna options for converting WARC and WACZ files or archiving a section of a website](assets/screenshots/luna-warc.png)](assets/screenshots/luna-warc.png)

</details>

---

## Features

- **Web and wiki archives.** Stitch saved HTML, SingleFile pages, and Markdown into a linked archive. Import WARC/WACZ files, mirror a site, or pick MediaWiki articles through the API.
- **Books and courses.** Build searchable PDF and EPUB libraries, or turn SCORM, IMSCC, and course folders into offline courses.
- **Video and audio.** Scan local folders, import links from JSON, CSV, or TXT, remove duplicates, and tag by keyword or with optional AI. Choose video quality or build an audio-only archive.
- **Archive checks.** Verify ZIM integrity and calculate SHA-256 checksums before sharing.
- **Offline sharing.** Serve your library on a trusted LAN with a QR code, or try the experimental USB/SD builder with Smart Sync and FAT32 splitting.
- **Dark mode by default.** Hub, Luna, and Lilith each remember your theme choice in this browser.
- **Interface languages.** Choose English, Indonesia, Español, 简体中文, or Русский in the Hub, Luna, and Lilith. Each interface remembers its own language. Some logs and technical messages remain in English.
- **Windows control panel.** Launch `ZIM_Maker_Kit.exe` to see CPU and memory use, free disk space, and running services. Use **Open Hub** to reopen a closed tab. Closing a tab leaves servers running. Use the red **Stop all & exit** button or the window **×**, then confirm. Wait for the panel to close before unplugging a drive. Starting Terra here keeps it local. Use the Hub for LAN sharing.


### Lilith · YouTube channels

Paste a channel URL or `@handle`. Auto lists both Videos and Shorts unless the URL specifies a tab. Each page requests 50 items per tab by default, up to 100. Increase the page number and choose **Append & Dedupe** to keep earlier results. Cancel stops the current fetch without replacing your list.

In Build, opt into WebVTT subtitles, extra metadata, or up to 100 top-level YouTube comments per video. All three default to off. Comments include public display names and exclude replies. YouTube decides the order and availability. Repackaging uses cached data only. Turning off an option excludes it from the next archive but does not erase local cache files. Basic title, duration and channel information remain available.

### Low memory and local movie recovery

In Control Hub, check **Low memory** before starting a service. For an existing service, stop it after the current job finishes and start it again. See [memory limits](docs/terra-lite-nonjs.md#reducing-memory-on-the-server).

In Luna Method 6, choose **Option A** for a local folder. **Direct** (`copy_raw`) packs the original video in 1 MiB blocks and preserves its tracks and metadata. **Smart** streams compatible MP4/M4V and WebM inputs directly and stages only conversions. **Encode** stages H.264/AAC output. If FFmpeg is unavailable or a conversion falls back to the original, check codec support on the playback device. Browser uploads still need a temporary file.

Keep source drives connected and unchanged through verification. A changed or missing direct input stops publication and preserves the previous ZIM. Allow space for the new archive, thumbnails, subtitles and any conversions. The verified ZIM is self-contained. Retrying restarts the ZIM writer and streams the original inputs again.

After an interrupted Luna Method 6 build, select the same local movie folder, archive slug and video settings, then build again. Luna reuses completed videos with matching source and output file metadata. Changed or incomplete videos are processed again. Posters, subtitles and the catalog are rebuilt. A partially encoded film restarts from the beginning. Temporary browser uploads may need to be uploaded again. Checkpoints are local and removed after a successful build.

### Archiving options and limits

- Lilith: choose one page, all (up to 10,000 per tab), or an inclusive date cutoff. Date mode stops at the first older upload per tab. If a handle fails, paste a public video link and enable **Channel from video link**.
- Lilith: select **YouTube** or **Multi-site (experimental)** for HTTP(S) media URLs supported by yt-dlp. Provider compatibility varies. Live, DRM-protected, and private media are excluded.
- Luna: depth 0 fetches the seed page and its assets only. robots.txt is used only for sitemap discovery; crawl rules are not filtered. Archive only sites you have permission to access.
- Lilith: enter target counts for Videos and Shorts in the page calculator. For 125 videos at 50 per tab, fetch pages 1–3 with Append & Dedupe, then keep 25 from page 3.
- Luna: count clicks from the seed to choose depth. Optional sampling estimates HTML only. Book thumbnails use embedded EPUB images and PDF first pages (PyMuPDF, bundled on Windows, optional via `pip install pymupdf` elsewhere). Turn off Book thumbnails to skip rendering.
- Lilith displays archived comments below the video player. After a verified ZIM, keep online media cache, clean after a cancellable 30-second countdown, or clean immediately. Original local files and failed downloads are retained.
- Challenge handling: **Stop on challenge** (default), **Pause for operator retry**, or **Auto-solve CAPTCHA via API**. Solver mode detects Turnstile / reCAPTCHA / hCaptcha challenges, solves them through 2Captcha, CapSolver, YesCaptcha, CapMonster Cloud, UpgradeIn, or a custom 2Captcha-compatible endpoint, posts the token back, and resumes the crawl automatically within a per-job solve budget. No browser cookies are imported. Use an authorized WARC/WACZ capture for browser-session content.
- The HTTP crawler does not execute JavaScript or SPA APIs. WARC/WACZ conversion does not yet support full replay, revisit records, redirects, or partial responses.

## Why I made this tool

Basically, I was bored and needed it for myself. No idea if anyone wants to use it or fork it.

ZIM Maker Kit was built with a simple philosophy:

1. Click and it runs.
2. Simple and easy to use.
3. Disposable.
4. Open source.

---

## AI Transparency

I'd say AI did about **90% of the work** on ZIMS. My **10%** was debugging and checking that things actually worked.

I used AG (Antigravity) via NEON and Hydrogen, along with Opus, Codex, 6.2 Astra, and 6.3 Astra. For features AG couldn't build, I used abliterated versions of Qwen and GLM Flash 5.3.

## What's inside?

| Module | Default address | Purpose |
| --- | --- | --- |
| **Hub** | `http://127.0.0.1:8780` | Control panel: start/stop every studio, view logs, check ZIM integrity, and build USB/SD *Sneakernet* packages (**experimental**). |
| **Luna** | `http://127.0.0.1:8789` | Web & document studio: saved-HTML stitcher, website archiving (WARC/WACZ), MediaWiki, courses/docs, and a **PDF & EPUB library maker** with 4 offline themes (*Kindle*, *Open Library*, *Project Gutenberg*, *Minimal*). |
| **Lilith** | `http://127.0.0.1:8788` | Video/audio studio: local media and supported online sources → ZIM. Includes a Tampermonkey userscript for collecting YouTube links. |
| **Terra** | `http://127.0.0.1:8443` | Local Kiwix reader server with optional LAN sharing and QR code. |

Every studio opens in your **default browser**. Lilith and Luna include a **⏹ Stop Preview** button to release `.zim` file locks on Windows.

Why Lilith, Luna, and Terra?

Well, Lilith is a demon, a succubus, sometimes even a demon lord. Demons have all that forbidden knowledge, so...

Luna? The moon. That's it.

Terra? Our Earth.

---

## System requirements

- **Windows 10/11 x64** (the portable bundle ships Python, FFmpeg, yt-dlp, and Kiwix Tools)
- 4 GB RAM or more recommended. Allow enough free disk for both the old and the replacement ZIM when rebuilding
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

### A. Portable Windows x64

Download the Windows bundle from [GitHub Releases](https://github.com/tukangcode/ZIMS/releases/tag/v2.3.3-beta.1). Close any older running ZIMS instances before launching the new version. Extract the entire folder somewhere writable, and double-click `ZIM_Maker_Kit.exe`. Keep `bin` and `runtime` next to the EXE. In the Hub, click **Start**, then **Open UI**. Click **Stop all & exit** before unplugging a USB drive.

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

### C. Linux (experimental)

Download the Linux ZIP from [GitHub Releases](https://github.com/tukangcode/ZIMS/releases/tag/v2.3.3-beta.1). Extract the Linux ZIP, and open a terminal in the extracted folder. First-time setup needs internet access. On Debian 13 x86-64, run

```bash
sudo apt install python3 python3-venv ffmpeg kiwix-tools
sh run-linux.sh
```

Check the terminal output for the actual ports.

### D. YouTube userscript

This userscript makes it easy to grab links to YouTube videos, channels, and Shorts. You know how to use it, right?

Install Tampermonkey, then import `Userscript/lilith_harvester.user.js`. It injects **+ Add Video** / **+ Add Playlist** buttons below video titles (Home, Search, Channel, Watch, Shorts, Playlist). For playlists you are asked whether to grab **all videos** or **only the first**. Guide: [`Userscript/Guide.md`](Userscript/Guide.md).

---

## Running the tests

Not sure what these do besides a health check.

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

This was supposed to build `ZIMBOX.img` too, but somehow I ended up with this instead. ZIMBOX OS will follow.

The Hub's USB/SD *Sneakernet* builder is **experimental**. It has only been tested on **one 16 GB FAT32 flash drive** (small archive, `START_HERE.html` generation, SHA-256 verification, Smart Sync, and synthetic FAT32 file splitting). Multi-GB splits and other filesystems or devices have **not** been tested.

- Use a new empty folder or a backed-up drive.
- Never unplug the device mid-copy.
- Run **ZIM Integrity Check** before distributing the result.

---

## Sponsors and thanks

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

## License and legal disclaimer

1. **License.** The project's code is released under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)**. See `LICENSES/`. Third-party software (FFmpeg, yt-dlp, Kiwix Tools, Python libraries) remains under its own licenses.
2. **NO WARRANTY.** THIS SOFTWARE IS PROVIDED **"AS IS"**, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS, CONTRIBUTORS, OR SPONSORS BE LIABLE FOR ANY CLAIM, DAMAGES, DATA LOSS, OR OTHER LIABILITY ARISING FROM THE USE OF THIS SOFTWARE.
3. **User responsibility.** You are **solely responsible** for how you use this software and for any content you download, archive, convert, or redistribute. Comply with copyright law, data-protection and privacy law, intellectual property rights, website terms of service, and the regulations of your jurisdiction. Do not redistribute copyrighted material without proper authorization.
4. **No affiliation.** This is an independent community tool and is **not** affiliated with, endorsed by, or sponsored by Kiwix, openZIM, Google, YouTube, Amazon/Kindle, Open Library/Internet Archive, Project Gutenberg, or any government agency or other trademark holder named solely for descriptive or compatibility purposes. All trademarks belong to their respective owners.
5. **Network security.** Local web interfaces on `127.0.0.1` have no login by default. **Do not** expose them directly to the public internet without authentication and HTTPS. Terra's LAN mode serves every book in the library **without a password**. Use it only on a trusted network.
6. **Not legal advice.** This document reflects the developer's views on open access and digital preservation, not legal advice. If you are unsure whether a use is permitted in your country, consult a qualified attorney.

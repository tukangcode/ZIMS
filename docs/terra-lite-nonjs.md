# Terra Lite — Zero-JS / Low-RAM Web UI Guide

**Terra Lite** (`terra/lite_server.py`) is an optional, **100% JavaScript-free** offline ZIM server built alongside ZIMS's official `kiwix-serve` engine.

Official `kiwix-serve` (port `8443`) stays completely intact for modern phones and PCs. Terra Lite (default port `8444`) adds a lightweight server-rendered Web UI designed for constrained browsers that crash, run out of memory, or fail to execute modern SPA JavaScript:

- **Low-RAM Smart TVs** (e.g., rooted or stock 512 MB RAM LG webOS TVs)
- **E-ink readers** (Kindle / Kobo browsers)
- **Legacy mobile/desktop browsers** (Android 4–6, older WebKit/Blink, NetSurf, Dillo, Links2, `w3m`, Lynx)

---

## What Terra Lite Supports (0% JavaScript)

Every page served by Terra Lite contains **zero `<script>` tags** and enforces `Content-Security-Policy: script-src 'none'`. All filtering, search, pagination, subtitle switching, and PDF/comic page flipping happen server-side via standard HTML links and `<form method="GET">` controls.

| Content Type | Supported ZIMs | How Terra Lite Serves It |
| :--- | :--- | :--- |
| **Video & Movies** | Lilith (`manifest.json` / `data.js`), Luna Cinema M6 (`LUNA_MOVIE_MANIFEST`), raw `.mp4`/`.webm`/`.mkv` | Paginated cards (`12/page`) → HTML5 `<video controls>` + **HTTP `206 Partial Content` streaming** directly from `libzim` (256 KiB slices, seeking works on multi-GB movies with minimal RAM) + Direct Stream / Download / `.m3u` playlist. |
| **Subtitles / CC** | Lilith (`subTracks` / `subs`), Luna M6 (`subTracks`), sidecar `.vtt`/`.srt` | Zero-JS **`Subtitles / CC:`** track switcher (`?sub=0`, `?sub=1`, `?sub=off`) right under the player, emitting only the chosen `<track kind="subtitles" ... default>` through `/z/<zid>/vtt/<path>` — which strips YouTube `<c>`/`<timestamp>` tags, `align:` cue noise, and ASS `{\an8}` tags for older TV parsers. Includes **`Read Transcript`** (`?tr=1`) and **`Save .vtt`**. |
| **Music & Audio** | Lilith audio archives, raw `.m4a`/`.mp3`/`.ogg`/`.flac`/`.wav` | Paginated track list → `<audio controls>` + Prev/Next links + downloadable `.m3u` playlist for native TV/phone media players. |
| **PDF Books** | Luna Documents M5, raw `.pdf` | Server-side **1-page-at-a-time JPEG rendering** with `PyMuPDF` (`?page=1` with Prev / Next / Jump-to-page + Small / TV Normal / Large zoom + bounded 16 MiB LRU cache), **`Text Mode`** toggle, and **`Download PDF`**. No browser PDF plugin required. |
| **Comics & Manga** | Luna M5 `.cbz`/`.zip`, raw `.cbz` | Server-paginated **1 image per view** (`?page=1`) so 512 MB TVs never load 200 images into RAM at once. |
| **Web, Wiki & EPUB** | Wikipedia, Luna M1–M5, generic Kiwix ZIMs | `libzim` fulltext/title search (`?q=...`), Lite HTML sanitizer (strips `<script>`, heavy CSS, iframes, inline event handlers; unwraps `<noscript>` images; rewrites internal links; optional **`Text Only`** toggle & automatic section chunking for huge pages) + **`Raw Original`** fallback. |
| **Any File** | Any `.zim` archive | Built-in **Files** browser (`/z/<zid>/files/`) with type filter chips (`All`, `Video`, `Music/Audio`, `PDF`, `Comics`, `Pages`, `Images`, `Other`) and direct streaming downloads. |

---

## Quick Start

### Option 1: Dual Mode from the Control Hub (Recommended)
Run **both** official JS `kiwix-serve` (`:8443`) and **Terra Lite Non-JS** (`:8444`) at the same time:

1. Start ZIMS Hub (`ZIM_Maker_Kit.exe` or `Launch_ZIM_Maker_Kit.bat`).
2. In the **Terra · Kiwix** card:
   - Check **Share all books on the LAN without a password** (only on a trusted local Wi-Fi/LAN).
   - Check **Also enable Non-JS / Low-RAM TV UI (port 8444)**.
3. Click **Start**.
4. Open the URL that matches your device:
   - **Phones & PCs (Full JS Kiwix):** `http://<laptop-ip>:8443/`
   - **LG webOS TV / E-Ink / Non-JS browser:** `http://<laptop-ip>:8444/`
5. Clicking **Stop Kiwix** stops both `kiwix-serve` and Terra Lite and cleanly releases all Windows `libzim` file locks.

### Option 2: Standalone CLI (No `kiwix-serve` Needed)
Run **only** Terra Lite directly from a terminal (useful if port `8443` is already in use or on low-RAM hosts):

**Windows (portable bundle):**
```powershell
.\runtime\python.exe -B -X utf8 zmk_main.py terra --lite --host 0.0.0.0 --port 8444
```

**Linux / macOS / source install:**
```bash
python3 zmk_main.py terra --lite --host 0.0.0.0 --port 8444
```

**Run both via CLI (`kiwix-serve` on `8443` + Terra Lite on `8444`):**
```powershell
.\runtime\python.exe -B -X utf8 zmk_main.py terra --host 0.0.0.0 --port 8443 --lite-port 8444 --no-browser
```

**Optional flags:**
- `--dir <folder>` — add extra ZIM folders to watch and serve (repeatable).
- Environment override for Hub: `ZMK_TERRA_LITE_PORT=8444`.

---

## Reducing memory on the server

In Control Hub, turn on **Low memory** (**Hemat RAM**) before starting the studios or Terra. Restart any already running service to change its mode. The browser remembers this setting. For a standalone source install, set `ZIMS_LOW_MEMORY=1` before starting the process.

| Server setting | Standard | Low memory |
| --- | ---: | ---: |
| PDF image cache | 16 pages, 16 MiB | 4 pages, 4 MiB |
| PDF page rendering target | Up to about 4 megapixels | Up to about 2 megapixels |
| ZIM writer workers in Luna and Lilith | libzim default | 1 |
| Luna M6 video decoding and encoding threads | FFmpeg default | 1 per codec |

Terra Lite reads the PDF from the ZIM buffer. It renders one page at a time and reuses the same JPEG for simultaneous requests. Large drawings and unusually tall pages are scaled down. Use **Download PDF** for the original resolution. These limits apply to individual operations. Total memory also depends on the archive, native decoder and number of connected devices.

## PDF support for source installs

With the standard `requirements.txt`, Terra Lite uses `pypdf` for paginated text and keeps the original PDF available for download. Scanned pages may contain no selectable text. For page images, install `python -m pip install pymupdf` in the same Python environment and restart Terra Lite. The Windows portable bundle and Linux AppImage already include PyMuPDF.

## Tips for 512 MB Smart TVs (LG webOS)

- **Use Dark Mode (default) or Light Mode:** Click **Light** / **Dark** in the top bar (stored in the URL query string, no cookies or JS required).
- **Save extra RAM on huge catalogs:** Click **No Thumbs (Low RAM)** / **No Posters** on video or movie grids, or **Text Only** on large Wikipedia/web pages.
- **Switching Subtitles with a TV Remote:** Scroll just below the video to the **`Subtitles / CC:`** bar and click any track (`Off`, `EN`, `ID`, `Track 1`, …). Terra Lite reloads the page with only that cleaned `.vtt` track active as `default`. If your TV's HTML5 player still hides captions, click **`Read Transcript`** to view the dialogue as plain text.
- **Native TV Media Player / VLC:** Click **`Direct Stream`** or **`M3U Playlist`** (`/z/<zid>/playlist.m3u`) if you prefer playing videos through an external hardware-accelerated media player on your TV.
- **Codec compatibility:** For older LG webOS TVs, encode or remux videos in Lilith / Luna M6 as **H.264 + AAC MP4** (AV1/VP9/Opus may not decode on legacy TVs).

---

## Troubleshooting

- **"Port 8443 is in use by another process" when starting Terra in Hub:**
  - Another `kiwix-serve` instance (for example, an earlier `zims.py serve` terminal session) is already bound to `0.0.0.0:8443`.
  - Either close that earlier `zims.py serve` terminal and click **Start** in Hub, **or** run Terra Lite standalone on port `8444` (`zmk_main.py terra --lite --host 0.0.0.0 --port 8444`).
- **TV cannot reach `http://<laptop-ip>:8444/`:**
  - Confirm both devices are on the same Wi-Fi/LAN subnet and your Windows network profile is set to **Private** (allow `python.exe` through Windows Defender Firewall on Private networks).
- **New `.zim` file does not appear yet:**
  - Drop `.zim` files into `ZIM_Library/`, `lilith/out/`, `luna/out/`, or `terra/library/`. Terra Lite automatically detects new, updated, or removed ZIM files every 3 seconds and closes stale handles cleanly.

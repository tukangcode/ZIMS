# ZIMS — Changelog

[English](#en) · [Bahasa Indonesia](#id) · [Español](#es) · [简体中文](#zh-cn) · [Русский](#ru)

[English](README.md) · [Bahasa Indonesia](README.id.md) · [Español](README.es.md) · [简体中文](README.zh-CN.md) · [Русский](README.ru.md)

<a id="en"></a>

## English

### 2.5.0 · Stable Release (Windows x64, Linux AppImage & Termux ARM64)

- **Terra Lite — Zero-JS / Low-RAM Web UI (`terra/lite_server.py`):** Added an optional, 100% JavaScript-free companion Web UI alongside official `kiwix-serve` (preserving all existing official JS `kiwix-serve` functionality untouched) for 512 MB Smart TVs (LG webOS), e-ink readers, and legacy browsers.
  - **Automatic Multi-Folder ZIM Scan & Live Watch:** Shares Terra's automatic discovery across `ZIM_Library/`, `terra/library/`, `lilith/out/`, and `luna/out/` (up to 2 subfolders deep), hot-refreshing newly built Lilith/Luna ZIMs automatically every ~3 seconds and releasing stale `libzim` handles cleanly.
  - **Video, Audio & Subtitles / CC:** Supports Lilith video/audio, Luna Cinema M6 (`subTracks`), and raw `.mp4`/`.webm`/`.mkv`/`.avi`/`.ts`/`.m4a`/`.mp3` with HTTP `206 Partial Content` streaming directly from `libzim`, M3U playlists, Zero-JS `Subtitles / CC` track switcher (`?sub=0|1|off`), Smart-TV-safe WebVTT cleaner (`/z/<zid>/vtt/<path>`, stripping YouTube `<c>`/timestamp tags, cue settings & ASS `{\an8}` tags, capped at 8 MiB with `413` guard), and `Read Transcript` fallback.
  - **Zero-Copy PDF & CBZ Comic Readers:** Streams PDFs and `.cbz` archives directly from `libzim` `memoryview` via `_ZimBuffer` (zero full-file copy in Python), renders 1 PDF page at a time via `PyMuPDF` with pixel limits (`2–4 MP`), single-flight `_PDF_LOCK`, bounded LRU cache, and automatic `pypdf` text fallback when PyMuPDF is not installed.
  - **Web/Wiki & Universal File Browser:** Lite HTML sanitizer (strips scripts/iframes/handlers, unwraps `<noscript>`, optional Text Only & section chunking), `libzim` search, universal file explorer, strict numeric/Range parsing, and RFC 6266 UTF-8 download filenames. Launch via Control Hub (**Also enable Non-JS / Low-RAM TV UI**), `terra --lite-port 8444`, or standalone `terra --lite`. See [docs/terra-lite-nonjs.md](docs/terra-lite-nonjs.md).
- **Luna Method 6 — Local Movies Cinema ZIM & Direct Full Packing (`luna/engines/m6_movies/movies.py`, `luna/core/zim_builder.py`):**
  - Scans local movie folders and uploads with FFmpeg probing, sidecar/embedded `.vtt`/`.srt`/`.ass` subtitle extraction, poster thumbnails, optional AI metadata enrichment, and offline cinema UI.
  - **Direct Full Packing (`DirectSource`):** Streams compatible local videos straight into the verified ZIM without copying gigabytes into the workspace, with Windows `fstat`/path source-change protection, cancellation during direct stream/encode, resume of completed local videos on retry, container/MIME preservation for raw formats, and direct-packed count/size reporting.
- **Control Hub Low-Memory (`Hemat RAM`) Mode:** Added a remembered **Low memory** toggle in Control Hub (`hub/ui.html`, `hub/server.py`) scoped to newly started services (`ZIMS_LOW_MEMORY=1`), shrinking Terra Lite PDF cache (4 pages / 4 MiB, 2 MP render limit), `libzim` writer threads (1), and Luna M6 FFmpeg threads (1).
- **Security, Windows Stability & CI Fixes:** Detect Windows `0.0.0.0` wildcard port conflicts cleanly (`SO_EXCLUSIVEADDRUSE`), verify child listener ownership via `psutil` in `_wait_tcp`, restrict Luna temporary upload cleanup strictly to `_uploads`, match uploaded movie subtitles per batch, and run `tests/test_terra_lite.py` & `tests/test_luna_movies.py` in GitHub Actions CI on Linux and Windows.

### 2.4.0 · Stable Release (Windows x64, Linux AppImage & Termux ARM64)

- **Critical Fix — >2 GiB ZIM Creation on Windows x64:** Fixed a 32-bit `ftell()`/`fseek()` overflow in `libzim`'s `BinaryFile` on Windows x64 (LLP64) that caused any ZIM archive larger than 2 GiB to fail validation with `"Zim file(s) is of bad size or corrupted."`. Added a dynamic, version-independent compatibility shim (`hub/libzim_compat.py`) wired into Lilith, Luna, and `zims doctor`, with automatic no-op on 64-bit Linux/macOS/Termux ARM64 and future patched upstream `libzim` builds.
- **Luna Windows Handle Cleanup:** Release the native `libzim` writer cleanly in `finally:` before staging validation and cleanup in `luna/core/zim_builder.py`.
- **Clean SemVer Consolidation (`v2.4.0`):** Merged `ZIMSparkt` (`2.3.3-beta.1` / `2.3.3-beta.2`) into `main` and unified `APP_VERSION = '2.4.0'` across Hub, Lilith, Luna, and Terra (replacing Terra's stale `2.0.0`).

### 2.3.3 Beta 2 · ZIMSparkt Community Testing Pre-Release (Beta / Experimental)

- **Lilith — Full YouTube Playlist Capture (Beta):** Full support for `playlist?list=...`, `watch?v=...&list=...`, `youtu.be/...?list=...`, and bare `PL...` playlist IDs via `--yes-playlist`, plus the new **"Capture all playlist videos (ignore tab & page)"** checkbox in Web UI and `--all-playlist` in CLI/TUI.
- **Lilith — Pause / Resume & Download Delay (Beta):** Pause and resume active downloads safely in Web UI (`/api/pause`, `/api/resume`) and configure a 0–120s inter-download delay with random jitter in Web UI, CLI (`--delay`), and TUI (*Download delay*).
- **Lilith — Sound Alarm + Custom Audio (Beta):** Offline built-in Web Audio chimes for build completion, build errors, and individual video failures, plus custom audio upload (`.mp3`, `.wav`, `.ogg`, `.m4a`, `.webm`, `.flac`, `.aac`, max 5 MB) with volume slider, test, and reset controls. CLI and TUI also support `--alarm` / *Sound alarm* for terminal/system beeps.
- **Lilith — FFmpeg Remux & Encode Hardening:** Explicit stream mapping (`-map 0:v:0 -map 0:a:0? -sn -dn`), corrupt-packet/PTS tolerance (`-fflags +genpts+discardcorrupt -err_detect ignore_err`), direct HTTPS DASH priority over HLS, stale partial cleanup, 1× automatic re-download fallback on rejected streams, and unfiltered FFmpeg error reporting.
- **Luna — Method 5 & Proxy Fixes:** Fixed multi-`.cbz` filename collision and chapter ordering, fixed Markdown string-heading `TypeError`, fixed real `PySocks` SOCKS4/5 transport for Python 3.12+, bundled `PySocks` in Windows CI, added Method 2B `preview_only` / `page_urls` selection, and added `ZIMS_LOW_MEMORY=1` writer mode.
- **TUI & Packaging Fixes:** Fixed CLI `hanime` theme and `doctor` checks, TUI `archive_menu` error handling, Windows `libzim` file-lock leaks during updates/recovery, and AppImage `--terminal` preview/background launch.
- **Standalone Companion Tool — ZSpark (Experimental):** Universal ZIM `verify` / `inspect` / `extract` / `pack` / `repack` / `split` tool published as an independent repository with CLI, TUI, and lightweight Web UI: https://github.com/tukangcode/ZSpark

### ZIMSparkt · Proxy, CAPTCHA, Theme & Comic Enhancements

- SOCKS5 proxy support across the Luna crawler chain and the Lilith proxy pool: `socks4/socks4a/socks5/socks5h` URLs accepted everywhere, schemeless entries default to `http://`, and "Test Proxies" now performs a real SOCKS5 handshake probe. PySocks added to requirements.
- New CAPTCHA solver integration: Cloudflare Turnstile (plus reCAPTCHA v2/v3 and hCaptcha) can be solved automatically via 2Captcha, CapSolver, YesCaptcha, CapMonster Cloud, or any 2Captcha-compatible custom API. Configure in Luna's crawl settings with a connection test; solved tokens are posted back to the challenge and the crawl resumes automatically, with a per-job solve budget.
- Hanime-style dark-pink theme added to Hub, Luna and Lilith (three-way toggle: Dark → Light → Hanime) and as a fifth Method 5 library style ("Hanime Manga Shelf").
- Method 5 now accepts `.cbz`/`.zip` comic and doujin archives: page images are extracted into a built-in offline manga reader (prev/next buttons, keyboard arrows, click-to-advance) inside the ZIM, while the original archive stays downloadable.
- UpgradeIn local solver integrated as the default CAPTCHA provider (CapSolver-compatible API, ~$0.75/1k Turnstile), and its local residential proxy endpoints (HTTP :8081 / SOCKS5 :1081, rotating or sticky per country/session) are surfaced in Luna's and Lilith's proxy settings. A `ROADMAP.md` collects the next round of improvements.

### 2.3.3 Beta 1 · Windows and Linux pre-release

- Portable Windows ZIP, Linux source ZIP and x86-64 AppImage with SHA-256 checksums.
- The AppImage bundles FFmpeg, Kiwix Tools, Python and PyMuPDF. It supports `--headless`, `--check` and a persistent data directory. Earlier preview data needs manual migration.
- [Linux setup and troubleshooting](packaging/linux/README.md) · [Archive screenshots](SHOWCASE.md)

### 2.3.3
- Lilith now retries unresolved handles using an exact uploader-handle match. You can also resolve a channel from a public video link.
- Choose one page, an inclusive date cutoff, or up to 10,000 entries per tab. Review Videos and Shorts with separate counts and filters.

### 2.3.2
- Replaced the YouTube estimate in the UI with a manual page calculator. Added Luna’s click-depth guide and optional PDF and EPUB cover thumbnails in four catalogs.

### 2.3.1
- Added inline offline comments, optional cache cleanup after a verified build, and website sampling for HTML size and depth. Luna uses robots.txt for sitemap discovery only.

### 2.3.0
- Added experimental multi-site media import, section crawl fixes, WARC/WACZ checks, and a manual retry option when a site requests verification.

### 2.2.1
- Previous main branch with the Windows control panel and paged YouTube fetching.

<a id="id"></a>

## Bahasa Indonesia

### 2.5.0 · Rilis Stabil (Windows x64, Linux AppImage & Termux ARM64)

- **Terra Lite — Web UI Zero-JS / Hemat RAM (`terra/lite_server.py`):** Server pendamping 100% bebas JavaScript di samping `kiwix-serve` resmi (seluruh fitur & pengaturan JS resmi tetap utuh) untuk Smart TV RAM 512 MB (LG webOS), e-ink, dan browser lama. Otomatis memindai & memantau ZIM di `ZIM_Library/`, `terra/library/`, `lilith/out/`, dan `luna/out/` (hingga 2 subfolder), mendukung streaming video/audio HTTP `206` langsung dari `libzim`, pemilih subtitle Zero-JS (`Subtitles / CC`) + pembersih WebVTT ramah TV (`/z/<zid>/vtt/<path>` dengan batas 8 MiB / `413`), pembaca PDF & komik CBZ tanpa menyalin penuh ke RAM (`_ZimBuffer`, `PyMuPDF` + fallback teks `pypdf`), mode Lite HTML, nama file unduhan Unicode (RFC 6266), dan penjelajah file. Lihat [docs/terra-lite-nonjs.md](docs/terra-lite-nonjs.md).
- **Luna Method 6 — Film Lokal Cinema ZIM & Direct Full Packing:** Memindai folder/unggahan film lokal lengkap dengan FFmpeg probe, subtitle sidecar/tertanam, poster, metadata AI, serta pengemasan langsung (`DirectSource`) tanpa menyalin video kompatibel ke workspace, dengan deteksi perubahan file aman Windows, pembatalan, dan lanjut ulang (resume).
- **Mode Hemat RAM (`Low memory`) di Control Hub & Perbaikan Stabilitas Windows:** Opsi **Hemat RAM** (`ZIMS_LOW_MEMORY=1`) tersimpan untuk layanan baru, deteksi bentrok port wildcard `0.0.0.0` di Windows (`SO_EXCLUSIVEADDRUSE`), verifikasi pemilik port di `_wait_tcp`, pembatasan pembersihan file unggahan sementara Luna, dan pengujian Terra Lite & Luna M6 di CI Linux & Windows.

- **2.4.0 (Rilis Stabil · Windows x64, Linux AppImage & Termux ARM64)** — **Perbaikan Kritis Pembuatan ZIM >2 GiB di Windows x64:** Memperbaiki overflow 32-bit `ftell()`/`fseek()` di `BinaryFile` milik `libzim` pada Windows x64 yang menyebabkan arsip ZIM di atas 2 GiB gagal validasi (`"Zim file(s) is of bad size or corrupted."`). Menambahkan shim kompatibilitas dinamis lintas-versi (`hub/libzim_compat.py`) untuk Lilith, Luna, dan `zims doctor` (no-op otomatis di Linux/macOS/Termux ARM64 64-bit), membersihkan handle writer Luna di Windows, serta menggabungkan seluruh fitur `ZIMSparkt` ke `main` dengan penomoran versi SemVer seragam `2.4.0` di Hub, Lilith, Luna, dan Terra.
- **2.3.3 Beta 2 (Pre-Release Uji Coba / Beta)** — **Lilith:** dukungan penuh playlist YouTube + opsi *"Capture all playlist videos"* (`--all-playlist`), tombol **Pause / Resume** (`/api/pause`, `/api/resume`), pengaturan **jeda antar download + jitter** (`--delay` di Web UI, CLI & TUI), **Sound Alarm + Custom Audio** (Web Audio offline bawaan + upload MP3/WAV/OGG/M4A hingga 5 MB, serta `--alarm` di CLI/TUI), dan hardening FFmpeg (`-map 0:v:0 -map 0:a:0? -sn -dn`, toleransi stream korup, auto re-download 1×, serta log error utuh). **Luna:** fix tabrakan file & urutan chapter multi-`.cbz`, fix crash heading Markdown, fix transport asli PySocks SOCKS4/5 (ter-bundle di Windows CI), preview & pilih halaman Method 2B, mode hemat RAM `ZIMS_LOW_MEMORY=1`, serta modul resolver 2Captcha *(experimental)*. **TUI/Packaging:** fix tema `hanime`, `doctor`, `archive_menu`, file-lock `libzim` di Windows, dan AppImage `--terminal`. Tool ZIM universal **ZSpark** kini tersedia sebagai repo standalone: https://github.com/tukangcode/ZSpark
- **ZIMSparkt** — Dukungan proxy SOCKS5 (`socks4/4a/5/5h`) di perayap Luna dan pool proxy Lilith, termasuk probe handshake SOCKS5 saat "Test Proxies". Integrasi resolver CAPTCHA: tantangan Turnstile/reCAPTCHA/hCaptcha bisa dipecahkan otomatis via API (2Captcha, CapSolver, YesCaptcha, CapMonster Cloud, atau API kompatibel kustom) dengan tombol uji koneksi dan batas biaya per tugas. Tema baru bergaya Hanime (pink gelap) di Hub, Luna, dan Lilith (toggle Dark → Light → Hanime), plus gaya pustaka Method 5 "Hanime Manga Shelf". Method 5 kini menerima arsip komik/doujin `.cbz` dan `.zip`: gambar halaman diekstrak menjadi pembaca manga offline built-in di dalam ZIM (tombol sebelumnya/berikutnya, panah keyboard, klik untuk maju), arsip asli tetap bisa diunduh.
- **2.3.3** — Lilith mencoba kembali dengan ID kanal jika handle cocok persis. Kanal juga bisa dicari dari tautan video. Pilih satu halaman, batas tanggal inklusif atau semua hingga 10.000 entri per tab. Jumlah dan filter Video serta Shorts dipisah.
- **2.3.2** — Kalkulator halaman manual, panduan kedalaman situs dan sampul PDF/EPUB opsional di empat katalog.
- **2.3.1** — Komentar offline di halaman video, pembersihan cache opsional setelah verifikasi dan sampel HTML. Luna membaca robots.txt hanya untuk menemukan sitemap.
- **2.3.0** — Impor multisitus eksperimental, perbaikan cakupan penelusuran, pemeriksaan WARC/WACZ dan opsi mencoba kembali secara manual saat ada verifikasi situs.
- **2.2.1** — Versi sebelumnya dengan panel kontrol Windows dan pengambilan video per halaman.

<a id="es"></a>

## Español

- **2.5.0 (Versión estable · Windows x64, Linux AppImage y Termux ARM64)** — **Terra Lite Zero-JS / Bajo RAM (`terra/lite_server.py`)** junto a `kiwix-serve` oficial (detección automática en `ZIM_Library/`, `terra/library/`, `lilith/out/` y `luna/out/`, streaming HTTP `206`, selector de subtítulos sin JS + limpiador WebVTT para Smart TV, lectura de PDF/CBZ sin copia completa), **Luna Method 6** (películas locales con empaquetado directo `DirectSource`, cancelación y reanudación), modo **Low memory** en Hub y correcciones de puertos en Windows.
- **2.4.0 (Versión estable · Windows x64, Linux AppImage y Termux ARM64)** — **Corrección crítica de ZIM >2 GiB en Windows x64:** Soluciona el desbordamiento de 32 bits en `ftell()`/`fseek()` de `libzim` que corrompía archivos ZIM de más de 2 GiB en Windows (`hub/libzim_compat.py` en Lilith, Luna y `zims doctor`), consolida `ZIMSparkt` en `main` y unifica la versión `2.4.0` en Hub, Lilith, Luna y Terra.
- **2.3.3 Beta 2 (Preliminar / Beta)** — **Lilith:** captura completa de listas de YouTube (`--all-playlist`), **Pausa/Reanudar**, **retraso entre descargas + jitter** (`--delay`), **alarma sonora + audio personalizado** (`--alarm` en CLI/TUI) y endurecimiento de FFmpeg. **Luna:** correcciones de cómics `.cbz`/Markdown, proxy SOCKS4/5 real con `PySocks`, tema **Hanime**, vista previa de páginas en Method 2B y módulo 2Captcha *(experimental)*. Herramienta independiente **ZSpark**: https://github.com/tukangcode/ZSpark
- **2.3.3** — Recuperación del canal por identificador exacto o enlace de vídeo. Selección por fecha o por pestaña completa, con filtros y recuentos separados.
- **2.3.2** — Calculadora de páginas, guía de profundidad y miniaturas PDF/EPUB en los cuatro catálogos.
- **2.3.1** — Comentarios junto al vídeo, limpieza opcional de caché y muestreo HTML. robots.txt se usa solo para localizar mapas.
- **2.3.0** — Importación experimental de otros sitios, ajustes de alcance, pruebas WARC/WACZ y reintento manual ante verificaciones.
- **2.2.1** — Versión anterior con panel de Windows y paginación de YouTube.

<a id="zh-cn"></a>

## 简体中文

- **2.5.0（稳定版 · Windows x64、Linux AppImage 与 Termux ARM64）** — 新增与官方 `kiwix-serve` 并行的零 JS 低内存 **Terra Lite**（自动扫描 `ZIM_Library/`、`terra/library/`、`lilith/out/`、`luna/out/`，支持 HTTP `206` 流媒体、零 JS 字幕切换与电视兼容 WebVTT 清洗、零拷贝 PDF/CBZ 分页阅读）、**Luna Method 6** 本地电影影院 ZIM 与 `DirectSource` 直打包（支持取消与续传）、Control Hub 低内存模式及 Windows 端口冲突与安全修复。
- **2.4.0（稳定版 · Windows x64、Linux AppImage 与 Termux ARM64）** — **关键修复：Windows x64 突破 2 GiB ZIM 体积限制：** 修复 `libzim` 在 Windows x64 下因 32 位 `ftell()`/`fseek()` 溢出导致超过 2 GiB 的 ZIM 归档校验失败的问题（`hub/libzim_compat.py`，覆盖 Lilith、Luna 和 `zims doctor`，在 64 位 Linux/macOS/Termux ARM64 自动无操作），合并 `ZIMSparkt` 至 `main` 并统一 Hub/Lilith/Luna/Terra 版本号为 `2.4.0`。
- **2.3.3 Beta 2（测试预发布 / Beta）** — **Lilith：** 支持完整抓取 YouTube 播放列表（`--all-playlist`）、**暂停/继续**、**下载间隔 + 随机抖动**（`--delay`）、**声音提醒 + 自定义音频**（CLI/TUI 支持 `--alarm`）以及 FFmpeg 封装/转码加固。**Luna：** 修复多本 `.cbz` 漫画冲突与 Markdown 标题崩溃、真 `PySocks` SOCKS4/5 代理、**Hanime** 主题、Method 2B 页面预览选择以及实验性 2Captcha 模块。独立通用 ZIM 工具 **ZSpark**：https://github.com/tukangcode/ZSpark
- **2.3.3** — 通过精确匹配用户名或视频链接查找频道。支持按日期或整个标签页获取，视频和 Shorts 分别统计和筛选。
- **2.3.2** — 分页计算器、抓取深度指南和四种书库样式的 PDF/EPUB 封面缩略图。
- **2.3.1** — 离线评论、可选缓存清理和 HTML 采样。robots.txt 仅用于发现站点地图。
- **2.3.0** — 实验性多站点导入、抓取范围修正、WARC/WACZ 检查和遇到验证时的手动重试。
- **2.2.1** — 上一版本，包含 Windows 控制面板和 YouTube 分页。

<a id="ru"></a>

## Русский

- **2.5.0 (Стабильный релиз · Windows x64, Linux AppImage и Termux ARM64)** — добавлен **Terra Lite** без JavaScript и с низким потреблением RAM рядом с официальным `kiwix-serve` (автосканирование `ZIM_Library/`, `terra/library/`, `lilith/out/`, `luna/out/`, потоковая передача HTTP `206`, переключатель субтитров без JS + очистка WebVTT для Smart TV, постраничное чтение PDF/CBZ без полного копирования в память), **Luna Method 6** для локальных фильмов с прямой упаковкой `DirectSource`, режим **Low memory** в Control Hub и исправления конфликтов портов на Windows.
- **2.4.0 (Стабильный релиз · Windows x64, Linux AppImage и Termux ARM64)** — **Критическое исправление создания ZIM >2 ГБ в Windows x64:** исправлено 32-битное переполнение `ftell()`/`fseek()` в `libzim` на Windows x64, из-за которого архивы больше 2 ГБ не проходили проверку (`hub/libzim_compat.py` в Lilith, Luna и `zims doctor`), ветка `ZIMSparkt` объединена в `main`, версии Hub, Lilith, Luna и Terra приведены к `2.4.0`.
- **2.3.3 Beta 2 (Предварительная сборка / Beta)** — **Lilith:** полный захват плейлистов YouTube (`--all-playlist`), **Пауза/Продолжение**, **задержка между загрузками + джиттер** (`--delay`), **звуковой сигнал + свой аудиофайл** (`--alarm` в CLI/TUI) и усиление FFmpeg. **Luna:** исправления комиксов `.cbz`/Markdown, настоящий `PySocks` SOCKS4/5 прокси, тема **Hanime**, предпросмотр страниц Method 2B и экспериментальный модуль 2Captcha. Отдельный универсальный инструмент **ZSpark**: https://github.com/tukangcode/ZSpark
- **2.3.3** — Поиск канала по точному имени или ссылке на видео. Загрузка списка до выбранной даты или всей вкладки. Раздельные счётчики и фильтры видео и Shorts.
- **2.3.2** — Калькулятор страниц, руководство по глубине обхода и обложки PDF/EPUB во всех четырёх каталогах.
- **2.3.1** — Комментарии под видео, очистка кэша по выбору и выборка HTML. robots.txt используется только для поиска карт сайта.
- **2.3.0** — Экспериментальный импорт с других сайтов, исправления границ обхода, проверки WARC/WACZ и ручной повтор при проверке доступа.
- **2.2.1** — Предыдущая версия с панелью управления Windows и постраничной загрузкой YouTube.

# ![ZIMS — ZIM Maker Studio](assets/zims-header.png)

### Apresiasi dan terima kasih khusus

Terima kasih kepada para pengelola dan kontributor yang memungkinkan ZIMS mengubah situs web, buku, dan media menjadi perpustakaan luring.

<table>
  <tr>
    <td align="center" width="140"><a href="https://github.com/yt-dlp/yt-dlp"><img src="https://avatars.githubusercontent.com/u/79589310?v=4" width="40" alt="yt-dlp"><br><b>yt-dlp</b></a><br><sub>Unduhan media</sub></td>
    <td align="center" width="140"><a href="https://ffmpeg.org/"><img src="https://avatars.githubusercontent.com/u/729418?v=4" width="40" alt="FFmpeg"><br><b>FFmpeg</b></a><br><sub>Audio dan video</sub></td>
    <td align="center" width="140"><a href="https://github.com/openzim/libzim"><img src="assets/libzim-book.svg" width="40" alt="libzim"><br><b>libzim</b></a><br><sub>Baca dan tulis ZIM</sub></td>
    <td align="center" width="140"><a href="https://kiwix.org/"><img src="https://avatars.githubusercontent.com/u/826219?v=4" width="40" alt="Kiwix"><br><b>Kiwix</b></a><br><sub>Pembaca luring</sub></td>
    <td align="center" width="140"><a href="https://openzim.org/"><img src="https://avatars.githubusercontent.com/u/26540839?v=4" width="40" alt="openZIM"><br><b>openZIM</b></a><br><sub>Format dan alat ZIM</sub></td>
  </tr>
</table>

<details>
<summary>Terima kasih juga kepada tim di balik</summary>

[Python](https://www.python.org/) · [python-libzim](https://github.com/openzim/python-libzim) · [lxml](https://lxml.de/) · [Pillow](https://python-pillow.org/) · [pypdf](https://github.com/py-pdf/pypdf) · [PyMuPDF](https://github.com/pymupdf/PyMuPDF) · [psutil](https://github.com/giampaolo/psutil) · [cryptography](https://cryptography.io/) · [prompt_toolkit](https://github.com/prompt-toolkit/python-prompt-toolkit) · [Termux](https://termux.dev/) · [AppImage](https://appimage.org/).

</details>

---

Pembuat ZIM file portable, simple as it is **ZIM Maker Kit**.

[English](README.md) · [Bahasa Indonesia](README.id.md) · [Español](README.es.md) · [简体中文](README.zh-CN.md) · [Русский](README.ru.md)

**[Rilis Terbaru · Windows + Linux + Termux · v2.5.0](https://github.com/tukangcode/ZIMS/releases/tag/v2.5.0)** · **[Changelog](CHANGELOG.md#id)** · [Galeri](SHOWCASE.md) · [Pemecahan masalah Linux](packaging/linux/README.md)

> **Baru di `v2.5.0`:** Menambahkan **Terra Lite** (Web UI Zero-JS / Hemat RAM opsional di samping `kiwix-serve` resmi untuk Smart TV 512 MB & browser lama, lengkap dengan pemindaian ZIM otomatis di `ZIM_Library/`, `terra/library/`, `lilith/out/`, dan `luna/out/`, streaming HTTP 206, pemilih subtitle Zero-JS + pembersih WebVTT TV, serta pembaca PDF/CBZ hemat RAM), **Luna Method 6** (film lokal Cinema ZIM + pengemasan langsung `DirectSource`), mode **Hemat RAM** di Hub, dan perbaikan stabilitas Windows. Lihat **[CHANGELOG.md](CHANGELOG.md#id)** dan **[docs/terra-lite-nonjs.md](docs/terra-lite-nonjs.md)**.

Toolkit portabel untuk membuat, memeriksa, membaca, dan membagikan arsip **ZIM** (dibaca dengan [Kiwix](https://kiwix.org/)) — dari situs web, buku PDF/EPUB, video, audio, dan wiki.

> Status: **v2.5.0** · Lisensi: **GPL-3.0-or-later** · Platform utama: **Windows x64** · Linux & Termux: **didukung**

**[Panduan terminal Linux dan Windows](TERMINAL.md)** · Fitur eksperimental dari kode sumber. Jalankan `./zims` atau `.\zims.cmd` untuk membuka menu interaktif. Tambahkan perintah seperti `build books`, `verify`, atau `serve` untuk menjalankan tugas langsung.

**[Android / Termux](TERMUX.md)** · Dukungan eksperimental ARM64. Jalankan `bash install-termux.sh --full` di Termux untuk memasang dan menguji pembuat ZIM ARM64 tanpa compiler.

## Panduan cepat

**Versi kode sumber 2.5.0** · [Riwayat perubahan](CHANGELOG.md#id) · [Kode sebelumnya (2.2.1)](https://github.com/tukangcode/ZIMS/tree/backup/pre-v2.3.3)

Cek nomor versi di [Releases](https://github.com/tukangcode/ZIMS/releases). Jika paketnya masih versi lama, ikuti petunjuk instalasi dari kode sumber di bawah untuk memakai 2.5.0. ZIP kode sumber GitHub tidak menyertakan runtime portabel.

1. **Buka Hub.** Di Windows, ekstrak seluruh paket portabel dan jalankan `ZIM_Maker_Kit.exe`. Di Linux, pasang dependensi di bawah dan jalankan `sh run-linux.sh`. Pilih bahasa di setiap studio. Klik **Start**, lalu **Open UI**.
2. **Coba arsip kecil.** Di Lilith, tempel URL kanal atau `@handle`, pilih **Videos** atau **Shorts**, lalu **Satu halaman** dan ambil daftar video. Bila handle gagal, tempel tautan video publik milik kreator itu dan aktifkan **Cari kanal dari tautan video**.
3. **Tentukan rentang.** **Terbaru hingga tanggal** menyertakan tanggal yang dipilih dan berhenti pada unggahan pertama yang lebih lama di tiap tab. Unggahan yang tidak berurutan bisa terlewat. **Ambil semua** memuat hingga 10.000 entri per tab. Filter hanya mengubah tampilan. Periksa lagi item yang dicentang sebelum membuat ZIM.
4. **Untuk buku atau situs, buka Luna.** Di **PDF & EPUB**, pilih folder, gaya katalog dan opsi sampul, lalu buat ZIM. Untuk situs, coba 20 halaman dengan kedalaman 2. Halaman awal bernilai 0. Setiap klik tautan menambah satu tingkat.
5. **Periksa dan baca.** Jalankan pemeriksaan integritas di Hub. Buka ZIM dengan Kiwix atau tambahkan ke Terra. Bagikan lewat LAN hanya di jaringan tepercaya. Setelah pekerjaan selesai, klik **Stop all & exit**. Menutup tab saja tidak menghentikan server.

[![Hub untuk menjalankan Lilith, Luna, dan Terra serta mengatur berbagi lewat LAN](assets/screenshots/hub.png)](assets/screenshots/hub.png)

| [Luna](SHOWCASE.md) | [Lilith](SHOWCASE.md) |
| --- | --- |
| [![Luna](assets/screenshots/luna-bookshelf.webp)](SHOWCASE.md) | [![Lilith](assets/screenshots/lilith-library.webp)](SHOWCASE.md) |

<details>
<summary>Lihat tampilan Lilith dan Luna</summary>

**Lilith · Impor video dan audio**

[![Lilith mengimpor video dan audio dari tautan, daftar berkas, atau folder lokal](assets/screenshots/lilith-import.png)](assets/screenshots/lilith-import.png)

**Luna · Gabung HTML**

[![Luna menggabungkan HTML, SingleFile, dan Markdown menjadi satu arsip ZIM](assets/screenshots/luna-html.png)](assets/screenshots/luna-html.png)

**Luna · WARC dan salinan situs**

[![Luna mengonversi WARC dan WACZ atau mengarsipkan bagian situs yang dipilih](assets/screenshots/luna-warc.png)](assets/screenshots/luna-warc.png)

</details>

---

## Fitur

- **Arsip web dan wiki.** Gabungkan HTML tersimpan, halaman SingleFile, dan Markdown menjadi arsip yang saling tertaut. Impor WARC/WACZ, salin situs, atau pilih artikel MediaWiki lewat API.
- **Buku dan kursus.** Buat pustaka PDF dan EPUB yang bisa ditelusuri, atau ubah paket SCORM, IMSCC, dan folder materi menjadi kursus offline.
- **Video dan audio.** Pindai folder lokal, impor tautan dari JSON, CSV, atau TXT, hapus duplikat, lalu beri tag dengan kata kunci atau bantuan AI opsional. Pilih kualitas video atau buat arsip khusus audio.
- **Pemeriksaan arsip.** Periksa integritas ZIM dan hitung checksum SHA-256 sebelum berbagi.
- **Berbagi secara offline.** Bagikan pustaka lewat LAN tepercaya dengan kode QR, atau coba fitur USB/SD eksperimental dengan Smart Sync dan pemecahan berkas untuk FAT32.
- **Mode gelap secara default.** Hub, Luna, dan Lilith masing-masing mengingat pilihan tema Anda di browser ini.
- **Bahasa antarmuka.** Pilih Indonesia, English, Español, 简体中文, atau Русский di Hub, Luna, dan Lilith. Setiap halaman mengingat pilihan sendiri. Sebagian log dan pesan teknis tetap dalam bahasa Inggris.
- **Panel Windows.** Jalankan `ZIM_Maker_Kit.exe`. Pantau CPU, RAM, ruang disk kosong, dan layanan aktif. Pilih **Buka Hub** bila tab sudah ditutup. Tutup tab saja tidak menghentikan server. Klik tombol merah **Hentikan semua & keluar** atau **×**, lalu konfirmasi. Tunggu panel tertutup sebelum mencabut drive. Menjalankan Terra dari panel hanya mengaktifkan akses lokal. Gunakan Hub untuk berbagi lewat LAN.


### Lilith · Kanal YouTube

Tempel alamat kanal atau `@handle`. Mode otomatis mengambil video biasa dan Shorts, atau hanya tab yang disebut di tautan. Bawaan 50 entri per tab, maksimal 100. Naikkan nomor halaman dan gunakan mode tambah untuk menggabungkan hasil tanpa duplikat. Tekan **Batal** untuk menghentikan pengambilan.

Di tahap pembuatan, pilih subtitel WebVTT, metadata tambahan, atau maksimal 100 komentar teratas per video. Semuanya opsional. Komentar mencakup nama publik dan tidak menyertakan balasan. Hasil bergantung pada ketersediaan di YouTube. Pengemasan ulang hanya memakai data tersimpan. Menonaktifkan opsi tidak menghapus cache lokal.

### Luna M6 · Kemas video langsung dari sumber

Untuk menghemat ruang, pilih **Movies & Videos → Option A**, masukkan folder lokal, lalu klik **Scan Movies**. Pilih mode sebelum membuat ZIM.

| Mode | Cara Luna menangani video |
| --- | --- |
| Langsung (`copy_raw`) | Membaca video asli per blok 1 MiB tanpa salinan video di workspace. Semua trek dan metadata asli tetap ada. Pemutaran bergantung pada dukungan codec perangkat. |
| Cerdas (`smart_copy`) | Membaca langsung MP4/M4V H.264 dengan AAC, MP3 atau tanpa audio, serta WebM yang kompatibel. Video lain dapat memerlukan remux atau encoding. |
| Encode | Menyimpan hasil konversi H.264/AAC di workspace agar bisa digunakan lagi saat melanjutkan build. |

Biarkan drive terhubung dan jangan ubah file sampai verifikasi selesai. Jika sumber langsung berubah atau hilang, build berhenti dan ZIM lama tetap tersedia. Setelah berhasil, ZIM dapat diputar tanpa file sumber. Sediakan ruang untuk ZIM baru, poster, subtitle, dan hasil konversi. Unggahan lewat browser masih memerlukan penyimpanan sementara. Jika FFmpeg tidak tersedia atau konversi gagal dan Luna memakai sumber asli, periksa kompatibilitas pemutaran di perangkat tujuan.

Untuk melanjutkan build lokal, gunakan kembali folder, slug arsip dan pengaturan video yang sama. Luna memeriksa ulang sumber dan memakai hasil konversi yang masih sesuai. Tahap penulisan ZIM dimulai dari awal. Video yang sedang dikonversi saat terputus juga diproses dari awal. Unggahan browser mungkin perlu diunggah kembali.

### Opsi dan batas pengarsipan

- Lilith: ambil per halaman, semua (maks. 10.000 per tab), atau hingga tanggal inklusif. Mode tanggal berhenti pada video pertama yang lebih lama. Jika handle gagal, tempel tautan video publik dan aktifkan pencarian kanal dari video.
- Lilith: pilih **YouTube** atau **Multi-site (experimental)** untuk URL media HTTP(S) yang didukung yt-dlp. Dukungan tiap penyedia berbeda. Media live, DRM, dan sumber privat dikecualikan.
- Luna: kedalaman 0 hanya mengambil halaman awal dan asetnya. robots.txt dipakai hanya untuk menemukan sitemap; aturan crawl tidak disaring. Arsipkan situs yang diizinkan saja.
- Lilith: isi target Video dan Shorts di kalkulator halaman. Untuk 125 video dengan batas 50 per tab, ambil halaman 1–3 dengan Append & Dedupe dan pilih 25 dari halaman terakhir.
- Luna: hitung klik dari halaman awal untuk menentukan kedalaman. Sampel hanya memperkirakan HTML. Sampul EPUB dan halaman pertama PDF diproses lokal (PyMuPDF sudah tersedia di Windows, opsional melalui `pip install pymupdf` di sistem lain).
- Lilith menampilkan komentar di bawah pemutar. Cache media online yang sudah masuk ZIM terverifikasi dapat dipertahankan, dibersihkan setelah 30 detik (bisa dibatalkan), atau langsung. File asli lokal dan hasil gagal dipertahankan.
- Pengaturan challenge: **Stop on challenge** (bawaan), **Pause for operator retry**, atau **Auto-solve CAPTCHA via API**. Mode solver mendeteksi tantangan Turnstile / reCAPTCHA / hCaptcha, memecahkannya melalui 2Captcha, CapSolver, YesCaptcha, CapMonster Cloud, UpgradeIn, atau endpoint kustom yang kompatibel 2Captcha, lalu mengirim token kembali dan melanjutkan crawl otomatis dalam batas biaya per tugas. Tidak mengimpor cookie browser. Gunakan WARC/WACZ yang sah untuk konten yang memerlukan sesi browser.
- Crawler HTTP tidak menjalankan JavaScript atau API SPA. Konversi WARC/WACZ belum mendukung replay lengkap, record revisit, redirect, atau respons parsial.

## Mengapa alat ini dibuat

simpelnya bosan saja dan untuk kebutuhan pribadi tidak tau ada yang mau pakai atau fork

ZIM Maker Kit dibuat dengan filosofi sederhana:

1. Klik langsung jalan
2. Simple dan mudah dipakai
3. Disposable
4. Open source

---

## Transparansi AI

Kalau saya perkirakan, sekitar **90% pengerjaan ZIMS** dilakukan oleh AI. **10% sisanya** bagian saya, yaitu debugging dan cek sana-sini buat memastikan fiturnya benar-benar jalan.

Saya pakai AG (Antigravity) lewat NEON dan Hydrogen, juga Opus, Codex, 6.2 Astra, dan 6.3 Astra. Untuk fitur yang AG tidak bisa buat, saya pakai Qwen dan GLM Flash 5.3 versi *abliterated*.

## Modul ZIMS

| Modul | Alamat bawaan | Fungsi |
| --- | --- | --- |
| **Hub** | `http://127.0.0.1:8780` | Panel kontrol: jalankan/hentikan semua studio, lihat log, periksa integritas ZIM, dan bangun paket USB/SD *Sneakernet* (**eksperimental**). |
| **Luna** | `http://127.0.0.1:8789` | Studio web & dokumen: gabung HTML tersimpan, arsip situs (WARC/WACZ), MediaWiki, kursus/dokumentasi, serta **pustaka PDF & EPUB** dengan 4 tampilan offline (*Kindle*, *Open Library*, *Project Gutenberg*, *Minimal*). |
| **Lilith** | `http://127.0.0.1:8788` | Studio video/audio: media lokal dan sumber online yang didukung → ZIM. Termasuk *userscript* Tampermonkey untuk mengumpulkan tautan YouTube. |
| **Terra** | `http://127.0.0.1:8443` | Server baca Kiwix lokal, dengan opsi berbagi lewat LAN + kode QR. |

Semua studio terbuka di **browser bawaan** Anda. Lilith dan Luna punya tombol **⏹ Stop Preview** untuk melepas kunci file `.zim` di Windows.

kenapa nama Lilith,luna dan terra ? well Lilith iblis adalah sucubus,iblis kadang raja iblis juga, iblis punya segala pengetahuan terlalan so...

luna ya bulan, itu saja

terra bumi kita.

---

## Kebutuhan sistem

- **Windows 10/11 x64** (paket portabel sudah termasuk Python, FFmpeg, yt-dlp, Kiwix Tools)
- RAM 4 GB atau lebih disarankan; ruang disk cukup untuk ZIM lama **dan** ZIM pengganti saat membangun ulang
- Koneksi internet hanya diperlukan saat mengumpulkan konten dari web

### Dependensi (jika menjalankan dari source)

| Komponen | Versi / Keterangan |
| --- | --- |
| Python | 3.10 atau lebih baru |
| `libzim` | `>=4.0,<5` |
| `lxml` | `>=5,<7` |
| `Pillow` | `>=10` |
| `cryptography` | `>=43` |
| `psutil` | `>=7,<8` |
| `pypdf` | `>=5` (alternatif Windows: `pymupdf`) |
| `yt-dlp` | versi terbaru (sering perlu diperbarui) |
| FFmpeg | konversi/remux audio-video (Lilith) |
| Kiwix Tools | `kiwix-serve`, `kiwix-manage` (Terra & verifikasi) |

**Apakah perlu Visual Studio / compiler C++?** Tidak untuk pengguna Windows x64 biasa. Semua paket Python di atas menyediakan *wheel* siap pakai, dan peluncur `.exe` dikompilasi dengan `csc.exe` bawaan Windows (.NET Framework 4). Compiler C++ hanya dibutuhkan bila Anda mengompilasi `libzim` dari source di platform yang tidak didukung wheel.

---

## Instalasi dan cara menjalankan

### A. Windows x64 portabel

Unduh paket Windows dari [GitHub Releases](https://github.com/tukangcode/ZIMS/releases/tag/v2.3.3-beta.1). Tutup semua instance ZIMS lama sebelum menjalankan versi baru. Ekstrak semua isinya ke folder yang bisa ditulis, lalu klik dua kali `ZIM_Maker_Kit.exe`. Biarkan folder `bin` dan `runtime` di samping EXE. Di Hub, pilih **Start**, lalu **Open UI**. Klik **Hentikan semua & keluar** sebelum mencabut USB.

Log peluncur ada di `logs\hub_launch.log`.

### B. Dari source (Windows)

ZIP kode sumber GitHub tidak menyertakan runtime portabel dan program pendukung. Jika ZIP sudah diekstrak, buka PowerShell di folder yang berisi `zmk_main.py` dan mulai dari langkah pembuatan virtual environment.

```powershell
git clone https://github.com/tukangcode/ZIMS.git
cd ZIMS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Letakkan `ffmpeg.exe`, `yt-dlp.exe`, `kiwix-serve.exe`, dan `kiwix-manage.exe` di folder `bin\` (atau pastikan ada di `PATH`), lalu:

```powershell
.\.venv\Scripts\python.exe -B -X utf8 zmk_main.py hub
```

Opsional — bangun peluncur `ZIM_Maker_Kit.exe` sendiri (tanpa instalasi tambahan):

```bat
build-exe.bat
```

### C. Linux (eksperimental)

Unduh ZIP Linux dari [GitHub Releases](https://github.com/tukangcode/ZIMS/releases/tag/v2.3.3-beta.1). Ekstrak ZIP Linux, lalu buka terminal di folder hasil ekstraksi. Instalasi awal memerlukan internet. Contoh untuk Debian 13 x86-64

```bash
sudo apt install python3 python3-venv ffmpeg kiwix-tools
sh run-linux.sh
```

Lihat port sebenarnya di output terminal.

### D. Userscript YouTube

Ini userscript buat harvest link ytb video,channel,short gampang, ya tau saj cara pakainya kan ?

Pasang Tampermonkey, lalu impor `Userscript/lilith_harvester.user.js`. Skrip menyisipkan tombol **+ Add Video** / **+ Add Playlist** di bawah judul video (Home, Search, Channel, Watch, Shorts, Playlist). Untuk playlist, Anda ditanya: ambil **semua video** atau **video pertama saja**. Panduan: [`Userscript/Guide.md`](Userscript/Guide.md).

---

## Menjalankan pengujian

ndak yakin fungsinya apa selain health test

Di paket portabel Windows, ganti `python` dengan `runtime\python.exe`.

Untuk kode sumber di Windows, gunakan `.\.venv\Scripts\python.exe` sebagai pengganti `python`. Tes impor memerlukan FFmpeg. Kedua tes layanan memerlukan Kiwix Tools.

```bash
python -B -X utf8 tests/test_kit.py
python -B -X utf8 tests/routes.py
python -B -X utf8 tests/imports.py
python -B -X utf8 tests/listeners.py
python -B -X utf8 tests/services.py
```

---

## ⚠️ Fitur eksperimental: USB Sneakernet

ini juga seharusnya build ZIMBOX.img tapi ya maalah jadi beginian, ZIMBOX OS menyusul.

Pembangun USB/SD *Sneakernet* di Hub **masih eksperimental**. Baru diuji pada **satu flashdisk 16 GB FAT32** (arsip kecil, pembuatan `START_HERE.html`, verifikasi SHA-256, *Smart Sync*, dan pemecahan file FAT32 sintetis). Pemecahan file multi-GB dan sistem berkas/perangkat lain **belum** diuji.

- Gunakan folder baru yang kosong atau drive yang sudah dicadangkan.
- Jangan cabut perangkat saat penyalinan berlangsung.
- Jalankan **Cek Integritas ZIM** sebelum membagikan hasilnya.

---

## Sponsor dan apresiasi

<table>
  <tr>
    <td align="center" width="220">
      <img src="assets/nbgate.jpg" alt="NbGate.com 星门" width="140"><br>
      <b>NbGate.com 星门</b><br>
      <sub>Sponsor</sub>
    </td>
    <td align="center" width="220">
      <img src="assets/ascend.jpg" alt="Ascend" width="140"><br>
      <b>Ascend &amp; kawan-kawan</b><br>
      <sub>Keseruan, bantuan debugging, dan tips AI</sub>
    </td>
  </tr>
</table>

---

## Lisensi dan penafian hukum

1. **Lisensi.** Kode proyek ini dirilis di bawah **GNU General Public License v3.0 atau yang lebih baru (GPL-3.0-or-later)**; lihat folder `LICENSES/`. Perangkat lunak pihak ketiga (FFmpeg, yt-dlp, Kiwix Tools, pustaka Python) tetap tunduk pada lisensinya masing-masing.
2. **TANPA JAMINAN.** PERANGKAT LUNAK INI DISEDIAKAN **"APA ADANYA" (AS IS)**, TANPA JAMINAN APA PUN, BAIK TERSURAT MAUPUN TERSIRAT, TERMASUK NAMUN TIDAK TERBATAS PADA JAMINAN KELAYAKAN UNTUK DIPERDAGANGKAN, KESESUAIAN UNTUK TUJUAN TERTENTU, DAN BEBAS DARI PELANGGARAN HAK. DALAM KEADAAN APA PUN PARA PENULIS, KONTRIBUTOR, ATAU SPONSOR TIDAK BERTANGGUNG JAWAB ATAS KLAIM, KERUSAKAN, KEHILANGAN DATA, ATAU KEWAJIBAN LAIN YANG TIMBUL DARI PENGGUNAAN PERANGKAT LUNAK INI.
3. **Tanggung jawab pengguna.** Anda **sepenuhnya bertanggung jawab** atas cara Anda memakai perangkat lunak ini dan atas konten yang Anda unduh, arsipkan, konversi, atau distribusikan. Patuhi hukum hak cipta, hukum pelindungan data/privasi, hak kekayaan intelektual, ketentuan layanan situs, serta peraturan di yurisdiksi Anda. Jangan mendistribusikan materi berhak cipta tanpa izin yang sah.
4. **Tidak berafiliasi.** Proyek ini adalah alat komunitas independen dan **tidak** berafiliasi, didukung, atau disponsori oleh Kiwix, openZIM, Google, YouTube, Amazon/Kindle, Open Library/Internet Archive, Project Gutenberg, maupun lembaga pemerintah atau pemegang merek lain yang disebut semata-mata untuk keperluan deskriptif atau kompatibilitas. Seluruh merek dagang adalah milik pemiliknya masing-masing.
5. **Keamanan jaringan.** Antarmuka web lokal pada `127.0.0.1` tidak memakai login secara bawaan. **Jangan** membukanya langsung ke internet publik tanpa autentikasi dan HTTPS. Mode LAN Terra menyajikan semua buku di pustaka **tanpa kata sandi**; gunakan hanya di jaringan tepercaya.
6. **Bukan nasihat hukum.** Dokumen ini mencerminkan pandangan pengembang tentang akses terbuka dan pelestarian digital, bukan nasihat hukum. Jika ragu apakah suatu penggunaan diperbolehkan di negara Anda, konsultasikan dengan pengacara yang berkualifikasi.

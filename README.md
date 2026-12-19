# ZIMS — ZIM Maker Studio

Paket portabel dan peluncur menggunakan nama **ZIM Maker Kit**.

**Bahasa Indonesia** · [English](README.en.md)

Toolkit portabel untuk membuat, memeriksa, membaca, dan membagikan arsip pengetahuan offline berformat **ZIM** (dibaca dengan [Kiwix](https://kiwix.org/)) — dari situs web, buku PDF/EPUB, video, audio, dan wiki.

> Status: **v2.1** · Lisensi: **GPL-3.0-or-later** · Platform utama: **Windows x64** · Linux: **belum diuji**

---

## Mengapa alat ini dibuat

**Pengetahuan adalah hak asasi manusia.** Hak atas pendidikan dan akses informasi tidak boleh bergantung pada koneksi internet yang stabil, langganan berbayar, akun platform, atau kebijakan satu perusahaan.

Saat ini sebagian besar pengetahuan internet disimpan di server segelintir korporasi dan lembaga besar. Konten bisa hilang, dipindah ke balik paywall, diblokir per wilayah, atau dibatasi lewat *rate limit* kapan saja. Orang biasa — pelajar, guru, relawan, komunitas desa, perpustakaan kecil — sering kali tidak punya cara praktis untuk menyimpannya sendiri.

ZIM Maker Kit dibuat dengan filosofi sederhana:

1. **Membuat arsip ZIM harus cepat dan mudah**, tanpa harus menggabungkan lima alat baris perintah.
2. **Mengumpulkan (scraping) konten harus bisa dilakukan oleh siapa saja**, dengan pengaturan yang transparan dan bisa dikontrol pengguna.
3. **Pengetahuan yang sudah Anda simpan harus tetap milik Anda** — di disk, flashdisk, atau jaringan lokal Anda sendiri, bisa dibaca selamanya tanpa internet.
4. **Tanpa telemetri, tanpa login wajib, tanpa cloud.**

---

## Isi paket

| Modul | Alamat bawaan | Fungsi |
| --- | --- | --- |
| **Hub** | `http://127.0.0.1:8780` | Panel kontrol: jalankan/hentikan semua studio, lihat log, periksa integritas ZIM, dan bangun paket USB/SD *Sneakernet* (**eksperimental**). |
| **Luna** | `http://127.0.0.1:8789` | Studio web & dokumen: gabung HTML tersimpan, arsip situs (WARC/WACZ), MediaWiki, kursus/dokumentasi, serta **pustaka PDF & EPUB** dengan 4 tampilan offline (*Kindle*, *Open Library*, *Project Gutenberg*, *Minimal*). |
| **Lilith** | `http://127.0.0.1:8788` | Studio video/audio: media lokal dan sumber online yang didukung → ZIM. Termasuk *userscript* Tampermonkey untuk mengumpulkan tautan YouTube. |
| **Terra** | `http://127.0.0.1:8443` | Server baca Kiwix lokal, dengan opsi berbagi lewat LAN + kode QR. |

Semua studio terbuka di **browser bawaan** Anda. Lilith dan Luna punya tombol **⏹ Stop Preview** untuk melepas kunci file `.zim` di Windows.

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

### A. Paket portabel Windows (paling mudah)

1. Ekstrak seluruh ZIP ke folder baru yang **dapat ditulis** (jangan menjalankan langsung dari dalam ZIP).
2. Klik dua kali **`ZIM_Maker_Kit.exe`** (tanpa jendela CMD) atau **`Launch_ZIM_Maker_Kit.bat`**.
3. Di Hub, klik **Start** pada studio yang diinginkan, lalu **Open UI**.
4. Klik **■ Quit All** sebelum mencabut flashdisk atau menutup aplikasi.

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

### C. Linux (belum diuji)

> **Catatan jujur:** skrip Linux belum diuji di mesin Linux sungguhan oleh pengembang. Laporan masalah dan *pull request* sangat diterima.

```bash
sudo apt install python3 python3-venv ffmpeg kiwix-tools
sh setup-linux.sh
sh start-linux.sh
```

Lihat port sebenarnya di output terminal.

### D. Userscript YouTube (opsional, untuk Lilith)

Pasang Tampermonkey, lalu impor `Userscript/lilith_harvester.user.js`. Skrip menyisipkan tombol **+ Add Video** / **+ Add Playlist** di bawah judul video (Home, Search, Channel, Watch, Shorts, Playlist). Untuk playlist, Anda ditanya: ambil **semua video** atau **video pertama saja**. Panduan: [`Userscript/Guide.md`](Userscript/Guide.md).

---

## Menjalankan pengujian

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

Pembangun USB/SD *Sneakernet* di Hub **masih eksperimental**. Baru diuji pada **satu flashdisk 16 GB FAT32** (arsip kecil, pembuatan `START_HERE.html`, verifikasi SHA-256, *Smart Sync*, dan pemecahan file FAT32 sintetis). Pemecahan file multi-GB dan sistem berkas/perangkat lain **belum** diuji.

- Gunakan folder baru yang kosong atau drive yang sudah dicadangkan.
- Jangan cabut perangkat saat penyalinan berlangsung.
- Jalankan **Cek Integritas ZIM** sebelum membagikan hasilnya.

---

## Sebelum Anda mempublikasikan atau mem-fork

- Jangan commit `*_config.json`, cookie, kunci API, sertifikat TLS, `logs/`, `workspace/`, `out/`, atau berkas `.zim`/`.mp4` pribadi (sudah tercakup di `.gitignore`).
- `hub/family.png` adalah ilustrasi anime maskot proyek; ganti jika Anda mem-fork dengan identitas sendiri.

---

## Ucapan terima kasih

- Para pengembang asli dan kontributor alat-alat yang menjadi fondasi proyek ini.
- **[Kiwix](https://kiwix.org/)** dan **[openZIM / libzim](https://openzim.org/)** yang membuat pengetahuan offline terbuka menjadi praktis.
- **FFmpeg**, **yt-dlp**, **lxml**, **Pillow**, **PyMuPDF / pypdf**, dan ekosistem Python open source.

### Sponsor dan apresiasi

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

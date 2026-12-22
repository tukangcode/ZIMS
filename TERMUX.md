# ZIMS Termux 2.0

**Eksperimental · Android ARM64 · Python 3.14.** Jalankan CLI dan menu ZIMS langsung di Termux tanpa root. ZIMS bisa membuat arsip baru dan memeriksa arsip yang sudah ada. Kiwix Android bisa dipakai untuk membacanya.

## Instalasi

Gunakan [Termux](https://github.com/termux/termux-app#installation) yang masih didukung. Simpan kode di folder pribadi Termux agar Python bisa menjalankan program dan membuat virtual environment. Siapkan internet dan ruang kosong untuk paket runtime, file sementara, serta hasil arsip.

Perbarui semua paket Termux sebelum memasang Git. `pkg update` hanya memperbarui daftar paket. [Termux tidak mendukung pembaruan sebagian](https://github.com/termux/termux-packages/wiki/Termux-execution-environment). Tinjau perubahan yang ditawarkan saat menjalankan `pkg upgrade`.

```sh
pkg update && pkg upgrade && pkg install openssl git && git --version
```

Setelah muncul `git version ...`, jalankan blok berikut. Tanda `&&` menghentikan rangkaian perintah jika salah satu langkah gagal.

```sh
cd "$HOME" &&
git clone --depth 1 -b feature/termux-2.0 https://github.com/tukangcode/ZIMS.git ZIMS-Termux &&
cd ZIMS-Termux &&
bash install-termux.sh --full &&
zims
```

- Untuk buku, HTML, situs web dan WARC saja, jalankan `bash install-termux.sh` tanpa `--full`. Tambahkan `--full` untuk memasang FFmpeg dan server lokal berbasis libkiwix. Installer bisa dijalankan lagi di folder yang sama.
- Installer memeriksa checksum dan memasang modul Python ARM64 siap pakai. Tidak perlu memasang compiler. Biarkan Termux tetap terbuka sampai muncul hasil verifikasi arsip contoh. Waktu dan ruang yang dibutuhkan bergantung pada HP dan paket yang sudah terpasang.
- Installer memasang paket Termux, membuat `.venv-termux`, lalu membuat launcher `$PREFIX/bin/zims` bila nama itu masih tersedia. Kalau sudah ada perintah lain bernama `zims`, jalankan `bash zims` dari folder repo.
- Jalankan `zims doctor`. Pastikan baris `libzim.writer` menunjukkan `OK`. Alat eksternal yang belum terpasang hanya memengaruhi fitur terkait.

## Pindah dari versi lama

Jika folder repo sudah ada, gunakan checkout yang sama agar launcher lama tetap mengarah ke folder yang benar. Simpan perubahan lokal terlebih dahulu. Perintah berikut ditujukan untuk perpindahan pertama.

```sh
cd "$HOME/ZIMS-Termux" &&
git fetch --depth 1 origin feature/termux-2.0 &&
git switch -c feature/termux-2.0 FETCH_HEAD &&
bash install-termux.sh --full &&
zims doctor
```

Installer tidak menghapus compiler atau cache lama. Paket Termux dipakai bersama aplikasi lain. Tinjau paket yang terpasang dan simulasi perubahan sebelum mempertimbangkan penghapusan.

```sh
du -sh "$PREFIX" .venv-termux
apt -s remove clang llvm
```

## Ruang penyimpanan

Binding libzim dan pembaca Kiwix di dalam repo berukuran sekitar 640 KB. Installer juga menyertakan CFFI dan pycparser untuk dependensi python-cryptography. Python, libzim C++, pustaka gambar, dan paket runtime lainnya tetap diperlukan. Hindari `--full` bila tidak perlu FFmpeg dan server Kiwix. Sisakan ruang untuk file sementara dan hasil arsip.

## Coba tanpa izin penyimpanan

```sh
mkdir -p "$HOME/Contoh-ZIMS"
echo "Buku pertamaku di Termux" > "$HOME/Contoh-ZIMS/buku.txt"
zims build books "$HOME/Contoh-ZIMS" -o "$HOME/Contoh.zim"
zims verify "$HOME/Contoh.zim"
zims open "$HOME/Contoh.zim"
```

Di pemilih aplikasi Android, pilih Kiwix. Jika aplikasi tidak muncul, instal Kiwix Android atau buka arsip dari Downloads melalui Kiwix.

## Menu dan file Android

Ketik `zims`, lalu pilih angka. Gunakan panah dan Enter untuk memilih, Space untuk menandai item, Tab untuk melengkapi path, Esc untuk kembali dan Q untuk keluar. Tekan **1** untuk buku, **3** untuk media atau **9** untuk membuka ZIM di aplikasi Android. Pilih **Show full command** bila perintah terlalu panjang di layar.

Tekan **8 → 1 → Continue** atau jalankan `zims setup storage` untuk mengatur akses Downloads. Berikan izin saat Android meminta, lalu pilih **Refresh** jika perlu. Bila akses ditolak, cek izin Termux di pengaturan aplikasi Android. Jangan simpan file pribadi langsung di folder pintasan `~/storage`. Gunakan HOME atau subfolder Downloads. Menu **8** juga menyediakan pemeriksaan dependensi dan instalasi basic atau full dengan konfirmasi. Pintasan **Downloads** dan **Shared storage** muncul jika folder Downloads dapat diakses. Pilih subfolder khusus agar file pribadi lain tidak ikut diarsipkan.

Misalnya, taruh buku di folder `Download/Buku`, lalu jalankan perintah berikut di Termux.

```sh
zims build books "$HOME/storage/downloads/Buku" -o "$HOME/storage/downloads/Buku.zim"
zims open "$HOME/storage/downloads/Buku.zim"
```

File lama dipertahankan kecuali kamu mengonfirmasi penggantian atau memberi opsi `--force`. File sementara dibuat di volume tujuan. Untuk folder yang membatasi akses tulis, buat arsip di `$HOME` lalu salin hasilnya ke Downloads.

## Pilih video atau halaman sebelum membuat ZIM

- **3 → Video / audio** menerima folder lokal, URL video, playlist, atau @channel. Untuk sumber daring, buka **Fetch settings** dan pilih tab, halaman, jumlah per halaman atau channel dari tautan video. Tekan **Apply**. Atur kualitas dan subtitle bila perlu. Tab **both** memakai batas per tab.
- **2 → Website** menerima URL awal. Atur **Limits** untuk membatasi jumlah halaman dan kedalaman. Pratinjau membaca HTML tanpa mengambil gambar atau membuat arsip.
- Gunakan **Fetch / select**. Semua hasil ditandai sejak awal. Tekan A untuk mengosongkan atau memilih semua. Tekan Space untuk mengubah pilihan dan Enter untuk menyimpan. Pilih **Build and verify** untuk memulai. Perubahan batas atau pengaturan fetch menghapus pilihan sebelumnya. Saat build, media dicari ulang berdasarkan ID. Untuk web, hanya halaman pilihan dan asetnya yang diarsipkan. Jika URL berubah karena redirect, periksa kembali daftar.

```sh
zims list media @CHANNEL --tab videos --page 1 --limit 5
zims build media @CHANNEL --tab videos --limit 5 --pick VIDEO_ID --quality 360p --subs
zims list web https://example.org/ --depth 1 --max-pages 5
zims build web https://example.org/ --pick https://example.org/
```

## RAM dan tugas latar belakang

**Low RAM** aktif secara default di Termux. ZIMS menggunakan satu worker untuk menulis arsip, membatasi thread encoding video ke satu, dan melewati thumbnail buku. Indeks teks tetap aktif. Gunakan `--no-low-memory` untuk kembali ke pengaturan desktop. Mode ini tidak menjamin batas penggunaan RAM. Mulai dengan sedikit file atau satu halaman.

```sh
zims build web https://example.org/ --max-pages 1 --depth 0 -o contoh-web.zim
zims build media "$HOME/storage/downloads/Rekaman" --audio-only --background -o rekaman.zim
```

Tekan **0** untuk melihat pekerjaan ZIMS, lalu pilih satu pekerjaan dan gunakan **Refresh** untuk melihat status terbaru. CLI menyediakan `zims jobs` dan `zims jobs ID --tail 20`. Log lama tanpa status tampil sebagai **Log only**. **Unknown** berarti status proses tidak dapat dibaca. Mode **Background** menampilkan PID dan lokasi log di `~/.local/state/zims/`. Periksa log sampai muncul `Built and verified`. Gunakan `tail -f` dengan path log untuk mengikuti progres. Pesan awal hanya menandakan proses sudah dimulai. Android dapat menghentikan proses saat aplikasi ditutup paksa atau baterai lemah. Tidak ada mekanisme lanjut otomatis. Log bisa memuat nama file dan URL, jadi periksa sebelum membagikannya.

Untuk melayani koleksi lokal dengan Terra, gunakan `zims serve FOLDER` lalu buka alamat yang tercetak. Terra menggunakan pustaka libkiwix di Termux dan hanya memuat arsip dalam folder yang dipilih. Tekan Ctrl+C dan jalankan kembali server setelah menambah atau menghapus arsip. Opsi `--lan` membuka akses tanpa kata sandi ke jaringan. Pakai hanya di jaringan tepercaya.

## Jika instalasi gagal

### Git gagal dijalankan karena `libcrypto.so.4`

Jika muncul `CANNOT LINK EXECUTABLE "git"`, Git belum bisa mengunduh repo. Pesan tentang folder, installer, atau perintah `zims` yang hilang bisa ikut muncul. Jalankan blok pembaruan paket di atas. Jika `pkg` ikut gagal dijalankan atau Git tetap gagal memuat OpenSSL, coba lewat APT.

```sh
apt update && apt full-upgrade &&
apt install --reinstall openssl git &&
git --version
```

Setelah versi Git tampil, ulangi blok unduhan dari `cd "$HOME"`. Jangan mengganti `libcrypto.so.4` dengan symlink ke versi lama. Jika masih gagal, simpan pesan kesalahan pertama dan hasil `apt policy openssl git` untuk diagnosis.

### Kendala lain

- Jalankan `uname -m` untuk memeriksa arsitektur. Target pengujian adalah `aarch64`. Perangkat 32-bit belum diuji.
- Jika paket berubah setelah memperbarui Python atau libzim, jalankan ulang installer dari folder repo. Hindari mengganti modul hasil kompilasi dengan wheel Android dari PyPI.
- Jika checksum gagal, periksa checkout Git. Jangan lewati verifikasi. Jika versi Python atau ABI berubah, gunakan bundle yang sesuai. Modul ini membutuhkan `libpython3.14.so` meskipun nama file memuat `abi3`.
- [Workflow build](.github/workflows/termux-prebuilt.yml) mengompilasi binding [python-libzim 4.1.0](https://github.com/openzim/python-libzim/tree/4.1.0) dengan `USE_SYSTEM_LIBZIM=1` serta [pembaca Kiwix](packaging/termux/reader.cpp). [Build awal](https://github.com/tukangcode/ZIMS/actions/runs/51002956351) memakai libzim 9.9.1 dan libkiwix 15.0.0. [Build CFFI](https://github.com/tukangcode/ZIMS/actions/runs/51003572513) menyertakan cffi 2.1.1 dan pycparser 3.12. Untuk pembaruan, verifikasi artifact, ganti seluruh bundle beserta SHA256SUMS di `packaging/termux/arm64`, sesuaikan pemeriksaan versi Python bila perlu, lalu uji di container bersih. Workflow build tidak otomatis mengubah repo.
- Pengujian otomatis memakai [container Termux ARM64](https://github.com/termux/termux-docker). Pemilih aplikasi Kiwix, izin penyimpanan, dan ketahanan proses latar belakang perlu diuji di HP fisik.

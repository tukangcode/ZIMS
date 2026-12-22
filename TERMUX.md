# ZIMS di Termux

**Eksperimental · Android ARM64.** Jalankan CLI dan menu ZIMS langsung di Termux tanpa root. ZIMS bisa membuat arsip baru dan memeriksa arsip yang sudah ada. Kiwix Android bisa dipakai untuk membacanya.

## Instalasi

Gunakan [Termux](https://github.com/termux/termux-app#installation) yang masih didukung. Simpan kode di folder pribadi Termux agar Python bisa menjalankan program dan membuat virtual environment. Siapkan internet dan ruang kosong untuk compiler, file sementara, serta hasil arsip.

Perbarui semua paket Termux sebelum memasang Git. `pkg update` hanya memperbarui daftar paket. [Termux tidak mendukung pembaruan sebagian](https://github.com/termux/termux-packages/wiki/Termux-execution-environment). Tinjau perubahan yang ditawarkan saat menjalankan `pkg upgrade`.

```sh
pkg update && pkg upgrade && pkg install openssl git && git --version
```

Setelah muncul `git version ...`, jalankan blok berikut. Tanda `&&` menghentikan rangkaian perintah jika salah satu langkah gagal.

```sh
cd "$HOME" &&
git clone --depth 1 -b feature/termux https://github.com/tukangcode/ZIMS.git ZIMS-Termux &&
cd ZIMS-Termux &&
bash install-termux.sh --full &&
zims
```

- Untuk buku, HTML, situs web dan WARC saja, jalankan `bash install-termux.sh` tanpa `--full`. Tambahkan `--full` untuk memasang FFmpeg dan server lokal berbasis libkiwix. Installer bisa dijalankan lagi di folder yang sama.
- Instalasi pertama mengompilasi modul Python. Biarkan Termux tetap terbuka sampai muncul hasil verifikasi arsip contoh. Waktu dan ruang yang dibutuhkan bergantung pada HP dan paket yang sudah terpasang.
- Installer memasang paket Termux, membuat `.venv-termux`, lalu membuat launcher `$PREFIX/bin/zims` bila nama itu masih tersedia. Kalau sudah ada perintah lain bernama `zims`, jalankan `bash zims` dari folder repo.
- Jalankan `zims doctor`. Pastikan baris `libzim.writer` menunjukkan `OK`. Alat eksternal yang belum terpasang hanya memengaruhi fitur terkait.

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

Untuk memakai file di penyimpanan bersama, jalankan `termux-setup-storage` di Termux dan berikan izin yang diminta Android. Buka lagi `zims`. Pintasan **Downloads** dan **Shared storage** muncul jika folder Downloads dapat diakses. Pilih subfolder khusus agar file pribadi lain tidak ikut diarsipkan.

Misalnya, taruh buku di folder `Download/Buku`, lalu jalankan perintah berikut di Termux.

```sh
zims build books "$HOME/storage/downloads/Buku" -o "$HOME/storage/downloads/Buku.zim"
zims open "$HOME/storage/downloads/Buku.zim"
```

File lama dipertahankan kecuali kamu mengonfirmasi penggantian atau memberi opsi `--force`. File sementara dibuat di volume tujuan. Untuk folder yang membatasi akses tulis, buat arsip di `$HOME` lalu salin hasilnya ke Downloads.

## RAM dan tugas latar belakang

**Low RAM** aktif secara default di Termux. ZIMS menggunakan satu worker untuk menulis arsip, membatasi thread encoding video ke satu, dan melewati thumbnail buku. Indeks teks tetap aktif. Gunakan `--no-low-memory` untuk kembali ke pengaturan desktop. Mode ini tidak menjamin batas penggunaan RAM. Mulai dengan sedikit file atau satu halaman.

```sh
zims build web https://example.org/ --max-pages 1 --depth 0 -o contoh-web.zim
zims build media "$HOME/storage/downloads/Rekaman" --audio-only --background -o rekaman.zim
```

Mode **Background** menampilkan PID dan lokasi log di `~/.local/state/zims/`. Periksa log sampai muncul `Built and verified`. Gunakan `tail -f` dengan path log untuk mengikuti progres. Pesan awal hanya menandakan proses sudah dimulai. Android dapat menghentikan proses saat aplikasi ditutup paksa atau baterai lemah. Tidak ada mekanisme lanjut otomatis. Log bisa memuat nama file dan URL, jadi periksa sebelum membagikannya.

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
- [Wheel Android resmi](https://github.com/openzim/python-libzim#installation) versi 4.1.0 hanya menyediakan pembaca. Installer mengompilasi binding Python dengan `USE_SYSTEM_LIBZIM=1` terhadap [pustaka C++ Termux](https://github.com/termux/termux-packages/blob/master/packages/libzim/build.sh). Setelah itu installer membuat dan memverifikasi ZIM kecil untuk menguji fungsi tulis.
- Bila kompilasi native gagal, alternatifnya adalah [Ubuntu melalui PRoot-Distro](https://github.com/termux/proot-distro#quick-start). Pasang Git, python3-venv dan ca-certificates di Ubuntu. Gunakan checkout terpisah di HOME Ubuntu dan ikuti [langkah Linux](TERMINAL.md#first-run).
- Pengujian otomatis memakai [container Termux ARM64](https://github.com/termux/termux-docker). Pemilih aplikasi Kiwix, izin penyimpanan, dan ketahanan proses latar belakang perlu diuji di HP fisik.

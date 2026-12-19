# YouTube Harvester Guide (Tampermonkey Userscript)

File script: **`Userscript\lilith_harvester.user.js`** (v1.2.2)

Userscript ini menyuntikkan tombol **+ Add Video / + Playlist** langsung di halaman YouTube (video, Shorts, dan playlist) serta thumbnail kartu video/playlist, mengecek duplikat secara otomatis, lalu mengekspornya ke `.json` atau `.csv` untuk diimpor ke **Lilith Studio**.

---

## 1. Instalasi (2 Menit)

1. Pasang ekstensi **Tampermonkey** di browser Anda (Chrome, Edge, Brave, atau Firefox).
2. Buka Dashboard Tampermonkey -> tab **Utilities** -> *Import from file* (atau buat script baru -> hapus isi bawaan -> paste isi `lilith_harvester.user.js`).
3. Simpan (`Ctrl + S`) dan pastikan status script **Enabled**.

---

## 2. Cara Memanen Link Video di YouTube

1. Buka halaman YouTube (Beranda, Search, Channel, Video, Shorts, atau Playlist).
2. Di pojok layar akan muncul panel melayang **Lilith Box** yang dapat disembunyikan (*Show / Hide*, shortcut `Alt+L`).
3. **Tombol Add Video / Playlist Langsung di Halaman:**
   - **Halaman Video (`/watch`):** tombol **`+ Add Video`** muncul di sebelah tombol aksi video (klik lagi untuk menghapus). Jika video berada di dalam playlist (`&list=...`), muncul juga tombol **`+ Playlist`** di sebelahnya.
   - **Halaman Shorts (`/shorts`):** tombol bulat **`+` / `Add`** muncul di rail kanan Shorts aktif (otomatis mengikuti Shorts yang sedang ditonton).
   - **Halaman Playlist (`/playlist`) & Kartu Playlist:** tombol **`+ Add Playlist`** muncul di header playlist dan thumbnail kartu playlist. Saat diklik, akan muncul pilihan:
     - **Parse Semua di List (N video)** — ambil semua video dari playlist sekaligus.
     - **Video Pertama Saja** — ambil hanya video pertama di daftar.
     - Opsional: centang **Tag** untuk memberi tag otomatis nama playlist.
   - **Kartu Video / Short / Playlist di Home, Search, Channel:** tombol **`+ Add Video`** / **`+ Add Playlist`** selalu tampil **di bawah judul video** (tidak menutupi thumbnail, aman dari preview hover & IDM).
   - **Opsional (default mati):** *Auto-grab on Right-Click* tetap tersedia di menu `⚙` jika Anda ingin mengaktifkannya kembali.
4. **Filter & Anti-Duplikat:**
   - Gunakan kotak pencarian di panel untuk menyaring link yang sudah dikumpulkan.
   - Duplikat URL YouTube otomatis terdeteksi & dihindari.
5. **Ekspor ke Lilith:**
   - Klik **Export JSON** atau **Export CSV**, lalu buka **Lilith Studio (`http://127.0.0.1:8788`)** -> **Import URL** -> unggah file tersebut untuk memulai proses pengemasan ke `.zim`.

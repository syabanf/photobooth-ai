# we-dusun-bambu-photobooth

- Kategori: clients
- Port host: 4014
- Domain: photobooth.reddie.id
- Repo/git: https://github.com/syabanf/photobooth-ai (branch `main`)
- Volume: ./design (situs statis, read-only), we-dusun-bambu-photobooth-data (cache nginx)
- Database: -
- Backup: /mnt/hdd1/backup/we-dusun-bambu-photobooth (jadwal: belum diatur)
- Pemilik: -
- Dibuat: dibuat otomatis oleh project-new

## Jalankan
    cd /mnt/hdd1/project/clients/we-dusun-bambu-photobooth && project-up

## Stop
    cd /mnt/hdd1/project/clients/we-dusun-bambu-photobooth && docker compose down

## Catatan
- Data aplikasi di ./data atau named volume `we-dusun-bambu-photobooth-*`
- Domain didaftarkan di cloudflared + baris baru di PORTS.md

## Alur dan kamera
- Alur: kamera antrean memotret otomatis -> pengunjung memilih fotonya -> hasil di tiap area Dusun Bambu -> bayar -> cetak.
- Layar "Foto kalian" memakai kamera browser (wajib HTTPS) dan memotret tiap 4 detik bila ada orang di bingkai.
- Pemisahan orang memakai MediaPipe Selfie Segmenter, tersimpan lokal di `design/vendor/mediapipe/` (versi di berkas `VERSION`).
- Foto area ada di `design/img/` (1200x800). Daftar area dan penyesuaian warnanya ada di konstanta `AREAS` dalam `design/index.html`.
- Penyatuan foto (`doCompose` di `design/index.html`) berjalan di browser tanpa layanan luar: blur latar, samakan terang dan rona orang dengan latar, bayangan lembut, cahaya latar di tepi, lalu grade + vignette + grain. Ini bukan AI generatif; pencahayaan ulang dan bayangan nyata butuh backend dan layanan AI gambar.
- Foto orang di `design/img/demo/` hanya contoh untuk mode demo dan belum berlisensi. Ganti sebelum dipakai publik.
- Latar thumbnail antrean (`design/img/antrean.jpg`) dibuat seragam karena sudut kamera tetap.
- Tanpa izin kamera, halaman jatuh ke mode demo dengan ilustrasi.

## Backend AI (OpenAI)
- Service `api` (`api/server.py`, Python pustaka standar, tanpa build) melayani `/api/health` dan `/api/blend` di belakang nginx.
- Isi `OPENAI_API_KEY` di `.env`, lalu jalankan `/mnt/hdd2/deploy/clients/we-dusun-bambu-photobooth/deploy.sh`. Tanpa kunci, halaman memakai penyatuan lokal.
- Model, mutu, ukuran, dan batas harian diatur di `.env` (`OPENAI_IMAGE_MODEL`, `OPENAI_IMAGE_QUALITY`, `OPENAI_IMAGE_SIZE`, `AI_DAILY_LIMIT`).
- Hasil AI disimpan di `data/ai/<sha256>.jpg`; hitungan harian di `data/ai/count-YYYYMMDD.txt`.

## Branding
- Mengikuti panduan "WE Mascot Character": logo, Mounty, pelangi pastel, ilustrasi datar. Aset hasil potong dari PDF ada di `design/img/brand/`.

## Pesanan dan pembayaran (dummy)
- `PAYMENT_MODE=dummy` di `.env`: tombol "Bayar sekarang (dummy)" membuat pesanan lalu langsung menandainya lunas. Tidak ada uang yang ditagih.
- Endpoint: `POST /api/orders`, `GET /api/orders/<kode>`, `POST /api/orders/<kode>/pay`, `POST /api/orders/<kode>/photos`, `GET /api/orders/<kode>/photo/<area>.jpg`.
- Data pesanan di `data/photobooth.db` (SQLite, tabel `orders`), foto final di `data/orders/<kode>/<area>.jpg`.
- Softcopy: `design/hasil.html?o=<kode>`. QR di layar Cetak mengarah ke sana; menu "Ambil hasil foto" menerima kode 8 karakter.
- Harga dihitung di server (`PRICE_STEPS` di `api/server.py`) dan harus sama dengan `PRICE` di `design/index.html`.
- Ketajaman: prompt AI versi `v2-tajam`, lalu `finish()` di halaman menaikkan kontras dan menajamkan.
- Latar dikunci: `finish()` hanya mengambil orang dari hasil AI dan menempelkannya ke foto latar asli, lalu `brandMark()` menambah watermark logo WE (kanan bawah) dan Mounty (kiri bawah) ke setiap foto hasil.

## Orientasi dan mode kiosk
- Tampilan potret (panggung 800x1280) aktif otomatis bila layar lebih tinggi daripada lebar. Paksa dengan `?mode=portrait` atau `?mode=landscape`.
- `?kiosk` menyembunyikan bilah "Peta layar". Contoh untuk kiosk berdiri: `https://photobooth.reddie.id/?kiosk&mode=portrait`.
- Dinding foto punya dua bentuk, keduanya bisa digeser dengan jari: `?wall=baris` (tiga baris, geser kiri-kanan) dan `?wall=bebas` (bidang tanpa ujung, geser ke segala arah). Tombol Baris/Bebas di pojok dinding menyimpan pilihan di browser itu.
- Tata letak ponsel (panggung 430 x tinggi layar) aktif otomatis bila lebar layar di bawah 600 piksel dan posisinya tegak. Zoom halaman dikunci dan bilah "Peta layar" disembunyikan di ponsel.

## Berkas yang TIDAK ikut repo
Sengaja diabaikan `.gitignore` karena berisi rahasia atau data tamu. Di server tetap ada:

- `.env` — kunci `OPENAI_API_KEY` dan setelan lain. Salin dari `.env.example`, lalu isi sendiri.
- `data/` — `photobooth.db` (SQLite pesanan), `data/orders/<kode>/` (foto tamu), `data/ai/` (cache hasil AI + hitungan harian).

Untuk memasang di mesin baru: clone repo, `cp .env.example .env`, isi `OPENAI_API_KEY`, buat `data/`, lalu `project-up`.

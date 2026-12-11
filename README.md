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
- Alur (bayar dulu, 1 booth): tombol "Bayar" di halaman depan -> tamu memilih hasil -> QRIS -> lunas -> pengunjung mencari fotonya dan menekan "Ini kami!" -> pilih satu area -> cetak atau unduh. Satu pesanan = satu foto, tanpa bingkai kayu.
- Dua pilihan di layar Bayar: "Cetak 4R + softcopy" (`PRICE_PRINT`, bawaan Rp 25.000) dan "Softcopy saja" lewat QR (`PRICE_SOFT`, bawaan Rp 15.000). Ubah di `.env` lalu restart `api`; kiosk membaca harganya dari `/api/health`.
- Sesi yang sudah lunas tetap hidup sampai fotonya dicetak, termasuk saat waktu diam habis, supaya bayaran tamu tidak hilang. Setelah layar Cetak, halaman depan kembali meminta bayar.
- Layar "Foto kalian" memakai kamera browser (wajib HTTPS) dan memotret otomatis tiap 10 detik bila ada orang di bingkai; fotonya langsung masuk ke dinding thumbnail. Sumber bisa diganti ke kamera RTSP, lihat "Kamera RTSP".
- Pemisahan orang memakai MediaPipe Selfie Segmenter, tersimpan lokal di `design/vendor/mediapipe/` (versi di berkas `VERSION`).
- Foto area ada di `design/img/` (1200x800). Daftar area dan penyesuaian warnanya ada di konstanta `AREAS` dalam `design/index.html`.
- Penyatuan foto (`doCompose` di `design/index.html`) berjalan di browser tanpa layanan luar: blur latar, samakan terang dan rona orang dengan latar, bayangan lembut, cahaya latar di tepi, lalu grade + vignette + grain. Ini bukan AI generatif; pencahayaan ulang dan bayangan nyata butuh backend dan layanan AI gambar.
- Foto orang di `design/img/demo/` hanya contoh untuk mode demo dan belum berlisensi. Ganti sebelum dipakai publik.
- Latar thumbnail antrean (`design/img/antrean.jpg`) dibuat seragam karena sudut kamera tetap.
- Tanpa izin kamera, halaman jatuh ke mode demo dengan ilustrasi.

## Kamera RTSP
- Browser tidak bisa membuka RTSP. Service `cam` (`camera/agent.py`, Python + ffmpeg) membuka stream, mengambil satu frame tiap beberapa detik, lalu mengirimnya ke `POST /api/captures`. Halaman kiosk mengambil frame itu dari `GET /api/captures` dan memisahkan orangnya seperti biasa. Frame tanpa orang dilewati.
- Pengaturan: buka `/pengaturan.html`, masukkan `ADMIN_PIN` (ada di `.env`), pilih "Kamera RTSP", isi alamat kamera, Simpan. Agen memakai pengaturan baru dalam 5 detik, tanpa restart. Status dan gambar terbaru tampil di halaman itu.
- Pengaturan tersimpan di `data/camera.json` (berisi kata sandi kamera, mode 600). Frame di `data/captures/`, hanya N terbaru yang disimpan (default 60).
- `.env`: `ADMIN_PIN` (PIN halaman pengaturan) dan `CAMERA_TOKEN` (kunci agen). Keduanya wajib diisi.
- Agen harus bisa menjangkau kamera. Kalau kamera ada di jaringan lokal Dusun Bambu dan server tidak, jalankan agen di komputer kiosk (butuh python3 + ffmpeg) dan matikan service `cam` di server:
      API_BASE=https://photobooth.reddie.id CAMERA_TOKEN=<isi dari .env> python3 camera/agent.py
  Jalankan satu agen saja.
- Sumber "Kamera kiosk" mengembalikan cara lama: webcam perangkat lewat browser.
- `GET /api/captures` terbuka tanpa login karena halaman kiosk membutuhkannya. Siapa pun yang tahu alamatnya bisa melihat frame antrean terbaru.

## Kamera Canon EOS 200D II lewat USB (Mac)
- Agen kamera hanya membaca RTSP. `scripts/canon-rtsp.sh` mengubah kamera USB di Mac menjadi `rtsp://127.0.0.1:8554/canon` dengan MediaMTX dan ffmpeg (encode H.264 VideoToolbox, keyframe tiap detik). Pasang dulu: `brew install ffmpeg mediamtx`.
- Booth memakai EOS Webcam Utility dari situs Canon lewat USB. Pasang aplikasinya dan izinkan extension kameranya di System Settings > General > Login Items & Extensions. Capture card HDMI UVC lewat Mini HDMI juga bisa dipakai. Pakai dummy battery DR-E18 + adaptor AC-E6N dan matikan Auto power off di menu kamera.
- `scripts/canon-rtsp.sh daftar` menampilkan kamera yang terbaca macOS. Skrip memilih perangkat pertama yang namanya memuat Canon, EOS, Cam Link, capture, USB video, atau HDMI. Nama lain: `KAMERA="Nama Perangkat"`. Skrip memakai mode terbesar yang didukung kamera (EOS Webcam Utility gratis: 1280x720 30 fps); ganti dengan `UKURAN=1280x720 FPS=30`.
- `scripts/canon-rtsp.sh` jalan di Terminal. `scripts/canon-rtsp.sh pasang` memasangnya sebagai LaunchAgent (log di `~/Library/Logs/we-photobooth-canon.log`), `lepas` mencabutnya. Jalankan `pasang` lagi bila nama kamera berubah.
- macOS meminta izin kamera saat pertama kali ffmpeg membuka kamera. Jalankan skrip sekali di Terminal dan izinkan, lalu cek System Settings > Privacy & Security > Camera bila LaunchAgent tidak mendapat gambar.
- Di `/pengaturan.html` pilih "Kamera RTSP" dan isi `rtsp://127.0.0.1:8554/canon`. Alamat ini hanya bisa dijangkau dari Mac itu sendiri, jadi agen kamera harus jalan di host (`scripts/install-cam-agent.sh`), bukan di container.

## Tampilan live dan simulasi
- Halaman kiosk (`/`) tampil dalam mode live: tanpa bilah "Peta layar". Tambahkan `?tinjau` untuk memunculkan bilah itu dan tombol potret/lanskap.
- Pembayaran: tombol Bayar di layar bayar membuat pesanan tanpa area (`areas: []`), lalu menampilkan QRIS dari penyedia yang aktif (lihat "Pesanan dan pembayaran"). Area tercatat di pesanan saat foto final diunggah dari layar Cetak.
- Cetak: layar mengikuti antrean cetak di server (menyiapkan, antre, mencetak, ambil di laci). Printer mati atau gagal: layar meminta tamu menunjukkan kodenya ke kru. Softcopy saja: animasi singkat lalu QR. Kembali ke halaman depan setelah 60 detik. Lihat "Printer foto".
- Waktu habis (8 menit di layar selain halaman depan) mengembalikan kiosk ke halaman depan.
- Dasbor operator: `/operator.html` (PIN sama dengan pengaturan, `ADMIN_PIN`). Isinya pendapatan dan pesanan hari ini, grafik per jam, status kamera/AI/pembayaran/printer, dan 25 pesanan terakhir. Data dari `GET /api/admin/summary`.

## Printer foto (DNP DS-RX1HS)
- Printer: DNP DS-RX1HS (model JR10-M01), kertas 4R / 6x4 inci, tersambung kabel USB ke satu komputer. Printer ini tidak punya port jaringan.
- Agen `printer/agent.py` jalan di komputer itu. Agen mengambil tugas dari `GET /api/print/next`, mengunduh foto final pesanan, mengirimnya ke driver, lalu melaporkan hasilnya. Token sama dengan agen kamera (`CAMERA_TOKEN`).
- OS dikenali sendiri. macOS dan Linux mencetak lewat CUPS (`lp`), Windows lewat PowerShell + System.Drawing. Nama printer juga dicari sendiri (nama yang memuat DNP, RX1, atau DS-RX); isi `PRINTER_NAME` di `.env` bila ada lebih dari satu.
- Tugas cetak dibuat saat kiosk mengunggah foto final pesanan "Cetak 4R + softcopy". Unggah ulang tidak mencetak dobel. Pesanan "Softcopy saja" tidak masuk antrean.
- Tugas yang menunggu lebih dari 20 menit (printer mati, tamu sudah pergi) ditandai kedaluwarsa dan tidak dicetak otomatis. Kru bisa menekan "Cetak ulang" di dasbor operator.
- Pita atau kertas habis: CUPS menghentikan antrean. Agen membatalkan job yang gagal (supaya tidak tercetak dobel setelah cetak ulang), melapor ke dasbor, dan mencoba `cupsenable` tiap menit. Setelah kru mengganti pita, antrean jalan lagi sendiri.
- Pasang driver:
  - macOS dan Linux (dipakai sekarang): Gutenprint 5.3 ke atas. macOS: pasang paket Gutenprint dari gimp-print.sourceforge.io, colok USB, tambahkan printer di System Settings > Printers & Scanners dengan driver "DNP DS-RX1HS - CUPS+Gutenprint". Linux: paket `printer-driver-gutenprint` dan `cups-ipp-utils`, tambahkan lewat `http://localhost:631`. Antrean memakai backend `gutenprint53+usb://dnp-dsrx1/<serial>`.
  - Ukuran bawaan antrean Gutenprint untuk DS-RX1 adalah B7 (3.5x5). Agen mengenali antrean Gutenprint dan selalu meminta `PageSize=w288h432` (4x6), jadi bawaan itu tidak perlu diubah.
  - Backend Gutenprint membaca printer lewat USB, termasuk sisa kertas ("701 native prints remaining on 6x4 (PC) media"). Agen mengambilnya dengan `ipptool` dan menampilkannya di dasbor operator, contoh "sisa 701 lembar 6x4 (PC)".
  - Driver DNP resmi (macOS) tetap bisa dipakai: atur ukuran kertas bawaan antrean ke 4x6 (PC).
  - Windows: driver DS-RX1HS untuk Windows dari situs DNP, atur ukuran kertas bawaan ke 4x6 di Printing Preferences.
- Pasang agen sebagai layanan yang menyala sendiri:
  - macOS dan Linux: `sh scripts/install-print-agent.sh` (LaunchAgent atau systemd --user). Bila server ada di komputer lain: `API_BASE=https://<ip-server> sh scripts/install-print-agent.sh`. Log macOS: `~/Library/Logs/we-photobooth-print.log`.
  - Windows: `powershell -ExecutionPolicy Bypass -File scripts\install-print-agent.ps1 -ApiBase https://<ip-server>`. Butuh Python 3 dari python.org. Log: `%LOCALAPPDATA%\we-photobooth\print-agent.log`.
- Opsi cetak tambahan untuk `lp` lewat `PRINT_OPTIONS` (contoh `-o media=w288h432`). Bawaan: `-o print-scaling=fill`, foto 3:2 memenuhi kertas tanpa tepi putih.
- Status printer, jumlah tercetak 24 jam terakhir, antrean, dan galat terakhir tampil di dasbor operator.
- Uji agen tanpa printer: taruh skrip tiruan `lp`, `lpstat`, `cancel`, `cupsenable` di depan PATH. Agen hanya memanggil perintah itu, ditambah `ipptool` untuk sisa kertas (boleh tidak ada).

## Backend AI (OpenAI)
- Service `api` (`api/server.py`, Python pustaka standar, tanpa build) melayani `/api/health` dan `/api/blend` di belakang nginx.
- Isi `OPENAI_API_KEY` di `.env`, lalu jalankan `/mnt/hdd2/deploy/clients/we-dusun-bambu-photobooth/deploy.sh`. Tanpa kunci, halaman memakai penyatuan lokal.
- Model, mutu, ukuran, dan batas harian diatur di `.env` (`OPENAI_IMAGE_MODEL`, `OPENAI_IMAGE_QUALITY`, `OPENAI_IMAGE_SIZE`, `AI_DAILY_LIMIT`).
- Hasil AI disimpan di `data/ai/<sha256>.jpg`; hitungan harian di `data/ai/count-YYYYMMDD.txt`.

## Branding
- Mengikuti panduan "WE Mascot Character": logo, Mounty, pelangi pastel, ilustrasi datar. Aset hasil potong dari PDF ada di `design/img/brand/`.

## Pesanan dan pembayaran
- Server key Midtrans hanya ada di layanan pembayaran cloud (`payment/`), yang jalan di VPS. Server booth tidak memegang kunci Midtrans; ia memanggil layanan cloud dengan token bersama. Lihat "Layanan pembayaran cloud" di bawah.
  - Tanpa `PAY_CLOUD_URL` dan `PAY_CLOUD_TOKEN` di `.env` booth: QR simulasi. Tidak ada uang yang ditagih, dan tamu melunasi lewat tombol "Simulasi bayar (uji coba)".
  - Key `SB-Mid-server-...` di cloud: Midtrans sandbox, tanpa uang sungguhan. Key `Mid-server-...`: production, menagih sungguhan. Server booth membaca lingkungannya dari layanan cloud (`GET /v1/info`, disimpan 60 detik).
  - `/pengaturan.html` (PIN `ADMIN_PIN`), bagian Pembayaran, menampilkan status layanan cloud, empat karakter terakhir server key, dan alamat webhook. Yang bisa diubah di sana hanya batas bayar (`data/payment.json`). "Uji layanan" meminta layanan cloud menanyakan order acak ke Midtrans: 404 berarti key diterima, 401 ditolak.
  - Server booth menolak membuat tagihan (503) selama layanan cloud belum pernah menjawab, supaya tagihan tidak tercatat di lingkungan yang salah.
- Alur kiosk: tamu memilih "Cetak 4R + softcopy" atau "Softcopy saja", lalu menekan "Bayar Rp ...". Opsi Cetak tertutup bila agen printer mati atau printernya galat (`printer` di `/api/health`). QR berlaku 5 menit (spesifikasi v1.1; bisa diubah di pengaturan, 5 sampai 60) dengan hitung mundur "Selesaikan dalam mm:ss". QR yang habis atau dibatalkan Midtrans hilang dari layar, diganti pesan gagal dengan "Coba Lagi" dan "Bantuan Petugas". "Coba Lagi" menagih ulang pesanan yang sama, dan server membatalkan QR lama. Layar "Pembayaran Berhasil!" hanya muncul setelah server menerima status lunas dari Midtrans. "Batal" membatalkan tagihan di Midtrans supaya tidak bisa dibayar setelah tamu pergi.
- Kiosk menanyakan `GET /api/orders/<kode>/status` tiap 3 detik selama QR tampil, dan server meneruskan pertanyaan itu ke Midtrans. Jadi kiosk di jaringan lokal tetap jalan tanpa webhook. Server bertanya ke Midtrans paling sering sekali per 2 detik per pesanan, berapa pun tab kiosk yang terbuka.
- Pemeriksa berkala: tiap 5 detik server booth mengambil webhook baru dari layanan cloud (`GET /v1/notifications`) dan memastikan statusnya lewat Get Status. Tiap menit server mengecek ke Midtrans semua pesanan yang masih menunggu (24 jam terakhir, paling banyak 20). Tamu yang membayar lalu browser kiosk tertutup tetap tercatat lunas, dan QR yang kedaluwarsa atau dibatalkan dari dashboard ikut tercatat.
- Tagihan memuat `item_details` ("Foto 4R + softcopy") supaya terbaca di dashboard Midtrans. Harga item sama dengan `gross_amount`.
- Pesanan baru lunas bila nominal dari Midtrans sama dengan total pesanan di server.
- Kartu "Pembayaran" di Dasbor operator mengikuti halaman Pembayaran di booth virtual-try-on:
  - Filter tanggal, status (Lunas, Refund sebagian, Direfund, Menunggu, Kedaluwarsa, Dibatalkan, Gagal, Belum ditagih), metode, dan teks (kode, referensi Midtrans, kontak, catatan). "Unduh CSV" mengekspor daftar yang sama.
  - Ringkasan Lunas, Biaya, Bersih, Menunggu. Biaya adalah perkiraan MDR QRIS Midtrans, `QRIS_FEE_PERCENT` di `.env` (bawaan 0,7).
  - Klik baris untuk detail. QR tampil selama menunggu. Aksinya: "Cek di Midtrans" (Get Status, status pesanan ikut disamakan), "Batalkan QR" dengan alasan, "Tandai lunas" dengan referensi dari aplikasi bank untuk pembayaran yang tidak tercatat (QR Midtrans yang menunggu dibatalkan dulu, metode menjadi "Ditandai lunas"), dan "Refund" penuh atau sebagian.
  - Refund sebagian: `refund_key` memuat jumlah kumulatif setelah refund itu, jadi permintaan yang diulang ditolak Midtrans dan dana tidak keluar dua kali. Sandbox menolak refund selama saldo merchant sandbox kosong.

- Uji sandbox: QR sandbox tidak bisa dibayar aplikasi asli. Di Dasbor operator, tekan "Salin URL QR" pada pesanan yang menunggu, tempel di simulator QRIS sandbox Midtrans (`simulator.sandbox.midtrans.com/v2/qris/index`), lalu bayar.
- Webhook masuk ke layanan cloud di `POST <PUBLIC_URL>/notify`, bukan ke server booth:
  - Layanan cloud mengirim header `X-Override-Notification` berisi `PUBLIC_URL/notify` di setiap tagihan, jadi Payment Notification URL di dashboard Midtrans tidak perlu diubah dan tidak dipakai untuk tagihan booth.
  - `PUBLIC_URL` harus `https://` dengan domain publik dan sertifikat sah. Midtrans tidak bisa menjangkau localhost, IP LAN, `.local`, atau sertifikat CA lokal.
  - Layanan cloud memeriksa `signature_key` = SHA512(order_id + status_code + gross_amount + key). Key-nya `MIDTRANS_SIGNATURE_KEY` bila diisi, selain itu server key. Sejak 28 Oktober 2026 Midtrans menandatangani dengan Signature Secret Key, yang nilainya sama dengan server key sampai salah satunya dibuat ulang. Tanda tangan salah dijawab 403, yang sah disimpan (5000 terakhir) dan dijawab 200.
  - Isi webhook tidak dipercaya. Server booth memakai webhook hanya sebagai penanda, lalu memastikan status lewat Get Status. order_id yang tidak dikenal booth (misalnya "Test notification" dari dashboard) diabaikan.
  - Notifikasi bisa datang dobel atau tidak berurutan. Status akhir (lunas, refund, batal, kedaluwarsa, nominal beda) tidak mundur ke pending.
  - Riwayat kiriman per order_id ada di dashboard Midtrans: Settings > Configuration > See History.
- Batal: kiosk memanggil `POST /api/orders/<kode>/cancel` saat tamu menutup QR atau waktunya habis, dan server membatalkan tagihan di Midtrans. Bila Midtrans menjawab sudah dibayar, kiosk lanjut ke layar lunas. Menekan Bayar lagi juga membatalkan QR lama dulu.
- Refund: tombol Refund di Dasbor operator (`POST /api/admin/orders/<kode>/refund`, PIN) meminta refund penuh. `refund_key` tetap per pesanan, jadi menekan dua kali tidak menarik dana dua kali. Pesanan berstatus `refunded` dan keluar dari rekap. Refund QRIS hanya untuk transaksi lunas: GoPay on-us 45 hari, ShopeePay on-us 365 hari, off-us 7 hari. Setelah refund Midtrans mengirim dua webhook (tanpa dan dengan `bank_confirmed_at`); keduanya diterima. Di sandbox Midtrans sering menolak dengan 414 (saldo merchant kurang).
- Jejak: setiap tagihan, webhook, perubahan status, batal, dan refund tercatat di tabel `pay_events` (2000 terakhir, tanpa signature). Kartu "Jejak Midtrans" di `/pengaturan.html` menampilkan 50 terakhir (`GET /api/payment/events`, PIN).
- Batas: nginx menerima paling banyak 20 permintaan per menit per IP (lonjakan 10) untuk `POST /api/orders`, `/charge`, dan `/pay`. Lewat dari itu dijawab 429 dengan pesan JSON. Di server produksi IP diambil dari header `CF-Connecting-IP` Cloudflare.
- Endpoint: `POST /api/orders`, `GET /api/orders/<kode>`, `POST /api/orders/<kode>/charge`, `GET /api/orders/<kode>/status`, `POST /api/orders/<kode>/cancel`, `POST /api/orders/<kode>/pay` (hanya simulasi), `POST /api/orders/<kode>/photos`, `GET /api/orders/<kode>/photo/<area>.jpg`.

## Layanan pembayaran cloud
`payment/server.py` adalah satu-satunya bagian yang memegang server key Midtrans. Kiosk, kamera, AI, cetak, dan database pesanan tetap di server booth.

- Pasang di VPS (pustaka standar Python, tanpa build):
  - `cd payment && cp .env.example .env`, lalu isi `MIDTRANS_SERVER_KEY`, `MIDTRANS_SIGNATURE_KEY` (opsional), `PAY_TOKEN` (`openssl rand -hex 32`), dan `PUBLIC_URL`.
  - `docker compose up -d`. Layanan mendengar di `127.0.0.1:4015`. Daftarkan domain publik (misalnya `pay.photobooth.reddie.id`) di cloudflared ke port itu, plus baris baru di PORTS.md.
  - Cek: `curl https://pay.photobooth.reddie.id/health` menjawab `{"ok": true, "env": "sandbox", "ready": true}`.
- Di `.env` server booth: `PAY_CLOUD_URL=https://pay.photobooth.reddie.id` dan `PAY_CLOUD_TOKEN` sama dengan `PAY_TOKEN`. Hapus `MIDTRANS_SERVER_KEY`, `MIDTRANS_SIGNATURE_KEY`, `MIDTRANS_NOTIFY_URL`, dan `PAYMENT_MODE` dari sana, lalu `docker compose up -d api`. Di `/pengaturan.html` tekan "Uji layanan".
- Endpoint layanan cloud, semuanya dengan `Authorization: Bearer <PAY_TOKEN>` kecuali `/health` dan `/notify`:
  - `GET /v1/info`: lingkungan, empat karakter terakhir server key, ada tidaknya signature key, alamat webhook.
  - `GET /v1/test`: uji server key ke Midtrans.
  - `GET /v1/notifications?after=<id>`: webhook sah sesudah id itu, paling banyak 100.
  - `POST /v1/midtrans/v2/charge` (hanya `payment_type` `qris`), `GET /v1/midtrans/v2/<order_id>/status`, `POST /v1/midtrans/v2/<order_id>/cancel`, `POST /v1/midtrans/v2/<order_id>/refund`: diteruskan ke Midtrans dengan server key. Jalur Midtrans lain dijawab 404.
- Booth yang kehilangan internet tidak bisa menagih QRIS, sama seperti sebelumnya. Pesanan yang sudah lunas, foto, AI yang tersimpan di cache, dan cetak tetap jalan.
- Uji lokal tanpa VPS: jalankan `payment/` di komputer yang sama, buka tunnel sementara `cloudflared tunnel --url http://127.0.0.1:4015`, isi `PUBLIC_URL` dengan alamat `trycloudflare.com` yang muncul, dan di `.env` booth pakai `PAY_CLOUD_URL=http://host.docker.internal:4015`.

## Gabung foto dan pose AI

- Di layar Cari foto, tombol "Tambah foto" di kartu sorotan memasukkan foto yang sedang tampil ke grup (maks. 4). Foto di grup diberi garis biru di dinding dan tampil sebagai gambar kecil di bawah tombol Bayar; ketuk tanda silang untuk melepasnya.
- Dengan dua foto atau lebih, tombol "Ini kami!" menjadi "Gabung N foto". Kiosk memotong orang dari tiap foto, menyusunnya berdampingan dalam satu potongan, lalu memakai potongan itu seperti jepretan biasa untuk pratinjau, AI, dan pesanan.
- Prompt AI (`PROMPT_VERSION` `v4-pose-baru` di `api/server.py`) hanya mempertahankan wajah, rambut, hijab, dan pakaian. AI menata ulang pose supaya semua orang berdiri bersama di lokasi latar, dengan ukuran dan bayangan yang sesuai. Hasil AI dipakai utuh; kiosk tidak lagi menempelkan latar asli lewat mask potongan, karena pose baru tidak cocok dengan potongan lama. Akibatnya bagian latar bisa sedikit berbeda dari foto aslinya.

## Bantuan Petugas dan pemulihan
Mengikuti dokumen "Staff Assistance & Error Recovery" dan "UI/UX Specification v1.1" (11 Desember 2026). Cabang Photobooth Biasa (4 jepretan dengan countdown) tidak dibuat: kiosk tetap memakai foto antrean RTSP, pencarian foto, dan "Ini kami!".
- Tombol "Bantuan Petugas" (ikon headset, abu muda) ada di setiap layar kiosk dan di modal QRIS. Tamu memilih satu dari empat kendala: layar tidak merespons, pembayaran, foto/AI, cetak.
- Modal bantuan tidak berpindah layar, jadi foto, pesanan, dan QR yang terbuka tetap. Batas diam 8 menit berhenti selama permintaan belum selesai.
- "Permintaan bantuan sudah dikirim" baru tampil setelah server menyimpannya. Server mencatat sendiri keadaan pesanan, kamera, printer, dan tugas cetak saat itu. Satu permintaan terbuka per booth dan kategori: tamu yang menekan lagi mendapat permintaan yang sama.
- Kiosk menanyakan status tiap 3 detik: Menunggu petugas, Petugas menuju booth, Sedang ditangani, Selesai. Teks tombol bantuan ikut berubah.
- Dasbor operator punya kartu "Permintaan bantuan" (tab Menunggu, Ditangani, Selesai) dengan tombol Terima, Tandai Ditangani, Selesaikan. Nama petugas diisi sekali di kolom Petugas. Klik baris untuk keadaan saat diminta, riwayat tindakan (siapa, kapan, apa), dan tombol "Buka pembayaran". Judul tab browser menampilkan jumlah yang menunggu.
- Denyut: kiosk mengirim `POST /api/kiosk/beat` tiap 10 detik. Lebih dari 30 detik tanpa denyut, dasbor menampilkan peringatan merah. "Muat ulang kiosk" memuat ulang halaman kiosk pada denyut berikutnya dan memulihkan pesanan lunas yang belum dicetak. Kiosk yang macet total tidak berdenyut, jadi perintah ini tidak sampai: nyalakan ulang perangkatnya, atau pasang watchdog di tingkat sistem operasi.
- Nama booth dari `BOOTH_ID` di `.env` (bawaan "Booth 01"), atau `?booth=` di alamat kiosk.
- Layar error otomatis, masing-masing dengan "Hubungi Petugas":
  - Kamera tidak terdeteksi: webcam gagal dibuka, atau agen RTSP galat atau tidak mengirim frame lebih dari 60 detik. Foto lama di dinding tetap bisa dipilih.
  - Printer bermasalah: tugas cetak galat atau kedaluwarsa, tidak ada kabar dari printer 3 menit, atau server tidak menjawab 1 menit. Layar Cetak hanya menulis "Ambil di laci bawah" setelah agen printer melapor tugas pesanan itu selesai.
  - Pembayaran gagal atau kedaluwarsa: "Coba Lagi" membuat QR baru untuk pesanan yang sama.
  - Proses AI gagal: "Coba Lagi" mengulang permintaan AI untuk foto dan latar yang sama. Tanpa itu foto memakai hasil lokal.
- Teks tunggu AI mengikuti tahap yang sedang berjalan (menyiapkan foto, AI membuat foto, merapikan hasil), tanpa persen.
- Design system v1.1: aksi utama biru muda `#39A9F5`, tombol kembali abu muda `#EEF0F2`, kanvas `#F7F9FB`, error `#D9534F`. Ukuran di CSS = angka spesifikasi 1920x1080 dikali 0,74 karena panggung 1280-1422 x 800 diskalakan sekitar 1,35x. Layar Pilih latar, Bayar, dan Cetak memakai pembagian 2:1 di lanskap. Header 72 px panggung (sekitar 97 px di layar), lebih tinggi dari 56 px di spesifikasi supaya logo dan tombol kembali tetap muat.

## API (OpenAPI)
- Spesifikasi OpenAPI 3.1 semua endpoint ada di `api/openapi.json`, dilayani di `GET /api/openapi.json` (tanpa PIN, boleh dibaca dari domain lain). Impor ke Postman, Insomnia, atau generator klien.
- `/api.html` menampilkan spesifikasi itu tanpa pustaka luar, jadi tetap jalan di jaringan booth tanpa internet. Setiap endpoint punya formulir "Coba" yang memanggil server ini dengan PIN admin dari kolom di kanan atas. Endpoint agen (X-Camera-Token) tidak dicoba dari browser.
- Endpoint admin memakai header `X-Admin-Pin`. Delapan PIN salah dalam lima menit dijawab 429. Agen kamera dan printer memakai `X-Camera-Token`.
- Ubah `api/openapi.json` setiap kali menambah atau mengubah endpoint di `api/server.py`.

## Rekap penjualan
- Dasbor operator (`/operator.html`) punya bagian "Rekap penjualan": rentang Hari ini, 7 hari, 30 hari, Bulan ini, atau tanggal bebas (maksimal satu tahun).
- Isinya pendapatan tercatat, uang masuk sungguhan (hanya Midtrans production), pesanan lunas dan persentase yang dibayar, foto terjual, tabel per hari, area terlaris, dan pembagian per metode bayar. Pembayaran sandbox dan simulasi ditandai bukan uang sungguhan.
- "Unduh CSV" mengunduh semua pesanan dalam rentang itu (`GET /api/admin/sales.csv`), bisa dibuka di Excel.
- Data pesanan di `data/photobooth.db` (SQLite, tabel `orders`), foto final di `data/orders/<kode>/<area>.jpg`.
- Softcopy: `design/hasil.html?o=<kode>`. QR di layar Cetak mengarah ke sana; menu "Ambil hasil foto" menerima kode 8 karakter.
- Harga dihitung di server (`PRICE_STEPS` di `api/server.py`). Kiosk memakai harga 1 foto (`PRICE` di `design/index.html`), yang harus sama dengan `PRICE_STEPS[0]`. Pesanan dengan `areas: []` ditagih harga 1 foto.
- Ketajaman: prompt AI versi `v2-tajam`, lalu `finish()` di halaman menaikkan kontras dan menajamkan.
- Latar dikunci: `finish()` hanya mengambil orang dari hasil AI dan menempelkannya ke foto latar asli, lalu `brandMark()` menambah watermark logo WE (kanan bawah) dan Mounty (kiri bawah) ke setiap foto hasil.

## Orientasi dan mode kiosk
- Tampilan potret (panggung 800x1280) aktif otomatis bila layar lebih tinggi daripada lebar. Paksa dengan `?mode=portrait` atau `?mode=landscape`.
- `?kiosk` menyembunyikan bilah "Peta layar". Contoh untuk kiosk berdiri: `https://photobooth.reddie.id/?kiosk&mode=portrait`.
- Dinding foto punya dua bentuk, keduanya bisa digeser dengan jari: `?wall=baris` (tiga baris, geser kiri-kanan) dan `?wall=bebas` (bidang tanpa ujung, geser ke segala arah). Tombol Baris/Bebas di pojok dinding menyimpan pilihan di browser itu.
- Tata letak ponsel (panggung 430 x tinggi layar) aktif otomatis bila lebar layar di bawah 600 piksel dan posisinya tegak. Zoom halaman dikunci dan bilah "Peta layar" disembunyikan di ponsel.

## Server LAN dengan HTTPS
Untuk satu komputer yang menjadi server di jaringan lokal kiosk. Kamera browser butuh HTTPS.

1. `sh scripts/make-cert.sh` membuat `certs/ca.crt` (root CA lokal) dan `certs/server.crt` untuk IP komputer ini, `<nama>.local`, dan `localhost`. Jalankan lagi kalau IP berubah, lalu `docker compose restart app`. CA lama dipakai ulang.
2. Tambahkan `COMPOSE_FILE=docker-compose.yml:docker-compose.lan.yml` ke `.env`, lalu `docker compose up -d`. nginx membuka port 80 dan 443 (`nginx/https.conf`). Port 80 mengarahkan semua halaman ke HTTPS.
3. Di tiap kiosk, buka `http://<IP-server>/ca.crt`, pasang sertifikatnya, lalu percayai. Di iPad: Pengaturan > Umum > VPN & Manajemen Perangkat untuk memasang, lalu Umum > Mengenai > Pengaturan Kepercayaan Sertifikat untuk mengaktifkan. Tanpa itu, browser menampilkan peringatan sertifikat.
4. Buka `https://<IP-server>/`.

Kamera RTSP di server Mac: VM Colima tidak bisa menjangkau perangkat LAN lain, jadi `docker-compose.lan.yml` mematikan service `cam` dan agen kamera jalan langsung di Mac. Pasang sekali dengan `sh scripts/install-cam-agent.sh` (butuh `python3` dan `ffmpeg` dari Homebrew). Skrip itu menyalin `camera/agent.py`, `certs/ca.crt`, dan `CAMERA_TOKEN` ke `~/Library/Application Support/we-photobooth/` karena launchd tidak boleh membaca `~/Documents`, lalu memasang LaunchAgent yang menyala saat login dan hidup lagi bila mati. Jalankan ulang skrip itu setelah `agent.py`, token, atau CA berubah. Log: `~/Library/Logs/we-photobooth-cam.log`.

Kapasitas (uji Desember 2026, Colima 6 CPU dan 8 GB, pembangkit beban di VM yang sama):
- `nginx/nginx.conf` menaikkan batas nginx ke 16.384 koneksi per worker, dan `ulimits` di `docker-compose.yml` menaikkan batas file terbuka ke 65.536. Dengan batas bawaan (1024), nginx memutus koneksi mulai sekitar 1.900 pengguna serentak.
- nginx memakai ulang koneksi ke api (`upstream api_up`, keepalive). Tanpa itu tiap permintaan membuka TCP baru, antrean api meluap 70 ribu kali, dan p95 api di 6.800 pengguna 745 ms. Dengan keepalive: 7 ms.
- 10.000 koneksi serentak tercapai tanpa galat (506.856 permintaan). Di atas sekitar 7.500 pengguna api menjadi batas: satu proses Python, p95 naik ke 1 sampai 5 detik.
- Hasil uji ikut naik turun dengan beban Mac. Saat Mac memakai swap, uji yang sama gagal 6,5%.
- Lewat penerus port Colima `ssh`, koneksi di-reset mulai sekitar 700 sampai 1.000 koneksi serentak dan penerusnya tidak pulih sendiri (perbaikan: `colima restart`). Mac ini sekarang memakai `portForwarder: grpc`.

QR softcopy di layar Cetak memakai alamat yang sama, jadi ponsel tamu juga harus berada di jaringan itu dan akan melihat peringatan sertifikat. Server produksi tidak memakai `docker-compose.lan.yml`.

## Dokumen UI/UX
- `docs/ui-ux-we-photobooth.pdf` dibuat dari screenshot kiosk. Sumbernya di `docs/ui-ux/`: `capture.js` memotret tiap layar di `https://localhost` (butuh server LAN dan Google Chrome), `doc.html` menyusun halamannya, `print.js` mencetak PDF.
- Buat ulang setelah tampilan berubah: `cd docs/ui-ux && npm i && npm run pdf`. AI, pesanan, Midtrans, dan kamera ditiru saat memotret, jadi tidak ada biaya atau data baru.

## Berkas yang TIDAK ikut repo
Sengaja diabaikan `.gitignore` karena berisi rahasia atau data tamu. Di server tetap ada:

- `.env` — kunci `OPENAI_API_KEY` dan setelan lain. Salin dari `.env.example`, lalu isi sendiri.
- `data/` — `photobooth.db` (SQLite pesanan), `data/orders/<kode>/` (foto tamu), `data/ai/` (cache hasil AI + hitungan harian).

Untuk memasang di mesin baru: clone repo, `cp .env.example .env`, isi `OPENAI_API_KEY`, buat `data/`, lalu `project-up`.

## Pilihan orientasi
- Di `/pengaturan.html`, kartu "Tampilan kiosk" punya tiga pilihan: Otomatis, Lanskap, Potret. Pilihan tersimpan di browser perangkat itu (`localStorage` kunci `wedb-mode`) dan dibaca halaman kiosk, jadi atur dari monitor kiosknya.
- `?mode=portrait` atau `?mode=landscape` di alamat tetap menang atas pilihan tersimpan.

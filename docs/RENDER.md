# Hosting Auction Room di Render

Dokumen ini hanya untuk persiapan dan pengujian Render Free. Aplikasi belum diunggah atau dideploy oleh dokumen ini.

## Menjalankan lokal

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
python -m server.web
```

Pada Linux/macOS gunakan `.venv/bin/pip` dan `.venv/bin/python`.

Untuk aplikasi desktop, tetap gunakan `requirements.txt` karena dependency PyWebView diperlukan. Untuk Render Web Service, gunakan `requirements-web.txt`.

## Build dan Start Command Render

- Build Command: `pip install -r requirements-web.txt`
- Start Command: `python -m server.web`
- Health Check: `/health`
- Runtime Python: `3.12.7`

## Environment variables

Isi melalui dashboard Render atau Blueprint:

- `AUCTION_PUBLIC_BASE_URL`: URL publik HTTPS service, misalnya `https://nama-service.onrender.com`.
- `AUCTION_ADMIN_PASSWORD`: password Admin production dengan minimal 12 karakter dan tidak boleh menjadi password default.
- `AUCTION_WEB_HOST`: `0.0.0.0`.
- `AUCTION_SERVER_HOST`: `127.0.0.1`.
- `AUCTION_TCP_CONNECT_HOST`: `127.0.0.1`.
- `AUCTION_DB_PATH`: lokasi database. Contoh sementara: `/tmp/auction.db`.
- `AUCTION_UPLOAD_DIR`: lokasi upload. Contoh sementara: `/tmp/uploads`.

Render menyediakan `PORT` secara otomatis. Aplikasi membaca `PORT` dan tetap membaca `AUCTION_WEB_PORT` sebagai fallback lokal.

## Menghubungkan GitHub ke Render

1. Pastikan `.env`, database SQLite, cache, dan upload runtime tidak masuk repository.
2. Push repository ke GitHub tanpa melakukan perubahan secret.
3. Di Render, buat Web Service dari repository tersebut.
4. Gunakan Build/Start Command di atas atau gunakan `render.yaml`.
5. Isi secret dan URL publik Render.
6. Jalankan service lalu buka `/health`.
7. Uji halaman `/`, WebSocket `/ws`, registrasi/login, room, chat, bid, top-up, dan tautan undangan.

## Risiko Render Free

Render Free tidak boleh dianggap memiliki penyimpanan permanen untuk SQLite dan upload pada konfigurasi contoh ini. File pada `/tmp` dapat hilang saat restart atau deploy. Database dan foto dapat hilang; data tidak boleh dianggap permanen.

Untuk pengujian sementara:

- gunakan database/upload `/tmp`;
- lakukan backup sebelum restart/deploy;
- jangan gunakan untuk data produksi.

Untuk data permanen, siapkan persistent disk atau database/object storage berbayar yang sesuai sebelum memakai layanan secara nyata.


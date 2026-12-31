# Auction Room – Desktop dan Web Client

Aplikasi lelang berbasis room: **Server TCP** (Python, threading, SQLite), **Admin desktop** dan **Peserta desktop** (PyWebView), serta **Web Client** responsif untuk peserta HP.
Fitur: registrasi dengan saldo awal, room & barang (foto), ruang tunggu real-time, **Live Chat**, **Live Auction** (timer dari waktu server),
bid dengan **hold saldo**, pemenang otomatis (timer/Admin), pembatalan, riwayat lengkap, sambung ulang otomatis (termasuk saat server mati lalu hidup lagi).
Server TCP tetap menjadi otoritas autentikasi dan lelang; Web Client memakai gateway HTTP/WebSocket yang meneruskan request ke server TCP yang sama. Dokumentasi protokol TCP: [`docs/PROTOKOL.md`](docs/PROTOKOL.md).

## Struktur
```
auction-project/
├── server/   main.py (titik masuk TCP) · web.py (WebSocket gateway + QR) · auction_manager.py (bisnis lelang)
│             database.py (skema dasar) · migrations.py (migrasi aman) · admin.py (aplikasi Admin)
├── client/   app.py (aplikasi Peserta) · bridge.py (jembatan PyWebView↔TCP) · network.py (klien TCP)
├── frontend/ admin/{index.html,style.css,script.js} · client/{index.html,style.css,script.js} · web/{bridge.js,mobile.css,manage.html}
├── shared/   protocol.py · config.py          ├── docs/PROTOKOL.md
├── assets/uploads/ (foto barang)              ├── database/auction.db (dibuat otomatis)
└── tests/    smoke_test · test_stage4/5 · ui_test_stage4/5 · test_final · ui_test_final · test_migration
```

## Instalasi
Python 3.9+ (disarankan 3.11+). `pip install -r requirements.txt` (PyWebView, FastAPI, Uvicorn, QR Code; Linux butuh GTK/Qt WebKit untuk aplikasi desktop).
Hanya untuk menjalankan tes UI: `pip install playwright && playwright install chromium`.

## Menjalankan
| Peran | Perintah | Keterangan |
|---|---|---|
| Server TCP + Web Client | `python -m server.web` | Memulai Server TCP dan Web Server. Jika Server TCP sudah berjalan, gateway menggunakannya tanpa membuat Auction Manager/database kedua. TCP port 5555, Web port 8000 |
| Server TCP saja | `python -m server.main` | Untuk alur desktop atau menjalankan Server terpisah. Database & folder upload dibuat otomatis, migrasi otomatis |
| QR / alamat peserta | Buka `http://127.0.0.1:8000/manage` di laptop | Menampilkan URL LAN dan QR yang diperbarui saat alamat jaringan berubah |
| Admin | `python -m server.admin` | Lokal/testing: isi IP server, port 5555, admin / admin123. Jangan gunakan kredensial default pada production. |
| Peserta desktop | `python -m client.app` | Isi IP server; tab **Daftar** untuk akun baru (wajib isi saldo awal) |
| Peserta HP | Pindai QR pada halaman `/manage` | Browser membuka Web Client; tidak perlu instal aplikasi |

> Gunakan `server.main` (bukan `server.server`, yang hanya server Tahap 1–5 tanpa chat/bid).
Mengganti password Admin: ubah `DEFAULT_ADMIN` di `shared/config.py` **sebelum** database pertama dibuat, atau perbarui baris tabel `admin` dengan `database.hash_password()`.

## Demo Web Client melalui Wi-Fi / hotspot
1. Pasang dependency dengan `pip install -r requirements.txt`.
2. Di laptop, jalankan `python -m server.web`. Perintah ini menjalankan `FullServer` jika belum aktif; bila `python -m server.main` sudah berjalan, gateway akan menyambung ke Server tersebut. Tidak ada database atau Auction Manager kedua.
3. Di laptop yang sama, jalankan `python -m server.admin` untuk mengoperasikan lelang.
4. Buka `http://127.0.0.1:8000/manage` pada browser laptop. Tampilkan QR/URL tersebut; halaman manajemen mendeteksi IPv4 laptop dan memperbarui QR secara berkala.
5. Hubungkan HP dan laptop ke Wi-Fi/hotspot yang sama. Pindai QR dengan kamera HP. Jika URL tidak dapat dibuka, pastikan jaringan mengizinkan koneksi antarperangkat dan izinkan **TCP port 8000** di Windows Defender Firewall pada profil jaringan Private. Jika diperlukan, jalankan PowerShell sebagai Administrator:
   ```powershell
   New-NetFirewallRule -DisplayName "Auction Room Web 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
   ```
   Server TCP dan gateway Web berkomunikasi melalui loopback.
6. Admin membuat room dan barang, lalu peserta melakukan registrasi dengan saldo awalnya sendiri dan bergabung ke room yang sama. Chat, bid, saldo, timer, hasil, dan riwayat diproses oleh Server TCP serta database SQLite yang sama.

Port dapat diubah pada `shared/config.py` (`SERVER_PORT`, `WEB_PORT`) atau melalui environment `AUCTION_SERVER_PORT` dan `AUCTION_WEB_PORT`. Alamat bind Web default `0.0.0.0`; jangan mengatur alamat IP laptop secara manual. Web Client hanya mengizinkan aksi peserta, memeriksa Origin browser, dan tidak menyediakan endpoint file/database.

## Alur demo (presentasi)
Admin login → **+ Buat Room** → **Tambah Barang** (nama, foto, deskripsi, harga awal, kelipatan, durasi) → peserta daftar (saldo awal sendiri) & **Join Room** →
ruang tunggu + chat → Admin buka **Detail** lalu **Mulai Lelang** → peserta otomatis masuk Live Auction → **Ajukan Bid** (saldo ditahan, penawar kalah dilepas) →
timer habis / Admin **Akhiri** → hasil pemenang (saldo dipotong) → menu **Riwayat** di Admin dan Peserta.

## Aturan penting
- **Saldo**: saldo awal ditetapkan peserta saat registrasi. Peserta dapat menambah saldo melalui top-up ketika tidak berada di room; top-up dikunci saat bergabung dan setelah lelang selesai sampai peserta benar-benar keluar room. Tidak ada persetujuan Admin untuk top-up. Saldo disimpan sebagai TEXT desimal + `int` Python → nominal sangat besar tetap presisi (maks. 1000 digit); JS memakai BigInt.
- **Hold**: hanya penawar tertinggi yang dananya ditahan; dikalahkan → dilepas; menaikkan bid sendiri → hanya selisih; menang → dipotong; batal → dilepas.
- **Bid bersamaan**: bid diserialkan (kunci server + transaksi SQLite `BEGIN IMMEDIATE`); lelang selesai **tepat sekali**.
- **Timer**: durasi dihitung server (`end_epoch` di database); Client menampilkan sisa waktu dari server. Server mati → lelang lanjut setelah server hidup (yang sudah lewat waktu diselesaikan saat start).
- Peserta hanya bisa berada di **satu room aktif** pada satu waktu. Login baru pada akun yang sama mengambil alih sesi lama (agar sambung ulang tidak tertahan).
- Durasi lelang 30 detik–24 jam; harga awal/kelipatan ≤ Rp10^15.

## Database (SQLite, `database/auction.db`)
`admin`, `users` (`bal`,`hold` = saldo & tahan presisi; `balance`,`held` = kolom lama), `rooms` (+`start_epoch`,`end_epoch`,`final_price_txt`), `items`, `room_participants`,
`bids` (`amount_txt`), `chat_messages` (+`sender_role`), `balance_transactions` (INITIAL/HOLD/RELEASE/CHARGE + `bal_after`,`hold_after`,`note`), **`auction_results`** (hasil & pemenang per lelang).
Migrasi (`server/migrations.py`) memakai `ALTER TABLE ADD COLUMN`, tidak menghapus data, aman dijalankan berulang (diuji di `tests/test_migration.py`).

## Pengujian
Setiap suite dijalankan pada database bersih; skrip `test_final.py` dan `ui_test_final.py` menyalakan/mematikan server sendiri.
```
python tests/test_migration.py                       # migrasi
python -m server.main &  python tests/smoke_test.py  # (juga test_stage4.py, test_stage5.py, ui_test_stage4.py, ui_test_stage5.py)
python tests/test_final.py                           # 65 cek multi-client + restart server + keamanan
python tests/ui_test_final.py <folder_screenshot>    # 26 cek UI end-to-end + screenshot
python tests/web_client_test.py                      # integrasi Web Client pada DB/port sementara
python tests/web_client_ui_test.py                   # browser HP, chat, bid, dan ukuran layar
```

Untuk persiapan hosting, lihat [docs/RENDER.md](docs/RENDER.md).

## Keterbatasan (jujur)
- Jendela PyWebView native **belum dibuka** di lingkungan pengembangan (tanpa layar). UI diuji di Chromium headless memakai kelas `Api` yang sama (`client/bridge.py`) ke server TCP asli. Coba `python -m server.admin` / `python -m client.app` di komputer Anda.
- Komunikasi **tidak dienkripsi** (TCP polos): password dikirim apa adanya lewat jaringan (di database tersimpan hash scrypt). Gunakan hanya di LAN tepercaya; TLS belum dibuat. Belum ada pembatasan percobaan login (anti brute-force).
- Web Client menggunakan HTTP/WebSocket tanpa TLS untuk demo jaringan lokal; gunakan hanya pada Wi-Fi/hotspot tepercaya. Jangan meneruskan port ke Internet.
- Web Client diuji di Chromium headless pada 390×844, 1280×720, dan 1366×768; perangkat Android/Chrome fisik serta koneksi Wi-Fi eksternal belum diuji dari lingkungan ini.
- Tidak ada perpanjangan waktu otomatis (anti-sniping) maupun hak Admin mengubah saldo (sesuai aturan).

## Hosting online dan share room

Bagian ini berlaku untuk production dan menggantikan petunjuk LAN di atas.

Arsitektur: Browser -> HTTPS/WSS (Caddy) -> `server.web` -> TCP 127.0.0.1 -> logika lelang -> SQLite.

Butuh VPS (atau layanan dengan proses persisten, WebSocket, dan disk persisten). Shared hosting PHP biasa tidak cocok.

### Deploy (Ubuntu)
1. Arahkan DNS domain ke IP VPS. Pasang Python 3, python3-venv, dan Caddy.
2. `sudo useradd -r auction`, salin proyek ke `/opt/auction`, lalu di folder itu: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`.
3. Salin `.env.example` ke `/etc/auction.env` (chmod 600), isi domain dan password Admin (minimal 12 karakter).
4. Pindahkan data lama (saat aplikasi mati): `auction.db` ke `/var/lib/auction/`, foto ke `/var/lib/auction/uploads/`, lalu `chown -R auction: /var/lib/auction`.
5. Salin `deploy/auction.service` ke `/etc/systemd/system/`, lalu `systemctl enable --now auction`.
6. Salin `deploy/Caddyfile` ke `/etc/caddy/Caddyfile` (ganti domain), lalu `systemctl reload caddy`. HTTPS dan WSS otomatis.
7. Firewall: buka hanya 22, 80, 443.

### Admin Desktop dari jarak jauh
Buka tunnel terenkripsi: `ssh -L 5555:127.0.0.1:5555 user@server`, lalu di Admin Desktop isi IP `127.0.0.1` port `5555`.

### Membagikan room
Admin: Room Lelang -> Bagikan Room -> Buat tautan -> salin, QR, atau WhatsApp.
Peserta: buka tautan -> daftar/masuk -> konfirmasi gabung.

### Development lokal
`python -m server.web` dan `python -m server.admin`, tanpa `AUCTION_PUBLIC_BASE_URL`.

### Backup dan restore
Backup: `sqlite3 /var/lib/auction/auction.db ".backup backup.db"` dan salin folder `uploads`.
Restore: hentikan service, hapus `auction.db-wal` dan `auction.db-shm`, ganti `auction.db`, kembalikan `uploads`, jalankan lagi.

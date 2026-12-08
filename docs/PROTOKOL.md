# Protokol TCP – Auction Room

Transport: TCP persisten, satu pesan = satu baris JSON (UTF-8) diakhiri `\n`. Batas satu baris 10 MB (lebih dari itu koneksi diputus).
Semua nominal uang dikirim sebagai **string angka** (presisi penuh); `start_price`, `bid_step`, `duration_sec` berupa angka.
Identitas pengirim **selalu** diambil dari sesi login di server; field `username`/`user_id` di request diabaikan.

```
REQUEST : {"type":"REQUEST","id":12,"action":"PLACE_BID","data":{...}}
RESPONSE: {"type":"RESPONSE","id":12,"action":"PLACE_BID","status":"SUCCESS|ERROR","message":"...","code":"(opsional)","data":{...}}
EVENT   : {"type":"EVENT","event":"NEW_BID","data":{...}}            <- broadcast server, tanpa id
```
`id` dicocokkan Client untuk memasangkan response; event tidak punya `id`.

## Request
| Action | Pemanggil | data | Hasil / catatan |
|---|---|---|---|
| REGISTER | siapa saja | `username` (3-30: huruf/angka/._-), `password` (4-100), `balance` (string angka bulat ≥1) | Saldo awal ditetapkan sekali; tak bisa diubah. Username unik (tak peduli huruf besar/kecil), tak boleh sama dengan akun Admin |
| LOGIN | siapa saja | `username`, `password`, `role` (`user`/`admin`) | `data`: role, username, (peserta) `balance`,`held`,`available`, `active_room`. Login baru mengambil alih sesi lama akun yang sama |
| GET_BALANCE | peserta | – | `balance`, `held`, `available` |
| GET_ROOMS | login | – | daftar room + `display` (Menunggu Barang/Menunggu Peserta/Siap Dimulai/Berlangsung/Selesai), `joined`, info barang |
| CREATE_ROOM | Admin | `name` | `room_id` |
| ADD_ITEM | Admin | `room_id,name,description,start_price,bid_step,duration_sec(30..86400),photo_b64?` | foto PNG/JPG/GIF/WEBP ≤5 MB; harga ≤ Rp10^15 |
| DELETE_ROOM | Admin | `room_id` | hanya room belum mulai |
| GET_DASHBOARD | Admin | – | ringkasan statistik |
| GET_PHOTO | login | `room_id` | `mime`,`photo_b64` |
| JOIN_ROOM | peserta | `room_id` | response `code: JOIN_ROOM_SUCCESS`, `data` = state ruang. Ditolak: room berlangsung/selesai, sudah terdaftar, sudah ada di room aktif lain |
| LEAVE_ROOM | peserta | `room_id` | sebelum mulai: keluar; room selesai: kembali ke dashboard; saat berlangsung: ditolak |
| GET_PARTICIPANTS | Admin / anggota room | `room_id` | peserta + status online (+ saldo untuk Admin) |
| GET_ROOM_STATE | Admin / anggota room | `room_id` | `room,item,participants,count,auction{highest,leader,min_bid,remaining_ms,bids[30]},result` |
| START_AUCTION | Admin | `room_id` | syarat: ada barang & ≥1 peserta. Timer dimulai di server |
| PLACE_BID | peserta | `room_id`, `amount` (string) | sukses `code: BID_ACCEPTED`; ditolak `code: BID_REJECTED` + alasan |
| END_AUCTION | Admin | `room_id` | akhiri; pemenang = bid tertinggi |
| CANCEL_AUCTION | Admin | `room_id` | batal; semua hold dilepas, tanpa pemenang |
| SEND_MESSAGE | Admin / anggota room | `room_id`, `message` (≤500) | pengirim dari sesi; ditolak bila room selesai |
| GET_CHAT_HISTORY | Admin / anggota room | `room_id` | ≤300 pesan terakhir, urut waktu |
| GET_AUCTION_HISTORY | login | – | Admin: semua room; peserta: room yang diikuti + `my_result` (WIN/LOSE/NO_WINNER/CANCELLED/ONGOING), `my_last_bid` |
| GET_BID_HISTORY | Admin / anggota room | `room_id` | seluruh bid urut waktu |
| GET_BALANCE_HISTORY | login | (Admin) `username?` | transaksi saldo: INITIAL, HOLD, RELEASE, CHARGE + saldo/hold setelahnya. Peserta hanya melihat miliknya |

Aturan bid (semua divalidasi server, dalam satu transaksi): lelang RUNNING & waktu belum habis; peserta terdaftar; `amount` ≥ (harga tertinggi atau harga awal) + kelipatan; `(amount - harga_awal) % kelipatan == 0`; saldo tersedia ≥ tambahan yang harus ditahan.

## Event broadcast
| Event | Penerima | data |
|---|---|---|
| PARTICIPANT_JOINED / PARTICIPANT_LEFT | anggota room + Admin | `room_id,username,count` |
| PARTICIPANT_PRESENCE | anggota room + Admin | `room_id,username,online` (koneksi putus/tersambung) |
| ROOM_STATUS_CHANGED | semua yang login | `room_id,status,participants,display` atau `deleted:true` (tanpa nama peserta) |
| AUCTION_STARTED | anggota room + Admin | `room_id,room_name,item,started_at,auction{remaining_ms,min_bid,...}` |
| NEW_BID | anggota room + Admin | `room_id,bid_id,username,amount,min_bid,bid_count,remaining_ms,created_at` |
| BALANCE_UPDATED | hanya pemilik saldo | `balance,held,available` |
| NEW_MESSAGE | anggota room + Admin | `id,room_id,sender,role(user/admin/system),message,created_at` |
| AUCTION_ENDED | anggota room + Admin | `room_id,outcome(WINNER/NO_WINNER/CANCELLED),reason(TIMER/ADMIN/CANCEL),winner,final_price,total_bids` |
| AUCTION_WINNER | anggota room + Admin | `room_id,winner,final_price,item_name` (hanya bila ada pemenang) |
| DISCONNECTED | lokal (Client) | dibuat Client sendiri saat koneksi putus |

Urutan event bid konsisten karena bid + broadcast diserialkan di server; Client menolak `NEW_BID` dengan `bid_id` lebih lama dari yang sudah diketahui.

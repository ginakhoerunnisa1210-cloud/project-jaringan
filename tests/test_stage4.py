"""Tes Tahap 4 (lapisan TCP/server). Jalankan server dulu: python tests/test_stage4.py [ip]"""
import sys, os, uuid, base64, sqlite3, glob
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from client.network import NetworkClient
from shared import config

host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
b64 = lambda b: base64.b64encode(b).decode()
def sql(q, *a):
    c = sqlite3.connect(config.DB_PATH); r = c.execute(q, a).fetchall(); c.commit(); c.close(); return r
files = lambda: set(glob.glob(os.path.join(config.UPLOAD_DIR, "*")))
fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)

A = NetworkClient(); A.connect(host, config.SERVER_PORT)
A.request("LOGIN", {"username": config.DEFAULT_ADMIN[0], "password": config.DEFAULT_ADMIN[1], "role": "admin"})
U = NetworkClient(); U.connect(host, config.SERVER_PORT)
un = "p_" + uuid.uuid4().hex[:6]
U.request("REGISTER", {"username": un, "password": "Rahasia1!", "balance": "1000000"}); U.request("LOGIN", {"username": un, "password": "Rahasia1!", "balance": "1000000"})
mk = lambda n: A.request("CREATE_ROOM", {"name": n})["data"]["room_id"]
item = lambda rid, **kw: {**dict(room_id=rid, name="Headphone Wireless", description="Kondisi baik", start_price=300000, bid_step=10000, duration_sec=300), **kw}
r1, r2, r3 = mk("R1"), mk("R2"), mk("R3")
f0 = files()

# --- hanya Admin ---
check("peserta tidak bisa ADD_ITEM", U.request("ADD_ITEM", item(r1, photo_b64=b64(PNG)))["status"] == "ERROR")
check("peserta tidak bisa DELETE_ROOM", U.request("DELETE_ROOM", {"room_id": r1})["status"] == "ERROR")
check("peserta tidak bisa GET_DASHBOARD", U.request("GET_DASHBOARD")["status"] == "ERROR")
check("tidak ada barang/file tersimpan dari peserta", sql("SELECT COUNT(*) FROM items")[0][0] == 0 and files() == f0)

# --- validasi server ---
bad = {"harga awal negatif": item(r1, start_price=-1), "kelipatan 0": item(r1, bid_step=0), "durasi 10 detik": item(r1, duration_sec=10),
       "nama kosong": item(r1, name="  "), "harga bukan angka": item(r1, start_price="abc"), "room tidak ada": item(99999),
       "foto bukan gambar": item(r1, photo_b64=b64(b"ini bukan gambar")), "base64 rusak": item(r1, photo_b64="%%%"),
       "foto > 5MB": item(r1, photo_b64=b64(b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024 + 10)))}
for k, v in bad.items(): check("ditolak: " + k, A.request("ADD_ITEM", v)["status"] == "ERROR")
check("validasi gagal tidak meninggalkan data/file", sql("SELECT COUNT(*) FROM items")[0][0] == 0 and files() == f0)

# --- tambah barang valid ---
r = A.request("ADD_ITEM", item(r1, photo_b64=b64(PNG)))
check("ADD_ITEM dengan foto berhasil", r["status"] == "SUCCESS")
row = sql("SELECT name,description,photo_path,start_price,bid_step,duration_sec FROM items WHERE room_id=?", r1)[0]
check("data barang tersimpan di SQLite", row[0] == "Headphone Wireless" and row[3:] == (300000, 10000, 300))
path = os.path.join(config.UPLOAD_DIR, os.path.basename(row[2])) if row[2] else ""
check("foto tersimpan di assets/uploads & identik", row[2].startswith("assets/uploads/") and open(path, "rb").read() == PNG)
check("status room menjadi Siap Dimulai", sql("SELECT status FROM rooms WHERE id=?", r1)[0][0] == "READY")
check("barang kedua di room sama ditolak", A.request("ADD_ITEM", item(r1))["status"] == "ERROR")
check("ADD_ITEM tanpa foto berhasil", A.request("ADD_ITEM", item(r2, name="Jam Tangan"))["status"] == "SUCCESS")
rooms = {x["id"]: x for x in A.request("GET_ROOMS")["data"]["rooms"]}
check("GET_ROOMS memuat info barang", rooms[r1]["item"] == "Headphone Wireless" and rooms[r1]["has_photo"] == 1 and rooms[r2]["has_photo"] == 0)
ph = U.request("GET_PHOTO", {"room_id": r1})
check("GET_PHOTO mengembalikan foto yang sama", ph["status"] == "SUCCESS" and base64.b64decode(ph["data"]["photo_b64"]) == PNG)
check("GET_PHOTO room tanpa foto -> ERROR", U.request("GET_PHOTO", {"room_id": r2})["status"] == "ERROR")

# --- dashboard & hapus ---
d = A.request("GET_DASHBOARD")["data"]
check("dashboard sesuai database", d["total_rooms"] == sql("SELECT COUNT(*) FROM rooms")[0][0] and d["ready"] == sql("SELECT COUNT(*) FROM rooms WHERE status='READY'")[0][0] and d["waiting"] == sql("SELECT COUNT(*) FROM rooms WHERE status='WAITING'")[0][0] and d["ready"] >= 2 and d["online"] >= 1)
sql("UPDATE rooms SET status='RUNNING' WHERE id=?", r3)
check("ADD_ITEM ke room berlangsung ditolak", A.request("ADD_ITEM", item(r3))["status"] == "ERROR")
check("DELETE_ROOM room berlangsung ditolak", A.request("DELETE_ROOM", {"room_id": r3})["status"] == "ERROR")
sql("UPDATE rooms SET status='WAITING' WHERE id=?", r3)
check("hapus room + file foto + item", A.request("DELETE_ROOM", {"room_id": r1})["status"] == "SUCCESS" and not os.path.exists(path)
      and sql("SELECT COUNT(*) FROM items WHERE room_id=?", r1)[0][0] == 0)
check("hapus room tak ada ditolak", A.request("DELETE_ROOM", {"room_id": 99999})["status"] == "ERROR")
for r in (r2, r3): A.request("DELETE_ROOM", {"room_id": r})
check("folder uploads kembali bersih", files() == f0)
print(f"\nHasil: {'SEMUA LULUS' if not fails else 'GAGAL: ' + str(fails)}"); sys.exit(1 if fails else 0)

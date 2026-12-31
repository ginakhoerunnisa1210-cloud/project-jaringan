"""Tes Tahap 5 (multi-client ke satu server TCP). Jalankan server dulu: python tests/test_stage5.py [ip]"""
import sys, os, uuid, time, socket, sqlite3
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from client.network import NetworkClient
from shared import config

host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)
def sql(q, *a):
    c = sqlite3.connect(config.DB_PATH); r = c.execute(q, a).fetchall(); c.commit(); c.close(); return r

class Peer:
    def __init__(self):
        self.events = []; self.net = NetworkClient(on_event=self.events.append); self.net.connect(host, config.SERVER_PORT)
    def req(self, a, d=None): return self.net.request(a, d or {})
    def login(self, u, p="Rahasia1!", role="user"): return self.req("LOGIN", {"username": u, "password": p, "role": role})
    def got(self, ev, pred=lambda d: True, t=3):
        end = time.time() + t
        while time.time() < end:
            if any(e["event"] == ev and pred(e["data"]) for e in self.events): return True
            time.sleep(0.05)
        return False
    def has(self, *names): return any(e["event"] in names for e in self.events)
    def drop(self):          # simulasi koneksi putus mendadak
        try: self.net.sock.shutdown(socket.SHUT_RDWR)
        except OSError: pass

sfx = uuid.uuid4().hex[:5]; N = {k: f"{k}_{sfx}" for k in "abcd"}
adm = Peer(); adm.login(config.DEFAULT_ADMIN[0], config.DEFAULT_ADMIN[1], "admin")
for n in N.values(): Peer().req("REGISTER", {"username": n, "password": "Rahasia1!", "balance": "1000000"})
mk = lambda n: adm.req("CREATE_ROOM", {"name": n})["data"]["room_id"]
def item(rid, name): return adm.req("ADD_ITEM", dict(room_id=rid, name=name, description="Kondisi baik", start_price=300000, bid_step=10000, duration_sec=300))
R1, R2, R3, R4, R5, R6 = (mk(f"Room{i}") for i in range(1, 7))
for r, n in ((R1, "Laptop"), (R2, "Kamera"), (R4, "Jam"), (R6, "Tas")): item(r, n)      # R3 sengaja tanpa barang
sql("UPDATE rooms SET status='RUNNING' WHERE id=?", R4); sql("UPDATE rooms SET status='FINISHED' WHERE id=?", R5)
members = lambda rid: [r[0] for r in sql("SELECT u.username FROM room_participants p JOIN users u ON u.id=p.user_id WHERE p.room_id=?", rid)]

A, B, C, D = Peer(), Peer(), Peer(), Peer()
# 1-2 login & daftar room
r = A.login(N["a"]); check("1. peserta berhasil login (saldo dari server)", r["status"] == "SUCCESS" and int(r["data"]["available"]) == config.DEFAULT_BALANCE and r["data"]["active_room"] is None)
for p, k in ((B, "b"), (C, "c"), (D, "d")): p.login(N[k])
rooms = {x["id"]: x for x in A.req("GET_ROOMS")["data"]["rooms"]}
check("2. peserta melihat daftar room + status dari database", rooms[R1]["display"] == "Menunggu Peserta" and rooms[R3]["display"] == "Menunggu Barang"
      and rooms[R4]["display"] == "Berlangsung" and rooms[R5]["display"] == "Selesai" and rooms[R1]["joined"] == 0)
# C masuk R2 lebih dulu (untuk uji isolasi room); identitas dipalsukan lewat data request
r = C.req("JOIN_ROOM", {"room_id": R2, "username": N["a"], "user_id": 1})
check("   identitas diambil dari sesi, bukan dari request (anti-spoof)", r["status"] == "SUCCESS" and members(R2) == [N["c"]])
# 3-4 join
r = A.req("JOIN_ROOM", {"room_id": R1})
check("3. peserta berhasil join (JOIN_ROOM_SUCCESS + data ruang tunggu)", r["status"] == "SUCCESS" and r.get("code") == "JOIN_ROOM_SUCCESS"
      and r["data"]["item"]["name"] == "Laptop" and [p["username"] for p in r["data"]["participants"]] == [N["a"]])
check("   status room menjadi Siap Dimulai", {x["id"]: x for x in A.req("GET_ROOMS")["data"]["rooms"]}[R1]["display"] == "Siap Dimulai")
check("4. join dua kali ditolak, tidak ada duplikasi", A.req("JOIN_ROOM", {"room_id": R1})["status"] == "ERROR" and members(R1) == [N["a"]])
check("   peserta tak bisa ikut 2 room sekaligus", A.req("JOIN_ROOM", {"room_id": R2})["status"] == "ERROR" and N["a"] not in members(R2))
# 5-7 penolakan
check("5. join room berlangsung ditolak", B.req("JOIN_ROOM", {"room_id": R4})["status"] == "ERROR" and members(R4) == [])
check("6. join room selesai ditolak", B.req("JOIN_ROOM", {"room_id": R5})["status"] == "ERROR" and members(R5) == [])
check("   join room tidak ada / ID rusak ditolak", B.req("JOIN_ROOM", {"room_id": 9999})["status"] == "ERROR" and B.req("JOIN_ROOM", {"room_id": "x"})["status"] == "ERROR")
check("7. sesi Admin tidak bisa JOIN_ROOM", adm.req("JOIN_ROOM", {"room_id": R6})["status"] == "ERROR" and members(R6) == [])
check("   akun Admin tidak bisa login sebagai peserta", Peer().login(config.DEFAULT_ADMIN[0], config.DEFAULT_ADMIN[1], "user")["status"] == "ERROR")
check("   username 'Admin' / duplikat beda huruf ditolak saat registrasi", Peer().req("REGISTER", {"username": "Admin", "password": "Rahasia1!", "balance": "1000000"})["status"] == "ERROR"
      and Peer().req("REGISTER", {"username": N["a"].upper(), "password": "Rahasia1!", "balance": "1000000"})["status"] == "ERROR")
# 8 real-time
C.events.clear(); D.events.clear()
check("8. B join -> A langsung menerima PARTICIPANT_JOINED", B.req("JOIN_ROOM", {"room_id": R1})["status"] == "SUCCESS"
      and A.got("PARTICIPANT_JOINED", lambda d: d["username"] == N["b"] and d["count"] == 2 and d["room_id"] == R1))
check("   daftar peserta (GET_PARTICIPANTS) memuat A dan B", [p["username"] for p in A.req("GET_PARTICIPANTS", {"room_id": R1})["data"]["participants"]] == [N["a"], N["b"]])
check("   Admin juga menerima event + melihat saldo peserta", adm.got("PARTICIPANT_JOINED", lambda d: d["username"] == N["b"]) and "available" in adm.req("GET_PARTICIPANTS", {"room_id": R1})["data"]["participants"][0])
check("   peserta tanpa room menerima ROOM_STATUS_CHANGED (jumlah saja)", D.got("ROOM_STATUS_CHANGED", lambda d: d["room_id"] == R1 and d["participants"] == 2 and "username" not in d))
# 9 isolasi
check("9. peserta room lain tidak menerima event room R1", not C.has("PARTICIPANT_JOINED", "PARTICIPANT_LEFT", "PARTICIPANT_PRESENCE", "AUCTION_STARTED") and not D.has("PARTICIPANT_JOINED"))
check("   peserta lain tidak bisa melihat daftar peserta room R1", all(p.req(a, {"room_id": R1})["status"] == "ERROR" for p in (C, D) for a in ("GET_PARTICIPANTS", "GET_ROOM_STATE")))
# keluar room
check("   LEAVE_ROOM -> PARTICIPANT_LEFT hanya ke room sama", D.req("JOIN_ROOM", {"room_id": R2})["status"] == "SUCCESS" and C.got("PARTICIPANT_JOINED", lambda d: d["username"] == N["d"])
      and D.req("LEAVE_ROOM", {"room_id": R2})["status"] == "SUCCESS" and C.got("PARTICIPANT_LEFT", lambda d: d["username"] == N["d"]) and members(R2) == [N["c"]] and not A.has("PARTICIPANT_LEFT"))
check("   peserta yang keluar bisa join room lain", D.req("JOIN_ROOM", {"room_id": R6})["status"] == "SUCCESS")
# reconnect (R2, masih menunggu)
C.drop(); check("11. koneksi C putus -> Admin menerima PARTICIPANT_PRESENCE offline", adm.got("PARTICIPANT_PRESENCE", lambda d: d["username"] == N["c"] and d["online"] is False))
time.sleep(0.4); C2 = Peer(); r = C2.login(N["c"])
check("    login ulang memulihkan keanggotaan (active_room)", r["status"] == "SUCCESS" and r["data"]["active_room"] == R2)
check("    tidak ada duplikasi peserta setelah reconnect", members(R2) == [N["c"]] and C2.req("GET_PARTICIPANTS", {"room_id": R2})["data"]["count"] == 1
      and C2.req("JOIN_ROOM", {"room_id": R2})["status"] == "ERROR" and members(R2) == [N["c"]])
C3 = Peer(); r = C3.login(N["c"]); time.sleep(0.3)
check("    login ganda berbagi sesi lintas Client, tetap 1 peserta", r["status"] == "SUCCESS"
      and r["data"]["active_room"] == R2 and members(R2) == [N["c"]]
      and C2.req("GET_ROOMS")["status"] == "SUCCESS")
# 10 mulai lelang
R_EMPTY = mk("Kosong"); item(R_EMPTY, "Tas Kosong")
check("10a. START tanpa barang ditolak", adm.req("START_AUCTION", {"room_id": R3})["status"] == "ERROR")
check("    START tanpa peserta ditolak", adm.req("START_AUCTION", {"room_id": R_EMPTY})["status"] == "ERROR")
check("    peserta tak bisa START", A.req("START_AUCTION", {"room_id": R1})["status"] == "ERROR" and sql("SELECT status FROM rooms WHERE id=?", R1)[0][0] == "READY")
for p in (A, B, C3, D): p.events.clear()
r = adm.req("START_AUCTION", {"room_id": R1})
check("    Admin START_AUCTION berhasil, status RUNNING + started_at", r["status"] == "SUCCESS" and sql("SELECT status FROM rooms WHERE id=?", R1)[0][0] == "RUNNING" and bool(sql("SELECT started_at FROM rooms WHERE id=?", R1)[0][0]))
check("    semua peserta R1 menerima AUCTION_STARTED (+info barang)", all(p.got("AUCTION_STARTED", lambda d: d["room_id"] == R1 and d["item"]["name"] == "Laptop") for p in (A, B)))
check("    peserta room lain TIDAK menerima AUCTION_STARTED", not C3.has("AUCTION_STARTED") and not D.has("AUCTION_STARTED"))
check("    START dua kali / join setelah mulai / keluar saat berlangsung ditolak", adm.req("START_AUCTION", {"room_id": R1})["status"] == "ERROR"
      and D.req("JOIN_ROOM", {"room_id": R1})["status"] == "ERROR" and A.req("LEAVE_ROOM", {"room_id": R1})["status"] == "ERROR")
# reconnect saat berlangsung
B.drop(); time.sleep(0.4); B2 = Peer(); r = B2.login(N["b"])
check("11b. reconnect saat lelang berlangsung: active_room pulih, status RUNNING, tanpa duplikasi",
      r["data"]["active_room"] == R1 and B2.req("GET_ROOM_STATE", {"room_id": R1})["data"]["room"]["status"] == "RUNNING" and sorted(members(R1)) == sorted([N["a"], N["b"]]))
check("    A melihat B offline lalu online lagi", A.got("PARTICIPANT_PRESENCE", lambda d: d["username"] == N["b"] and d["online"] is False) and A.got("PARTICIPANT_PRESENCE", lambda d: d["username"] == N["b"] and d["online"] is True))
# hapus room berisi peserta
adm.req("DELETE_ROOM", {"room_id": R2})
check("    hapus room: peserta menerima ROOM_STATUS_CHANGED(deleted), data peserta ikut terhapus", C3.got("ROOM_STATUS_CHANGED", lambda d: d.get("deleted") and d["room_id"] == R2) and members(R2) == [])
print(f"\nHasil: {'SEMUA LULUS' if not fails else 'GAGAL: ' + str(fails)}"); sys.exit(1 if fails else 0)

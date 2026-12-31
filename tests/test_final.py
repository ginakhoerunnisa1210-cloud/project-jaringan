"""Tes menyeluruh (multi-client, satu server TCP). Skrip ini mengelola server sendiri (termasuk mematikan paksa & menghidupkan lagi).
Jalankan:  python tests/test_final.py     (DB & upload dikosongkan di awal)"""
import sys, os, time, glob, json, socket, sqlite3, subprocess, threading, uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from client.network import NetworkClient
from shared import config
PORT = config.SERVER_PORT; LOG = open("/tmp/final_srv.log", "w"); fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)
def sql(q, *a):
    c = sqlite3.connect(config.DB_PATH); r = c.execute(q, a).fetchall(); c.commit(); c.close(); return r
def start_server():
    p = subprocess.Popen([sys.executable, "-u", "-m", "server.main"], cwd=config.BASE_DIR, stdout=LOG, stderr=subprocess.STDOUT)
    for _ in range(80):
        try: socket.create_connection(("127.0.0.1", PORT), 0.3).close(); return p
        except OSError: time.sleep(0.1)
    raise RuntimeError("server tidak bisa start")
class Peer:
    def __init__(self): self.events = []; self.net = NetworkClient(on_event=self.events.append); self.net.connect("127.0.0.1", PORT)
    def req(self, a, d=None): return self.net.request(a, d or {})
    def login(self, u, role="user", p="Rahasia1!"): return self.req("LOGIN", {"username": u, "password": p, "role": role})
    def got(self, ev, pred=lambda d: True, t=3):
        end = time.time() + t
        while time.time() < end:
            if any(e["event"] == ev and pred(e["data"]) for e in self.events): return True
            time.sleep(0.05)
        return False
    def has(self, *names, room=None): return any(e["event"] in names and (room is None or e["data"].get("room_id") == room) for e in self.events)
    def drop(self):
        try: self.net.sock.shutdown(socket.SHUT_RDWR)
        except OSError: pass
def money(k): r = sql("SELECT bal,hold FROM users WHERE username=?", NAME[k])[0]; return int(r[0]), int(r[1])
def invariants():
    ok = all(0 <= int(h) <= int(b) for b, h in sql("SELECT bal,hold FROM users"))
    held = sum(int(h) for (h,) in sql("SELECT hold FROM users"))
    lead = sum(int(sql("SELECT amount_txt FROM bids WHERE room_id=? ORDER BY id DESC LIMIT 1", r)[0][0]) for (r,) in sql("SELECT id FROM rooms WHERE status='RUNNING'") if sql("SELECT 1 FROM bids WHERE room_id=?", r))
    return ok and held == lead

for f in glob.glob(config.DB_PATH + "*") + glob.glob(os.path.join(config.UPLOAD_DIR, "*")): os.remove(f)
import atexit; srv = start_server(); atexit.register(lambda: srv.kill()); sfx = uuid.uuid4().hex[:4]; NAME = {k: f"{k}_{sfx}" for k in "abcdefgh"}
adm = Peer(); adm.login(config.DEFAULT_ADMIN[0], "admin", config.DEFAULT_ADMIN[1])

# ================= 1-2. REGISTRASI & SALDO AWAL =================
anon = Peer(); invalid = [None, "0", "-5", "12.5", "1e6", "abc", "", "١٢٣", 1000.5, -5, True, [1], {"x": 1}]
rej = []
for v in invalid:
    pl = {"username": NAME["a"], "password": "Rahasia1!"}
    if v is not None: pl["balance"] = v
    rej.append(anon.req("REGISTER", pl)["status"] == "ERROR")
check("1. registrasi tanpa/dengan saldo tidak valid (0, negatif, desimal, huruf, float, bool, list) ditolak", all(rej) and sql("SELECT COUNT(*) FROM users")[0][0] == 0)
for k, v in (("a", "1000000"), ("b", "1000000"), ("c", "300000"), ("d", "1000000"), ("e", "1000000"), ("f", "1000000"), ("g", "1000000"), ("h", "123456789012345678901234567890123456789")):
    anon.req("REGISTER", {"username": NAME[k], "password": "Rahasia1!", "balance": v})
check("2. saldo awal tersimpan di database (+ transaksi INITIAL)", sql("SELECT bal,hold FROM users WHERE username=?", NAME["a"]) == [("1000000", "0")]
      and sql("SELECT kind,amount_txt FROM balance_transactions t JOIN users u ON u.id=t.user_id WHERE u.username=?", NAME["c"]) == [("INITIAL", "300000")])
check("   nominal sangat besar (39 digit) tersimpan presisi", Peer().login(NAME["h"])["data"]["available"] == "123456789012345678901234567890123456789")
check("   registrasi ulang username sama dengan saldo lain ditolak, saldo tetap", anon.req("REGISTER", {"username": NAME["a"], "password": "Rahasia1!", "balance": "5"})["status"] == "ERROR" and money("a") == (1000000, 0))
check("   endpoint manipulasi saldo lain tetap ditolak", all(p.req(a, {"username": NAME["a"], "amount": "999", "balance": "999"})["status"] == "ERROR" for p in (adm, Peer()) for a in ("SET_BALANCE", "UPDATE_BALANCE")))
check("   TOP_UP hanya tersedia untuk peserta yang sudah login", adm.req("TOP_UP", {"amount": "999", "idempotency_key": str(uuid.uuid4())})["status"] == "ERROR"
      and Peer().req("TOP_UP", {"amount": "999", "idempotency_key": str(uuid.uuid4())})["status"] == "ERROR")
check("   password tersimpan sebagai hash (bukan teks asli)", all("Rahasia1!" not in h and "$" in h for (h,) in sql("SELECT password_hash FROM users")))

# ================= 3. LOGIN, ROOM, BARANG, JOIN =================
A, B, C, D = Peer(), Peer(), Peer(), Peer()
check("3. login Admin & peserta berhasil", all(p.login(NAME[k])["status"] == "SUCCESS" for p, k in ((A, "a"), (B, "b"), (C, "c"), (D, "d"))))
mk = lambda n, dur=600: adm.req("CREATE_ROOM", {"name": n})["data"]["room_id"]
def item(rid, name, dur=600): return adm.req("ADD_ITEM", dict(room_id=rid, name=name, description="Kondisi baik", start_price=300000, bid_step=10000, duration_sec=dur))["status"] == "SUCCESS"
R1, R2, R3, R4, R5 = (mk(f"Room{i}") for i in range(1, 6))
check("4. Admin membuat 5 room & menambah barang", all(item(r, n, d) for r, n, d in ((R1, "Laptop", 600), (R2, "Kamera", 600), (R3, "Jam", 600), (R4, "Tas", 600), (R5, "Sepatu", 30))))
for p in (A, B, C): p.req("JOIN_ROOM", {"room_id": R1})
D.req("JOIN_ROOM", {"room_id": R2})
check("5. peserta join room (3 di R1, 1 di R2)", sorted(r[0] for r in sql("SELECT u.username FROM room_participants p JOIN users u ON u.id=p.user_id WHERE room_id=?", R1)) == sorted([NAME["a"], NAME["b"], NAME["c"]]))

# ================= 6. LIVE CHAT =================
for p in (B, C, D, adm): p.events.clear()
r = A.req("SEND_MESSAGE", {"room_id": R1, "message": "Saya ikut menawar.", "sender": NAME["b"], "username": NAME["b"], "role": "admin"})
check("6. chat: pesan peserta tersimpan di DB dengan identitas dari sesi (sender dipalsukan diabaikan)", r["status"] == "SUCCESS"
      and sql("SELECT sender,sender_role,message FROM chat_messages WHERE room_id=? AND sender_role='user'", R1) == [(NAME["a"], "user", "Saya ikut menawar.")])
check("   chat real-time ke peserta se-room & Admin (NEW_MESSAGE)", B.got("NEW_MESSAGE", lambda d: d["sender"] == NAME["a"] and d["message"] == "Saya ikut menawar." and d["created_at"]) and C.got("NEW_MESSAGE") and adm.got("NEW_MESSAGE", lambda d: d["room_id"] == R1))
check("   chat antar-room terpisah (peserta R2 tidak menerima chat R1)", not D.has("NEW_MESSAGE", room=R1))
check("   Admin dapat mengirim chat (pengirim 'Admin')", adm.req("SEND_MESSAGE", {"room_id": R1, "message": "Selamat datang!"})["status"] == "SUCCESS" and B.got("NEW_MESSAGE", lambda d: d["sender"] == "Admin" and d["role"] == "admin"))
check("   peserta non-anggota tidak bisa kirim/baca chat room lain", D.req("SEND_MESSAGE", {"room_id": R1, "message": "x"})["status"] == "ERROR" and D.req("GET_CHAT_HISTORY", {"room_id": R1})["status"] == "ERROR")
check("   pesan kosong / >500 karakter ditolak", A.req("SEND_MESSAGE", {"room_id": R1, "message": "   "})["status"] == "ERROR" and A.req("SEND_MESSAGE", {"room_id": R1, "message": "x" * 501})["status"] == "ERROR")
h = [m["message"] for m in B.req("GET_CHAT_HISTORY", {"room_id": R1})["data"]["messages"]]
check("   riwayat chat tersimpan & berurutan", h == ["Saya ikut menawar.", "Selamat datang!"])

# ================= 7-9. MULAI, TIMER, BID =================
r = A.req("PLACE_BID", {"room_id": R1, "amount": "310000"}); check("7. bid sebelum lelang dimulai ditolak", r["status"] == "ERROR" and r.get("code") == "BID_REJECTED")
for p in (A, B, C, D, adm): p.events.clear()
t0 = time.time(); check("8. Admin memulai lelang", adm.req("START_AUCTION", {"room_id": R1})["status"] == "SUCCESS")
ev = next(e for e in (A.events if A.got("AUCTION_STARTED") else []) if e["event"] == "AUCTION_STARTED")["data"]
check("   AUCTION_STARTED berisi snapshot (sisa waktu server, bid minimum Rp310.000)", ev["auction"]["min_bid"] == "310000" and 595000 <= ev["auction"]["remaining_ms"] <= 600000 and ev["auction"]["highest"] is None)
check("   semua peserta R1 & Admin menerima, peserta room lain tidak", all(p.got("AUCTION_STARTED") for p in (B, C, adm)) and not D.has("AUCTION_STARTED"))
time.sleep(2); rem = A.req("GET_ROOM_STATE", {"room_id": R1})["data"]["auction"]["remaining_ms"]
check("   timer berbasis server: sisa waktu berkurang sesuai jam server", 0 < 600000 - rem - 2000 + 500 < 1500 and rem < 600000 - 1500)
bad = {"di bawah minimum": "305000", "bukan kelipatan": "315000", "nol": "0", "huruf": "abc", "negatif": "-310000", "desimal": "310000.5", "kosong": ""}
check("9. bid tidak valid ditolak server dengan alasan (kelipatan, minimum, format)", all(A.req("PLACE_BID", {"room_id": R1, "amount": v})["status"] == "ERROR" for v in bad.values())
      and all(A.req("PLACE_BID", {"room_id": R1, "amount": v})["status"] == "ERROR" for v in (310000.5, True, None, [1])) and "kelipatan" in A.req("PLACE_BID", {"room_id": R1, "amount": "315000"})["message"])
check("   non-anggota & Admin tidak bisa bid; bid di room tak ada ditolak", D.req("PLACE_BID", {"room_id": R1, "amount": "310000"})["status"] == "ERROR" and adm.req("PLACE_BID", {"room_id": R1, "amount": "310000"})["status"] == "ERROR" and A.req("PLACE_BID", {"room_id": 9999, "amount": "310000"})["status"] == "ERROR")
for p in (A, B, C, D, adm): p.events.clear()
r = A.req("PLACE_BID", {"room_id": R1, "amount": "310000", "username": NAME["b"], "user_id": 999})
check("10. bid diterima; identitas dari sesi (username dipalsukan diabaikan)", r["status"] == "SUCCESS" and r.get("code") == "BID_ACCEPTED" and sql("SELECT u.username FROM bids b JOIN users u ON u.id=b.user_id")[0][0] == NAME["a"])
check("    saldo ditahan: A hold 310.000, tersedia 690.000 (saldo tidak langsung dipotong)", money("a") == (1000000, 310000) and r["data"]["available"] == "690000")
check("    NEW_BID real-time ke semua peserta R1 & Admin, bukan ke room lain", all(p.got("NEW_BID", lambda d: d["amount"] == "310000" and d["username"] == NAME["a"] and d["min_bid"] == "320000") for p in (B, C, adm)) and not D.has("NEW_BID"))
check("    BALANCE_UPDATED hanya ke pemilik saldo", A.got("BALANCE_UPDATED", lambda d: d["available"] == "690000") and not B.has("BALANCE_UPDATED"))
B.events.clear(); check("11. B bid 330.000 -> hold A dilepas, hold B 330.000", B.req("PLACE_BID", {"room_id": R1, "amount": "330000"})["status"] == "SUCCESS" and money("a") == (1000000, 0) and money("b") == (1000000, 330000))
check("    A menerima BALANCE_UPDATED (tersedia kembali Rp1.000.000)", A.got("BALANCE_UPDATED", lambda d: d["available"] == "1000000" and d["held"] == "0"))
A.req("PLACE_BID", {"room_id": R1, "amount": "350000"}); r = A.req("PLACE_BID", {"room_id": R1, "amount": "370000"})
check("12. A menaikkan bid sendiri 350k->370k: hold hanya disesuaikan selisih (370k), B dilepas", r["status"] == "SUCCESS" and money("a") == (1000000, 370000) and money("b") == (1000000, 0)
      and sql("SELECT kind,amount_txt FROM balance_transactions t JOIN users u ON u.id=t.user_id WHERE u.username=? AND kind='HOLD' ORDER BY t.id", NAME["a"])[-2:] == [("HOLD", "350000"), ("HOLD", "20000")])
r = C.req("PLACE_BID", {"room_id": R1, "amount": "380000"}); check("13. saldo tidak cukup ditolak (C saldo 300rb bid 380rb), saldo tidak berubah", r["status"] == "ERROR" and "Saldo tidak mencukupi" in r["message"] and money("c") == (300000, 0))
check("    bid <= harga tertinggi ditolak", "lebih tinggi" in B.req("PLACE_BID", {"room_id": R1, "amount": "370000"})["message"] and B.req("PLACE_BID", {"room_id": R1, "amount": "360000"})["status"] == "ERROR")
bar = threading.Barrier(2); res = {}
def go(k, p, amt): bar.wait(); res[k] = p.req("PLACE_BID", {"room_id": R1, "amount": amt})["status"]
ts = [threading.Thread(target=go, args=(k, p, "400000")) for k, p in (("a", A), ("b", B))]; [t.start() for t in ts]; [t.join() for t in ts]
check("14. dua bid persis bersamaan (400.000): tepat satu diterima, saldo konsisten", sorted(res.values()) == ["ERROR", "SUCCESS"] and invariants())
res = {}; bar = threading.Barrier(2); ts = [threading.Thread(target=go, args=(k, p, amt)) for k, p, amt in (("a", A, "410000"), ("b", B, "420000"))]; [t.start() for t in ts]; [t.join() for t in ts]
rows = [int(x) for (x,) in sql("SELECT amount_txt FROM bids WHERE room_id=? ORDER BY id", R1)]
check("    bid bersamaan beda nominal: urutan bid menaik ketat, hold = harga tertinggi, tak ada saldo ganda/negatif", rows == sorted(set(rows)) and invariants())
def hammer(p, base, n):
    for i in range(n): p.req("PLACE_BID", {"room_id": R1, "amount": str(base + i * 10000)})
ts = [threading.Thread(target=hammer, args=(p, 500000, 25)) for p in (A, B)]; [t.start() for t in ts]; [t.join() for t in ts]
rows = [int(x) for (x,) in sql("SELECT amount_txt FROM bids WHERE room_id=? ORDER BY id", R1)]
check("    beban 50 bid paralel dari 2 klien: invarian saldo terjaga & urutan menaik", rows == sorted(set(rows)) and invariants() and sql("SELECT COUNT(*) FROM bids WHERE room_id=?", R1)[0][0] == len(rows))
st = B.req("GET_ROOM_STATE", {"room_id": R1})["data"]["auction"]; last = sql("SELECT amount_txt,u.username FROM bids b JOIN users u ON u.id=b.user_id WHERE room_id=? ORDER BY b.id DESC LIMIT 1", R1)[0]
check("    harga tertinggi & pemimpin sama di server/state/klien", st["highest"] == last[0] and st["leader"] == last[1] and st["bid_count"] == len(rows) and C.got("NEW_BID", lambda d: d["amount"] == last[0]))
price, winner = int(last[0]), last[1]; wk = next(k for k in "ab" if NAME[k] == winner); lk = "b" if wk == "a" else "a"
for p in (A, B, C, D, adm): p.events.clear()

# ================= 10. AKHIR LELANG & PEMENANG =================
r = adm.req("END_AUCTION", {"room_id": R1})
check("15. Admin mengakhiri lelang -> pemenang = penawar tertinggi", r["status"] == "SUCCESS" and r["data"]["winner"] == winner and r["data"]["final_price"] == str(price))
check("16. saldo pemenang dipotong sebesar harga akhir; hold semua peserta 0", money(wk) == (1000000 - price, 0) and money(lk) == (1000000, 0) and money("c") == (300000, 0))
check("17. AUCTION_ENDED & AUCTION_WINNER ke semua peserta R1+Admin, tidak ke room lain", all(p.got("AUCTION_ENDED", lambda d: d["outcome"] == "WINNER") and p.got("AUCTION_WINNER", lambda d: d["winner"] == winner) for p in (A, B, C, adm)) and not D.has("AUCTION_ENDED", "AUCTION_WINNER"))
check("    hasil tersimpan (auction_results, rooms)", sql("SELECT outcome,final_price_txt,total_bids FROM auction_results WHERE room_id=?", R1) == [("WINNER", str(price), len(rows))] and sql("SELECT status FROM rooms WHERE id=?", R1)[0][0] == "FINISHED")
check("18. penyelesaian tak bisa dijalankan dua kali (END/CANCEL ulang, tidak potong saldo lagi)", adm.req("END_AUCTION", {"room_id": R1})["status"] == "ERROR" and adm.req("CANCEL_AUCTION", {"room_id": R1})["status"] == "ERROR" and money(wk) == (1000000 - price, 0)
      and sql("SELECT COUNT(*) FROM balance_transactions WHERE kind='CHARGE' AND room_id=?", R1)[0][0] == 1)
check("    bid & chat setelah selesai ditolak", A.req("PLACE_BID", {"room_id": R1, "amount": str(price + 10000)})["status"] == "ERROR" and A.req("SEND_MESSAGE", {"room_id": R1, "message": "x"})["status"] == "ERROR")
check("    GET_ROOM_STATE menyertakan hasil pemenang", A.req("GET_ROOM_STATE", {"room_id": R1})["data"]["result"]["winner"] == winner)

# ================= 11. TANPA BID & DIBATALKAN =================
for p in (A, B, C): p.req("LEAVE_ROOM", {"room_id": R1})
for p in (A, B, C): check_ok = p.req("JOIN_ROOM", {"room_id": R3})
adm.req("START_AUCTION", {"room_id": R3}); for_p = [A, B, C]; [p.events.clear() for p in for_p]
before = [money(k) for k in "abc"]; r = adm.req("END_AUCTION", {"room_id": R3})
check("19. lelang tanpa bid: tanpa pemenang, saldo tidak berubah", r["data"]["outcome"] == "NO_WINNER" and [money(k) for k in "abc"] == before and sql("SELECT outcome,winner_id FROM auction_results WHERE room_id=?", R3) == [("NO_WINNER", None)]
      and A.got("AUCTION_ENDED", lambda d: d["outcome"] == "NO_WINNER") and not A.has("AUCTION_WINNER"))
F, G = Peer(), Peer(); F.login(NAME["f"]); G.login(NAME["g"])
for p in (F, G): p.req("JOIN_ROOM", {"room_id": R4})
adm.req("START_AUCTION", {"room_id": R4}); F.req("PLACE_BID", {"room_id": R4, "amount": "310000"}); G.req("PLACE_BID", {"room_id": R4, "amount": "320000"})
check("20. (sebelum batal) hold G = 320.000, F dilepas", money("g") == (1000000, 320000) and money("f") == (1000000, 0))
r = adm.req("CANCEL_AUCTION", {"room_id": R4})
check("    lelang dibatalkan: semua hold dilepas, tidak ada pemotongan, tanpa pemenang", r["data"]["outcome"] == "CANCELLED" and money("g") == (1000000, 0) and money("f") == (1000000, 0) and sql("SELECT outcome,winner_id FROM auction_results WHERE room_id=?", R4) == [("CANCELLED", None)]
      and F.got("AUCTION_ENDED", lambda d: d["outcome"] == "CANCELLED" and d["room_id"] == R4) and not F.has("AUCTION_WINNER") and sql("SELECT COUNT(*) FROM balance_transactions WHERE kind='CHARGE' AND room_id=?", R4)[0][0] == 0)

# ================= 12. TIMER + KONEKSI PUTUS + SERVER MATI/HIDUP (peserta D & E, saldo masih utuh) =================
E = Peer(); E.login(NAME["e"]); D.req("LEAVE_ROOM", {"room_id": R2})
C.req("LEAVE_ROOM", {"room_id": R1})
C.req("LEAVE_ROOM", {"room_id": R3})
for p in (D, E, C): p.req("JOIN_ROOM", {"room_id": R5})
adm.req("START_AUCTION", {"room_id": R5}); T0 = time.time()
D.req("PLACE_BID", {"room_id": R5, "amount": "310000"}); E.req("PLACE_BID", {"room_id": R5, "amount": "320000"})
E.drop(); time.sleep(0.5); E2 = Peer(); r = E2.login(NAME["e"])
check("21. koneksi E putus & tersambung lagi: active_room pulih, tanpa duplikasi peserta, hold utuh", r["data"]["active_room"] == R5 and sql("SELECT COUNT(*) FROM room_participants WHERE room_id=?", R5)[0][0] == 3 and money("e") == (1000000, 320000)
      and E2.req("GET_ROOM_STATE", {"room_id": R5})["data"]["auction"]["leader"] == NAME["e"] and D.got("PARTICIPANT_PRESENCE", lambda d: d["username"] == NAME["e"] and d["online"] is True))
time.sleep(max(0, 5 - (time.time() - T0))); srv.kill(); srv.wait(); time.sleep(0.5); srv = start_server()
adm2, D2, E3, C2 = Peer(), Peer(), Peer(), Peer(); adm2.login(config.DEFAULT_ADMIN[0], "admin", config.DEFAULT_ADMIN[1]); rd = D2.login(NAME["d"]); re_ = E3.login(NAME["e"]); C2.login(NAME["c"])
st = E3.req("GET_ROOM_STATE", {"room_id": R5})["data"]
check("22. server dimatikan paksa lalu dinyalakan lagi: lelang tetap berjalan, bid & hold utuh, timer melanjutkan", rd["data"]["active_room"] == R5 and re_["data"]["active_room"] == R5 and st["room"]["status"] == "RUNNING"
      and st["auction"]["highest"] == "320000" and st["auction"]["leader"] == NAME["e"] and 0 < st["auction"]["remaining_ms"] < 28000 and money("e") == (1000000, 320000) and money("d") == (1000000, 0) and st["count"] == 3)
check("    bid setelah server hidup kembali diterima (D 330.000), hold E dilepas", D2.req("PLACE_BID", {"room_id": R5, "amount": "330000"})["status"] == "SUCCESS" and money("d") == (1000000, 330000) and money("e") == (1000000, 0))
check("23. timer habis: server menyelesaikan otomatis (TIMER), pemenang D, saldo dipotong", D2.got("AUCTION_ENDED", lambda d: d["reason"] == "TIMER" and d["winner"] == NAME["d"] and d["final_price"] == "330000", t=40)
      and E3.got("AUCTION_WINNER") and money("d") == (670000, 0) and money("e") == (1000000, 0) and sql("SELECT reason FROM auction_results WHERE room_id=?", R5) == [("TIMER",)])
check("    selesai tepat sekali (1 hasil, 1 CHARGE) walau scheduler berjalan terus", sql("SELECT COUNT(*) FROM auction_results WHERE room_id=?", R5)[0][0] == 1 and sql("SELECT COUNT(*) FROM balance_transactions WHERE kind='CHARGE' AND room_id=?", R5)[0][0] == 1)
D3 = Peer(); check("    login ulang setelah lelang selesai: tetap terkunci sampai benar-benar keluar room", D3.login(NAME["d"])["data"]["active_room"] == R5)

# ================= 13. RIWAYAT =================
A3, B4, F2 = Peer(), Peer(), Peer(); A3.login(NAME["a"]); B4.login(NAME["b"]); F2.login(NAME["f"])
ah = adm2.req("GET_AUCTION_HISTORY")["data"]["auctions"]; byname = {x["name"]: x for x in ah}
check("24. riwayat Admin: semua room, barang, peserta, bid, pemenang, harga akhir, status", len(ah) >= 5 and byname["Room1"]["winner"] == winner and byname["Room1"]["final_price"] == str(price) and byname["Room1"]["item"] == "Laptop"
      and byname["Room3"]["outcome"] == "NO_WINNER" and byname["Room4"]["outcome"] == "CANCELLED" and byname["Room5"]["winner"] == NAME["d"] and byname["Room1"]["participants"] == 3 and byname["Room1"]["bid_count"] == len(rows))
ua = {x["name"]: x for x in A3.req("GET_AUCTION_HISTORY")["data"]["auctions"]}; ud = {x["name"]: x for x in D3.req("GET_AUCTION_HISTORY")["data"]["auctions"]}; ue = {x["name"]: x for x in E3.req("GET_AUCTION_HISTORY")["data"]["auctions"]}
check("    riwayat peserta: hanya lelang yang diikuti, hasil menang/kalah/tanpa pemenang/batal benar", set(ua) == {"Room1", "Room3"} and ua["Room1"]["my_result"] == ("WIN" if wk == "a" else "LOSE") and ua["Room3"]["my_result"] == "NO_WINNER" and {x["name"]: x["my_result"] for x in F2.req("GET_AUCTION_HISTORY")["data"]["auctions"]} == {"Room4": "CANCELLED"}
      and set(ud) == {"Room5"} and ud["Room5"]["my_result"] == "WIN" and ud["Room5"]["my_last_bid"] == "330000" and ue["Room5"]["my_result"] == "LOSE" and ue["Room5"]["my_last_bid"] == "320000")
check("    riwayat bid per room (anggota/Admin saja)", len(adm2.req("GET_BID_HISTORY", {"room_id": R1})["data"]["bids"]) == len(rows) and B4.req("GET_BID_HISTORY", {"room_id": R1})["status"] == "SUCCESS" and Peer().req("GET_BID_HISTORY", {"room_id": R1})["status"] == "ERROR" and E3.req("GET_BID_HISTORY", {"room_id": R1})["status"] == "ERROR")
tx = A3.req("GET_BALANCE_HISTORY")["data"]["transactions"]; allx = adm2.req("GET_BALANCE_HISTORY")["data"]["transactions"]
check("    riwayat saldo peserta: hanya miliknya; saldo & hold terakhir di riwayat = saldo sekarang", len(tx) >= 3 and all(x["username"] == NAME["a"] for x in tx) and int(tx[0]["bal_after"]) == money("a")[0] and int(tx[0]["hold_after"]) == money("a")[1])
check("    riwayat saldo Admin: semua peserta & semua jenis (INITIAL, HOLD, RELEASE, CHARGE); peserta tak bisa melihat milik orang lain",
      {x["username"] for x in allx} >= {NAME[k] for k in "abcdefgh"} and {"INITIAL", "HOLD", "RELEASE", "CHARGE"} <= {x["kind"] for x in allx} and all(x["username"] == NAME["b"] for x in B4.req("GET_BALANCE_HISTORY", {"username": NAME["a"]})["data"]["transactions"]))
check("    riwayat chat room selesai tetap bisa dibaca anggota & berisi pesan sistem Server", any(m["role"] == "system" and "Pemenang" in m["message"] for m in C2.req("GET_CHAT_HISTORY", {"room_id": R1})["data"]["messages"]))
total = sum(int(b) for (b,) in sql("SELECT bal FROM users")); init_total = sum(int(v) for (v,) in sql("SELECT amount_txt FROM balance_transactions WHERE kind='INITIAL'"))
spent = sum(int(v) for (v,) in sql("SELECT amount_txt FROM balance_transactions WHERE kind='CHARGE'"))
check("    konservasi uang: total saldo = total saldo awal - total pemotongan; semua hold 0", total == init_total - spent and sum(int(h) for (h,) in sql("SELECT hold FROM users")) == 0)

# ================= 14. KEAMANAN =================
x = Peer(); check("25. tanpa login: bid/chat/riwayat/aksi Admin ditolak", all(x.req(a, {"room_id": R1, "amount": "999999", "message": "x"})["status"] == "ERROR" for a in ("PLACE_BID", "SEND_MESSAGE", "GET_AUCTION_HISTORY", "GET_BALANCE_HISTORY", "START_AUCTION", "END_AUCTION")))
check("    peserta tak bisa START/END/CANCEL/ADD_ITEM/DELETE/CREATE_ROOM/dashboard", all(C2.req(a, {"room_id": R2, "name": "x"})["status"] == "ERROR" for a in ("START_AUCTION", "END_AUCTION", "CANCEL_AUCTION", "ADD_ITEM", "DELETE_ROOM", "CREATE_ROOM", "GET_DASHBOARD")))
s = socket.create_connection(("127.0.0.1", PORT)); f = s.makefile("rb"); s.sendall(b"ini bukan json\n[1,2,3]\n"); a1 = json.loads(f.readline()); a2 = json.loads(f.readline())
s.sendall((json.dumps({"type": "REQUEST", "id": 7, "action": "LOGIN", "data": [1, 2]}) + "\n").encode()); a3 = json.loads(f.readline())
check("    JSON rusak / bentuk request salah ditangani tanpa memutus server", a1["status"] == "ERROR" and a2["status"] == "ERROR" and a3["status"] == "ERROR" and a3["id"] == 7)
s.settimeout(15)
try: s.sendall(b"x" * (10 * 1024 * 1024 + 100)); time.sleep(0.5); closed = f.readline() == b""
except OSError: closed = True
check("    baris JSON > 10 MB memutus koneksi penyerang (server tetap hidup)", closed and Peer().login(NAME["c"])["status"] == "SUCCESS"); s.close()
check("    invarian database akhir (0 <= hold <= saldo)", invariants())
errs = open("/tmp/final_srv.log").read().count("[!]"); check("    tidak ada error/exception di log server", errs == 0)
srv.kill(); print(f"\nHasil: {'SEMUA LULUS' if not fails else 'GAGAL: ' + str(fails)}"); sys.exit(1 if fails else 0)

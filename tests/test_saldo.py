"""Pembatasan top-up tetap berlaku setelah browser ditutup, login ulang, dan restart server."""
import os, subprocess, sys, tempfile, time, uuid, socket
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
from test_top_up import Peer, free_port, check

def start(env, port):
    p = subprocess.Popen([sys.executable, "-m", "server.main"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(("127.0.0.1", port), 0.3).close(); return p
        except OSError: time.sleep(0.1)
    p.kill(); raise RuntimeError("server gagal start")

d = tempfile.mkdtemp(); port = free_port()
env = dict(os.environ, AUCTION_DB_PATH=d+"/a.db", AUCTION_UPLOAD_DIR=d+"/u", AUCTION_SERVER_HOST="127.0.0.1", AUCTION_SERVER_PORT=str(port))
top = lambda p, n="500": p.request("TOP_UP", {"amount": n, "idempotency_key": str(uuid.uuid4())})["status"]
bal = lambda p: p.request("GET_BALANCE")["data"]["balance"]
def user(name):
    p = Peer(port); p.login(name); return p
server = start(env, port)
try:
    admin = Peer(port); admin.login("admin", "admin123", "admin")
    for n in ("ani", "budi", "cici"):
        Peer(port).request("REGISTER", {"username": n, "password": "Rahasia1!", "balance": "10000"})
    rid = admin.request("CREATE_ROOM", {"name": "Uji"})["data"]["room_id"]
    admin.request("ADD_ITEM", {"room_id": rid, "name": "Jam", "start_price": 1000, "bid_step": 100, "duration_sec": 60})
    a = user("ani"); a.request("JOIN_ROOM", {"room_id": rid})
    a.close(); time.sleep(0.3); a = user("ani")
    check("tutup browser lalu login ulang: top-up tetap ditolak", top(a) == "ERROR" and bal(a) == "10000")
    server.kill(); server.wait(); server = start(env, port)
    a, b, c = user("ani"), user("budi"), user("cici")
    check("restart server: top-up tetap ditolak", top(a) == "ERROR" and bal(a) == "10000")
    b.request("JOIN_ROOM", {"room_id": rid}); admin = Peer(port); admin.login("admin", "admin123", "admin")
    admin.request("START_AUCTION", {"room_id": rid})
    check("bid diterima", a.request("PLACE_BID", {"room_id": rid, "amount": "1100"})["status"] == "SUCCESS")
    check("peserta di luar room bisa top-up saat lelang berjalan", top(c) == "SUCCESS" and bal(c) == "10500")
    check("tidak bisa keluar saat lelang berjalan", a.request("LEAVE_ROOM", {"room_id": rid})["status"] == "ERROR")
    s = a.request("GET_BALANCE")["data"]
    check("hold penawar tidak terganggu", s["balance"] == "10000" and s["held"] == "1100")
    admin.request("END_AUCTION", {"room_id": rid})
    check("pembayaran pemenang tepat", bal(a) == "8900" and bal(b) == "10000")
    check("selesai tapi belum keluar: top-up ditolak", top(a) == "ERROR" and top(b) == "ERROR")
    a.close(); b.close(); server.kill(); server.wait(); server = start(env, port)
    a, b = Peer(port), Peer(port)
    check("login setelah restart kembali ke room selesai", a.login("ani")["data"]["active_room"] == rid and b.login("budi")["data"]["active_room"] == rid)
    check("tutup browser + restart setelah selesai: tetap terkunci", top(a) == "ERROR" and bal(a) == "8900")
    admin = Peer(port); admin.login("admin", "admin123", "admin")
    rid2 = admin.request("CREATE_ROOM", {"name": "Uji 2"})["data"]["room_id"]
    check("tidak bisa gabung room lain sebelum keluar", a.request("JOIN_ROOM", {"room_id": rid2})["status"] == "ERROR")
    check("keluar room selesai berhasil", a.request("LEAVE_ROOM", {"room_id": rid})["status"] == "SUCCESS")
    check("top-up terbuka setelah keluar", top(a) == "SUCCESS" and bal(a) == "9400")
    check("peserta lain yang belum keluar tetap terkunci", top(b) == "ERROR")
    check("room yang ditinggalkan tidak lagi ditandai joined", not any(r["joined"] for r in a.request("GET_ROOMS")["data"]["rooms"]))
    key = {"amount": "100", "idempotency_key": str(uuid.uuid4())}
    a.request("TOP_UP", key); a.request("TOP_UP", key)
    tx = a.request("GET_BALANCE_HISTORY")["data"]["transactions"]
    check("duplikat sekali saja; riwayat cocok dengan saldo", bal(a) == "9500" and tx[0]["bal_after"] == "9500"
          and sorted(t["amount"] for t in tx if t["kind"] == "TOP_UP") == ["100", "500"])
finally:
    server.kill()

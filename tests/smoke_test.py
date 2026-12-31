"""Jalankan server dulu, lalu: python tests/smoke_test.py [ip_server]"""
import sys, os, uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from client.network import NetworkClient
from shared import config

host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
def check(name, cond): print(("PASS " if cond else "FAIL ") + name); assert cond

c = NetworkClient(); c.connect(host, config.SERVER_PORT)
check("belum login ditolak", c.request("GET_ROOMS")["status"] == "ERROR")
u = "tes_" + uuid.uuid4().hex[:6]
check("registrasi", c.request("REGISTER", {"username": u, "password": "Rahasia1!", "balance": "1000000"})["status"] == "SUCCESS")
check("registrasi duplikat ditolak", c.request("REGISTER", {"username": u, "password": "Rahasia1!", "balance": "1000000"})["status"] == "ERROR")
check("password salah ditolak", c.request("LOGIN", {"username": u, "password": "salah"})["status"] == "ERROR")
r = c.request("LOGIN", {"username": u, "password": "Rahasia1!"})
check("login peserta + saldo dari server", r["status"] == "SUCCESS" and int(r["data"]["available"]) == config.DEFAULT_BALANCE)
check("peserta tak bisa buat room", c.request("CREATE_ROOM", {"name": "X"})["status"] == "ERROR")

a = NetworkClient(); a.connect(host, config.SERVER_PORT)
check("login admin", a.request("LOGIN", {"username": config.DEFAULT_ADMIN[0], "password": config.DEFAULT_ADMIN[1], "role": "admin"})["status"] == "SUCCESS")
check("admin buat room", a.request("CREATE_ROOM", {"name": "Room Uji"})["status"] == "SUCCESS")
check("peserta lihat daftar room", len(c.request("GET_ROOMS")["data"]["rooms"]) >= 1)
print("Semua tes Tahap 1-3 lulus.")

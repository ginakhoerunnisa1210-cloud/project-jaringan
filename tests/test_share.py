"""Uji tautan room (database sementara). Jalankan: python tests/test_share.py"""
import os, sys, tempfile
d = tempfile.mkdtemp(); os.environ.update(AUCTION_DB_PATH=d+"/a.db", AUCTION_UPLOAD_DIR=d+"/u", AUCTION_PUBLIC_BASE_URL="https://x.test", AUCTION_ADMIN_PASSWORD="rahasia-panjang-123")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace as NS
from server import database as dbm, migrations
from server.auction_manager import FullServer
dbm.init_db(); migrations.migrate(); migrations.migrate()
srv = FullServer(); admin, user = NS(role="admin"), NS(role="user")
def run(a, s, **data): return srv.handlers[a](s, {"id": 1, "action": a, "data": data})
with dbm.get_db() as db: db.executemany("INSERT INTO rooms(id,name) VALUES(?,?)", [(1,"A"),(2,"B")])
tok = lambda r: r["data"]["url"].rsplit("/",1)[1]
a = run("SHARE_ROOM", admin, room_id=1, op="create"); b = run("SHARE_ROOM", admin, room_id=2, op="create")
assert a["data"]["url"].startswith("https://x.test/room/") and a["data"]["qr_b64"] and tok(a) != tok(b)
assert run("SHARE_ROOM", user, room_id=1)["status"] == "ERROR"
assert run("RESOLVE_SHARE", user, token=tok(a))["data"]["id"] == 1
assert run("RESOLVE_SHARE", user, token="x"*32)["status"] == "ERROR"
n = run("SHARE_ROOM", admin, room_id=1, op="regenerate")
assert run("RESOLVE_SHARE", user, token=tok(a))["status"] == "ERROR"
assert run("RESOLVE_SHARE", user, token=tok(n))["status"] == "SUCCESS"
run("SHARE_ROOM", admin, room_id=1, op="revoke")
assert run("RESOLVE_SHARE", user, token=tok(n))["status"] == "ERROR"
print("OK test_share")

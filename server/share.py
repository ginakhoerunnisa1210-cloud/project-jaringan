"""Tautan publik room: token acak, pencabutan, pembuatan ulang, dan QR."""
import base64, secrets
from io import BytesIO
import qrcode
from shared import config, protocol
from server import database as dbm

def _base_url():
    if config.PUBLIC_BASE_URL: return config.PUBLIC_BASE_URL
    from server.web import discover_lan_ipv4   # hanya untuk development
    return "http://%s:%s" % (discover_lan_ipv4() or "127.0.0.1", config.WEB_PORT)

def share_room(server, s, req):
    if s.role != "admin": return protocol.response(req, "ERROR", "Hanya Admin yang boleh mengelola tautan.")
    rid = server._rid(req); op = req.get("data", {}).get("op", "get")
    if rid is None or op not in ("get", "create", "regenerate", "revoke"):
        return protocol.response(req, "ERROR", "Permintaan tautan tidak valid.")
    with dbm.get_db(immediate=True) as db:
        if not db.execute("SELECT 1 FROM rooms WHERE id=?", (rid,)).fetchone():
            return protocol.response(req, "ERROR", "Room tidak ditemukan.")
        row = db.execute("SELECT token,revoked FROM room_shares WHERE room_id=?", (rid,)).fetchone()
        if op == "regenerate" or (op == "create" and (not row or row["revoked"])):
            db.execute("INSERT OR REPLACE INTO room_shares(room_id,token) VALUES(?,?)", (rid, secrets.token_urlsafe(24)))
        elif op == "revoke":
            db.execute("UPDATE room_shares SET revoked=1 WHERE room_id=?", (rid,))
        row = db.execute("SELECT token,revoked FROM room_shares WHERE room_id=?", (rid,)).fetchone()
    data = {"state": "none" if not row else "revoked" if row["revoked"] else "active"}
    if data["state"] == "active":
        data["url"] = "%s/room/%s" % (_base_url(), row["token"])
        out = BytesIO(); qrcode.make(data["url"]).save(out, format="PNG")
        data["qr_b64"] = base64.b64encode(out.getvalue()).decode()
    return protocol.response(req, "SUCCESS", data=data)

def resolve_share(server, s, req):
    token = req.get("data", {}).get("token")
    row = None
    if isinstance(token, str) and 20 <= len(token) <= 64:
        with dbm.get_db() as db:
            row = db.execute("SELECT r.id,r.name,r.status FROM room_shares t JOIN rooms r ON r.id=t.room_id "
                             "WHERE t.token=? AND t.revoked=0", (token,)).fetchone()
    if not row: return protocol.response(req, "ERROR", "Tautan room tidak valid atau sudah dicabut.")
    return protocol.response(req, "SUCCESS", data=dict(row))

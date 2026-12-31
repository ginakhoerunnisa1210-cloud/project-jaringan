import socket, threading, sqlite3, sys, os, base64, binascii, uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import config, protocol
from server import database as dbm

class Session:
    """Satu koneksi TCP yang tetap aktif."""
    def __init__(self, conn, addr):
        self.conn, self.addr = conn, addr
        self.role = None; self.user_id = None; self.username = None; self.room_id = None
        self._send_lock = threading.Lock(); self.replaced = False
    def send(self, obj):
        try:
            with self._send_lock:
                self.conn.sendall(protocol.encode(obj))
            return True
        except OSError:
            return False

def display_status(status, participants):
    """Status tampilan yang diturunkan dari data database."""
    if status == "RUNNING": return "Berlangsung"
    if status == "FINISHED": return "Selesai"
    if status == "WAITING": return "Menunggu Barang"
    return "Siap Dimulai" if participants else "Menunggu Peserta"

class AuctionServer:
    def __init__(self):
        self.sessions = set(); self.lock = threading.Lock()
        self.handlers = {"REGISTER": self.h_register, "LOGIN": self.h_login,
                         "GET_BALANCE": self.h_balance, "GET_ROOMS": self.h_rooms,
                         "CREATE_ROOM": self.h_create_room, "ADD_ITEM": self.h_add_item,
                         "DELETE_ROOM": self.h_delete_room, "GET_DASHBOARD": self.h_dashboard, "GET_PHOTO": self.h_photo,
                         "JOIN_ROOM": self.h_join_room, "LEAVE_ROOM": self.h_leave_room, "GET_PARTICIPANTS": self.h_participants,
                         "GET_ROOM_STATE": self.h_room_state, "START_AUCTION": self.h_start_auction}

    # ---------- broadcast (dipakai mulai Tahap 5) ----------
    def broadcast(self, ev, room_id=None, include_admin=True):
        with self.lock: targets = list(self.sessions)
        for s in targets:
            if s.role is None: continue
            if room_id is not None and s.room_id != room_id and not (include_admin and s.role == "admin"): continue
            s.send(ev)

    # ---------- handlers ----------
    def h_register(self, s, req):
        d = req.get("data", {}); u = str(d.get("username","")).strip(); p = str(d.get("password",""))
        if len(u) < 3 or len(p) < 4:
            return protocol.response(req, "ERROR", "Username min. 3 karakter, password min. 4 karakter.")
        with dbm.get_db() as db:
            if db.execute("SELECT 1 FROM admin WHERE lower(username)=lower(?)", (u,)).fetchone() or db.execute("SELECT 1 FROM users WHERE lower(username)=lower(?)", (u,)).fetchone():
                return protocol.response(req, "ERROR", "Username sudah dipakai.")
        try:
            with dbm.get_db() as db:
                db.execute("INSERT INTO users(username,password_hash,balance) VALUES(?,?,?)",
                           (u, dbm.hash_password(p), config.DEFAULT_BALANCE))
        except sqlite3.IntegrityError:
            return protocol.response(req, "ERROR", "Username sudah dipakai.")
        return protocol.response(req, "SUCCESS", "Registrasi berhasil.")

    def h_login(self, s, req):
        d = req.get("data", {}); u = str(d.get("username","")); p = str(d.get("password","")); role = d.get("role","user")
        with dbm.get_db() as db:
            if role == "admin":
                row = db.execute("SELECT * FROM admin WHERE username=?", (u,)).fetchone()
            else:
                row = db.execute("SELECT * FROM users WHERE username=?", (u,)).fetchone()
        if not row or not dbm.verify_password(p, row["password_hash"]):
            return protocol.response(req, "ERROR", "Username atau password salah.")
        with self.lock:   # login baru mengambil alih sesi lama akun yang sama (koneksi putus / perangkat lain)
            olds = [x for x in self.sessions if role != "admin" and x is not s and x.role == "user" and x.user_id == row["id"]]
            for o in olds: o.replaced = True; o.role = None; o.room_id = None
            s.role, s.user_id, s.username = ("admin" if role == "admin" else "user"), row["id"], row["username"]
        for o in olds:
            try: o.conn.shutdown(socket.SHUT_RDWR)
            except OSError: pass
        data = {"role": s.role, "username": s.username}
        if s.role == "user":
            data.update(balance=row["balance"], held=row["held"], available=row["balance"] - row["held"])
            with dbm.get_db() as db:
                ar = db.execute("SELECT p.room_id FROM room_participants p JOIN rooms r ON r.id=p.room_id WHERE p.user_id=? AND r.status!='FINISHED' LIMIT 1", (s.user_id,)).fetchone()
            data["active_room"] = ar["room_id"] if ar else None
            if ar:
                s.room_id = ar["room_id"]; self.presence(s.room_id, s.username, True)
        return protocol.response(req, "SUCCESS", "Login berhasil.", data)

    def h_balance(self, s, req):
        if s.role != "user": return protocol.response(req, "ERROR", "Hanya untuk peserta.")
        with dbm.get_db() as db:
            r = db.execute("SELECT balance,held FROM users WHERE id=?", (s.user_id,)).fetchone()
        return protocol.response(req, "SUCCESS", data={"balance": r["balance"], "held": r["held"], "available": r["balance"]-r["held"]})

    def h_rooms(self, s, req):
        with dbm.get_db() as db:
            rows = db.execute("""SELECT r.id,r.name,r.status,(SELECT COUNT(*) FROM room_participants p WHERE p.room_id=r.id) AS participants,
                                 i.name AS item,i.start_price,i.bid_step,i.duration_sec,(i.photo_path IS NOT NULL) AS has_photo FROM rooms r LEFT JOIN items i ON i.room_id=r.id ORDER BY r.id DESC""").fetchall()
        rooms = [dict(r) for r in rows]; mine = set()
        if s.role == "user":
            with dbm.get_db() as db: mine = {x[0] for x in db.execute("SELECT room_id FROM room_participants WHERE user_id=? AND left_at IS NULL", (s.user_id,))}
        for r in rooms: r["display"] = display_status(r["status"], r["participants"]); r["joined"] = int(r["id"] in mine)
        return protocol.response(req, "SUCCESS", data={"rooms": rooms})

    def h_create_room(self, s, req):
        if s.role != "admin": return protocol.response(req, "ERROR", "Hanya Admin yang boleh membuat room.")
        name = str(req.get("data", {}).get("name","")).strip()
        if not name: return protocol.response(req, "ERROR", "Nama room wajib diisi.")
        with dbm.get_db() as db:
            rid = db.execute("INSERT INTO rooms(name) VALUES(?)", (name,)).lastrowid
        self.room_changed(rid)
        return protocol.response(req, "SUCCESS", "Room dibuat.", {"room_id": rid, "name": name})

    # ---------- Tahap 4: barang, hapus room, dashboard, foto ----------
    MAX_PHOTO = 5 * 1024 * 1024
    @staticmethod
    def _sniff(b):
        if b.startswith(b"\x89PNG\r\n\x1a\n"): return "png", "image/png"
        if b[:3] == b"\xff\xd8\xff": return "jpg", "image/jpeg"
        if b[:6] in (b"GIF87a", b"GIF89a"): return "gif", "image/gif"
        if b[:4] == b"RIFF" and b[8:12] == b"WEBP": return "webp", "image/webp"
        return None, None

    def h_add_item(self, s, req):
        if s.role != "admin": return protocol.response(req, "ERROR", "Hanya Admin yang boleh menambahkan barang.")
        d = req.get("data", {})
        try:
            rid, start, step, dur = (int(d.get(k)) for k in ("room_id", "start_price", "bid_step", "duration_sec"))
        except (TypeError, ValueError):
            return protocol.response(req, "ERROR", "Room, harga awal, kelipatan, dan durasi harus berupa angka bulat.")
        name = str(d.get("name", "")).strip(); desc = str(d.get("description", "")).strip()
        if not name or len(name) > 100: return protocol.response(req, "ERROR", "Nama barang wajib diisi (maks. 100 karakter).")
        if len(desc) > 2000: return protocol.response(req, "ERROR", "Deskripsi maksimal 2000 karakter.")
        if start < 0: return protocol.response(req, "ERROR", "Harga awal tidak boleh negatif.")
        if step <= 0: return protocol.response(req, "ERROR", "Kelipatan penawaran harus lebih dari 0.")
        if not 30 <= dur <= 86400: return protocol.response(req, "ERROR", "Durasi lelang harus antara 30 detik dan 24 jam.")
        raw = None; ext = None
        if d.get("photo_b64"):
            try: raw = base64.b64decode(d["photo_b64"], validate=True)
            except (binascii.Error, ValueError, TypeError): return protocol.response(req, "ERROR", "Data foto tidak valid.")
            if len(raw) > self.MAX_PHOTO: return protocol.response(req, "ERROR", "Ukuran foto maksimal 5 MB.")
            ext, _ = self._sniff(raw)
            if not ext: return protocol.response(req, "ERROR", "Format foto harus PNG, JPG, GIF, atau WEBP.")
        saved = None
        try:
            with dbm.get_db() as db:
                room = db.execute("SELECT status FROM rooms WHERE id=?", (rid,)).fetchone()
                if not room: return protocol.response(req, "ERROR", "Room tidak ditemukan.")
                if room["status"] not in ("WAITING", "READY"):
                    return protocol.response(req, "ERROR", "Barang hanya bisa ditambahkan ke room yang belum dimulai.")
                if db.execute("SELECT 1 FROM items WHERE room_id=?", (rid,)).fetchone():
                    return protocol.response(req, "ERROR", "Room ini sudah memiliki barang.")
                rel = None
                if raw:
                    fname = f"{uuid.uuid4().hex}.{ext}"; saved = os.path.join(config.UPLOAD_DIR, fname)
                    with open(saved, "wb") as f: f.write(raw)
                    rel = "assets/uploads/" + fname
                db.execute("INSERT INTO items(room_id,name,description,photo_path,start_price,bid_step,duration_sec) VALUES(?,?,?,?,?,?,?)",
                           (rid, name, desc, rel, start, step, dur))
                db.execute("UPDATE rooms SET status='READY' WHERE id=?", (rid,))
        except Exception:
            if saved and os.path.exists(saved): os.remove(saved)
            raise
        self.room_changed(rid)
        return protocol.response(req, "SUCCESS", "Barang berhasil ditambahkan.", {"room_id": rid, "photo_path": rel})

    def h_delete_room(self, s, req):
        if s.role != "admin": return protocol.response(req, "ERROR", "Hanya Admin yang boleh menghapus room.")
        try: rid = int(req.get("data", {}).get("room_id"))
        except (TypeError, ValueError): return protocol.response(req, "ERROR", "ID room tidak valid.")
        with dbm.get_db() as db:
            r = db.execute("SELECT status FROM rooms WHERE id=?", (rid,)).fetchone()
            if not r: return protocol.response(req, "ERROR", "Room tidak ditemukan.")
            if r["status"] not in ("WAITING", "READY"):
                return protocol.response(req, "ERROR", "Hanya room yang belum dimulai yang dapat dihapus.")
            it = db.execute("SELECT photo_path FROM items WHERE room_id=?", (rid,)).fetchone()
            db.execute("DELETE FROM rooms WHERE id=?", (rid,))
        if it and it["photo_path"]:
            try: os.remove(os.path.join(config.UPLOAD_DIR, os.path.basename(it["photo_path"])))
            except OSError: pass
        with self.lock:
            for x in self.sessions:
                if x.role == "user" and x.room_id == rid: x.room_id = None
        self.room_changed(rid, deleted=True)
        return protocol.response(req, "SUCCESS", "Room dihapus.")

    def h_dashboard(self, s, req):
        if s.role != "admin": return protocol.response(req, "ERROR", "Hanya untuk Admin.")
        with dbm.get_db() as db:
            c = {r["status"]: r["n"] for r in db.execute("SELECT status,COUNT(*) n FROM rooms GROUP BY status")}
            one = lambda q: db.execute(q).fetchone()[0]
            data = {"total_rooms": sum(c.values()), "waiting": c.get("WAITING", 0), "ready": c.get("READY", 0),
                    "running": c.get("RUNNING", 0), "finished": c.get("FINISHED", 0),
                    "total_items": one("SELECT COUNT(*) FROM items"), "total_bids": one("SELECT COUNT(*) FROM bids"),
                    "total_users": one("SELECT COUNT(*) FROM users")}
            data["ready_full"] = one("SELECT COUNT(DISTINCT r.id) FROM rooms r JOIN room_participants p ON p.room_id=r.id WHERE r.status='READY'")
            data["ready_empty"] = data["ready"] - data["ready_full"]
            data["recent"] = [dict(r) for r in db.execute("""SELECT r.id,r.name,r.status,i.name AS item,
                (SELECT COUNT(*) FROM room_participants p WHERE p.room_id=r.id) AS participants
                FROM rooms r LEFT JOIN items i ON i.room_id=r.id ORDER BY r.id DESC LIMIT 5""")]
        with self.lock: data["online"] = sum(1 for x in self.sessions if x.role == "user")
        for r in data["recent"]: r["display"] = display_status(r["status"], r["participants"])
        return protocol.response(req, "SUCCESS", data=data)

    def h_photo(self, s, req):
        try: rid = int(req.get("data", {}).get("room_id"))
        except (TypeError, ValueError): return protocol.response(req, "ERROR", "ID room tidak valid.")
        with dbm.get_db() as db:
            it = db.execute("SELECT photo_path FROM items WHERE room_id=?", (rid,)).fetchone()
        if not it or not it["photo_path"]: return protocol.response(req, "ERROR", "Foto tidak ada.")
        try:
            with open(os.path.join(config.UPLOAD_DIR, os.path.basename(it["photo_path"])), "rb") as f: raw = f.read()
        except OSError: return protocol.response(req, "ERROR", "File foto tidak ditemukan.")
        return protocol.response(req, "SUCCESS", data={"mime": self._sniff(raw)[1], "photo_b64": base64.b64encode(raw).decode()})

    # ---------- Tahap 5: join room, ruang tunggu, presence, mulai lelang ----------
    def _rid(self, req):
        try: return int(req.get("data", {}).get("room_id"))
        except (TypeError, ValueError): return None

    def _room_row(self, db, rid):
        return db.execute("SELECT r.id,r.name,r.status,(SELECT COUNT(*) FROM room_participants p WHERE p.room_id=r.id) AS participants FROM rooms r WHERE r.id=?", (rid,)).fetchone()

    def room_changed(self, rid, deleted=False):
        """ROOM_STATUS_CHANGED ke semua yang login: hanya status & jumlah (tanpa nama peserta)."""
        if deleted: data = {"room_id": rid, "deleted": True}
        else:
            with dbm.get_db() as db: r = self._room_row(db, rid)
            if not r: return
            data = {"room_id": rid, "status": r["status"], "participants": r["participants"], "display": display_status(r["status"], r["participants"])}
        self.broadcast(protocol.event("ROOM_STATUS_CHANGED", data))

    def presence(self, rid, username, online):
        self.broadcast(protocol.event("PARTICIPANT_PRESENCE", {"room_id": rid, "username": username, "online": online}), room_id=rid)

    def _participants(self, db, rid, admin=False):
        with self.lock: on = {x.user_id for x in self.sessions if x.role == "user" and x.room_id == rid}
        out = []
        for r in db.execute("SELECT u.id,u.username,u.bal,u.hold,p.joined_at FROM room_participants p JOIN users u ON u.id=p.user_id WHERE p.room_id=? ORDER BY p.joined_at,p.rowid", (rid,)):
            d = {"username": r["username"], "online": r["id"] in on, "joined_at": r["joined_at"]}
            if admin:
                balance, held = int(r["bal"]), int(r["hold"])
                d.update(balance=str(balance), available=str(balance - held))
            out.append(d)
        return out

    def _state(self, db, rid, admin=False):
        r = self._room_row(db, rid)
        it = db.execute("SELECT name,description,start_price,bid_step,duration_sec,(photo_path IS NOT NULL) AS has_photo FROM items WHERE room_id=?", (rid,)).fetchone()
        parts = self._participants(db, rid, admin)
        return {"room": {"id": r["id"], "name": r["name"], "status": r["status"], "display": display_status(r["status"], r["participants"])},
                "item": dict(it) if it else None, "participants": parts, "count": len(parts)}

    def _view_state(self, s, req):
        """Hanya Admin atau peserta room tersebut yang boleh melihat daftar peserta."""
        rid = self._rid(req)
        if rid is None: return None, protocol.response(req, "ERROR", "ID room tidak valid.")
        with dbm.get_db() as db:
            member = s.role == "user" and db.execute("SELECT 1 FROM room_participants WHERE room_id=? AND user_id=?", (rid, s.user_id)).fetchone()
            if s.role != "admin" and not member: return None, protocol.response(req, "ERROR", "Anda bukan peserta room ini.")
            if not self._room_row(db, rid): return None, protocol.response(req, "ERROR", "Room tidak ditemukan.")
            return self._state(db, rid, admin=(s.role == "admin")), None

    def h_room_state(self, s, req):
        st, err = self._view_state(s, req)
        return err or protocol.response(req, "SUCCESS", data=st)

    def h_participants(self, s, req):
        st, err = self._view_state(s, req)
        return err or protocol.response(req, "SUCCESS", data={"participants": st["participants"], "count": st["count"]})

    def h_join_room(self, s, req):
        if s.role != "user": return protocol.response(req, "ERROR", "Hanya akun peserta yang dapat bergabung ke room.")
        rid = self._rid(req)           # identitas SELALU dari sesi login (s.user_id), bukan dari data request
        if rid is None: return protocol.response(req, "ERROR", "ID room tidak valid.")
        with dbm.get_db(immediate=True) as db:
            room = self._room_row(db, rid)
            if not room: return protocol.response(req, "ERROR", "Room tidak ditemukan.")
            if room["status"] == "RUNNING": return protocol.response(req, "ERROR", "Lelang di room ini sudah berlangsung.")
            if room["status"] == "FINISHED": return protocol.response(req, "ERROR", "Lelang di room ini sudah selesai.")
            if db.execute("SELECT 1 FROM room_participants WHERE room_id=? AND user_id=?", (rid, s.user_id)).fetchone():
                return protocol.response(req, "ERROR", "Anda sudah terdaftar di room ini.")
            other = db.execute("SELECT r.name FROM room_participants p JOIN rooms r ON r.id=p.room_id WHERE p.user_id=? AND p.left_at IS NULL", (s.user_id,)).fetchone()
            if other: return protocol.response(req, "ERROR", "Anda masih terdaftar di room \u201c%s\u201d. Keluar dari room itu terlebih dahulu." % other["name"])
            db.execute("INSERT INTO room_participants(room_id,user_id) VALUES(?,?)", (rid, s.user_id))
            s.room_id = rid
            state = self._state(db, rid)
        self.broadcast(protocol.event("PARTICIPANT_JOINED", {"room_id": rid, "username": s.username, "count": state["count"]}), room_id=rid)
        self.room_changed(rid)
        resp = protocol.response(req, "SUCCESS", "Anda berhasil bergabung ke %s." % state["room"]["name"], state)
        resp["code"] = "JOIN_ROOM_SUCCESS"
        return resp

    def h_leave_room(self, s, req):
        if s.role != "user": return protocol.response(req, "ERROR", "Hanya untuk peserta.")
        rid = self._rid(req)
        with dbm.get_db(immediate=True) as db:
            room = self._room_row(db, rid) if rid is not None else None
            if not room or not db.execute("SELECT 1 FROM room_participants WHERE room_id=? AND user_id=?", (rid, s.user_id)).fetchone():
                return protocol.response(req, "ERROR", "Anda tidak terdaftar di room ini.")
            if room["status"] != "WAITING" and room["status"] != "READY":
                return protocol.response(req, "ERROR", "Lelang sudah berlangsung/selesai, tidak dapat keluar dari room.")
            db.execute("DELETE FROM room_participants WHERE room_id=? AND user_id=?", (rid, s.user_id))
            count = db.execute("SELECT COUNT(*) FROM room_participants WHERE room_id=?", (rid,)).fetchone()[0]
        if s.room_id == rid: s.room_id = None
        self.broadcast(protocol.event("PARTICIPANT_LEFT", {"room_id": rid, "username": s.username, "count": count}), room_id=rid)
        self.room_changed(rid)
        return protocol.response(req, "SUCCESS", "Anda keluar dari room.")

    def h_start_auction(self, s, req):
        if s.role != "admin": return protocol.response(req, "ERROR", "Hanya Admin yang boleh memulai lelang.")
        rid = self._rid(req)
        if rid is None: return protocol.response(req, "ERROR", "ID room tidak valid.")
        with dbm.get_db(immediate=True) as db:
            room = self._room_row(db, rid)
            if not room: return protocol.response(req, "ERROR", "Room tidak ditemukan.")
            if room["status"] == "RUNNING": return protocol.response(req, "ERROR", "Lelang sudah berlangsung.")
            if room["status"] == "FINISHED": return protocol.response(req, "ERROR", "Lelang sudah selesai.")
            item = db.execute("SELECT name,description,start_price,bid_step,duration_sec FROM items WHERE room_id=?", (rid,)).fetchone()
            if room["status"] != "READY" or not item: return protocol.response(req, "ERROR", "Room belum memiliki barang. Tambahkan barang terlebih dahulu.")
            if room["participants"] < 1: return protocol.response(req, "ERROR", "Belum ada peserta yang bergabung.")
            db.execute("UPDATE rooms SET status='RUNNING', started_at=CURRENT_TIMESTAMP WHERE id=?", (rid,))
            started = db.execute("SELECT started_at FROM rooms WHERE id=?", (rid,)).fetchone()[0]
        self.broadcast(protocol.event("AUCTION_STARTED", {"room_id": rid, "room_name": room["name"], "item": dict(item), "started_at": started}), room_id=rid)
        self.room_changed(rid)
        return protocol.response(req, "SUCCESS", "Lelang dimulai.", {"room_id": rid, "participants": room["participants"]})

    # ---------- loop koneksi ----------
    def handle_client(self, conn, addr):
        s = Session(conn, addr)
        with self.lock: self.sessions.add(s)
        print(f"[+] {addr} terhubung")
        try:
            f = conn.makefile("rb")
            for line in f:                      # framing: satu baris = satu pesan
                if not line.strip(): continue
                try:
                    req = protocol.decode(line)
                    action = req.get("action")
                    if action not in ("REGISTER","LOGIN") and not s.role:
                        resp = protocol.response(req, "ERROR", "Silakan login terlebih dahulu.")
                    elif action in self.handlers:
                        resp = self.handlers[action](s, req)
                    else:
                        resp = protocol.response(req, "ERROR", f"Aksi '{action}' belum tersedia.")
                except ValueError:
                    resp = {"type":"RESPONSE","status":"ERROR","message":"JSON tidak valid."}
                except Exception as e:
                    print("[!] error:", e); resp = {"type":"RESPONSE","status":"ERROR","message":"Kesalahan server."}
                s.send(resp)
        except OSError:
            pass
        finally:
            with self.lock: self.sessions.discard(s)
            if s.role == "user" and s.room_id and not s.replaced: self.presence(s.room_id, s.username, False)
            conn.close(); print(f"[-] {addr} terputus ({s.username})")

    def run(self):
        dbm.init_db()
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((config.SERVER_HOST, config.SERVER_PORT)); srv.listen(128)
        print(f"Server aktif di port {config.SERVER_PORT}")
        while True:
            conn, addr = srv.accept()
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            threading.Thread(target=self.handle_client, args=(conn, addr), daemon=True).start()

if __name__ == "__main__":
    AuctionServer().run()

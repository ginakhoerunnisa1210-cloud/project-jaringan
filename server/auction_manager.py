"""Live chat, saldo (hold), live auction, pemenang, riwayat. Mewarisi AuctionServer (Tahap 1-5) tanpa mengubahnya."""
import re, socket, sqlite3, threading, time
from shared import protocol
from server import database as dbm, migrations, share
from server.server import AuctionServer as BaseServer, Session, display_status

MAXI = 2 ** 63 - 1
MAX_LINE = 10 * 1024 * 1024
MONEY_RE = re.compile(r"[0-9]{1,1000}")        # praktis tanpa batas; tetap presisi (int Python + TEXT di SQLite)
IDEMPOTENCY_KEY_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", re.I)
rp = lambda n: "Rp" + f"{int(n):,}".replace(",", ".")

def parse_money(v):
    if isinstance(v, bool): return None
    if isinstance(v, int): return v if v >= 0 else None
    if isinstance(v, str) and MONEY_RE.fullmatch(v.strip()): return int(v.strip())
    return None

class FullServer(BaseServer):
    USER_RE = re.compile(r"[^\x00-\x1f\x7f]{3,30}")

    @staticmethod
    def password_error(password):
        if not 8 <= len(password) <= 100:
            return "Password harus 8-100 karakter."
        if not re.search(r"[a-z]", password):
            return "Password harus mengandung huruf kecil."
        if not re.search(r"[A-Z]", password):
            return "Password harus mengandung huruf besar."
        if not re.search(r"[0-9]", password):
            return "Password harus mengandung angka."
        if not re.search(r"[^A-Za-z0-9]", password):
            return "Password harus mengandung karakter khusus."
        return None

    def __init__(self):
        super().__init__()
        self.auction_lock = threading.RLock()       # menyerialkan bid + broadcast -> urutan event konsisten
        self.handlers.update({"TOP_UP": self.h_top_up, "SEND_MESSAGE": self.h_send_message, "GET_CHAT_HISTORY": self.h_chat_history, "PLACE_BID": self.h_place_bid,
                              "END_AUCTION": self.h_end_auction, "CANCEL_AUCTION": self.h_cancel_auction,
                              "GET_AUCTION_HISTORY": self.h_auction_history, "GET_BID_HISTORY": self.h_bid_history,
                              "GET_BALANCE_HISTORY": self.h_balance_history,
                              "SHARE_ROOM": lambda s, req: share.share_room(self, s, req),
                              "RESOLVE_SHARE": lambda s, req: share.resolve_share(self, s, req)})

    # ---------- util saldo ----------
    def _money(self, db, uid):
        r = db.execute("SELECT bal,hold FROM users WHERE id=?", (uid,)).fetchone()
        return int(r["bal"]), int(r["hold"])
    def _set_money(self, db, uid, bal, hold):
        if bal < 0 or hold < 0 or hold > bal: raise RuntimeError("invarian saldo dilanggar")
        db.execute("UPDATE users SET bal=?, hold=? WHERE id=?", (str(bal), str(hold), uid))
    def _txn(self, db, uid, rid, kind, amount, bal, hold, note, idempotency_key=None):
        db.execute("INSERT INTO balance_transactions(user_id,room_id,kind,amount,amount_txt,bal_after,hold_after,note,idempotency_key) VALUES(?,?,?,?,?,?,?,?,?)",
                   (uid, rid, kind, min(amount, MAXI), str(amount), str(bal), str(hold), note, idempotency_key))
    def _bal_event(self, bal, hold): return protocol.event("BALANCE_UPDATED", {"balance": str(bal), "held": str(hold), "available": str(bal - hold)})
    def send_user(self, uid, ev):
        with self.lock: ts = [x for x in self.sessions if x.role == "user" and x.user_id == uid]
        for x in ts: x.send(ev)
    def _set_user_room(self, uid, rid):
        with self.lock:
            sessions = [x for x in self.sessions if x.role == "user" and x.user_id == uid]
            for session in sessions: session.room_id = rid
        event = protocol.event("ACTIVE_ROOM_CHANGED", {"room_id": rid})
        for session in sessions: session.send(event)

    # ---------- registrasi + saldo awal ----------
    def h_register(self, s, req):
        d = req.get("data", {}); u = str(d.get("username", "")).strip(); p = str(d.get("password", ""))
        if not self.USER_RE.fullmatch(u): return protocol.response(req, "ERROR", "Username tidak boleh kosong, harus 3-30 karakter, dan tidak boleh mengandung karakter kontrol.")
        password_error = self.password_error(p)
        if password_error: return protocol.response(req, "ERROR", password_error)
        bal = parse_money(d.get("balance"))
        if bal is None or bal < 1: return protocol.response(req, "ERROR", "Saldo awal wajib diisi berupa angka bulat positif (tanpa titik, koma, atau huruf).")
        pw = dbm.hash_password(p)
        try:
            with dbm.get_db(immediate=True) as db:
                if db.execute("SELECT 1 FROM admin WHERE lower(username)=lower(?)", (u,)).fetchone() or db.execute("SELECT 1 FROM users WHERE lower(username)=lower(?)", (u,)).fetchone():
                    return protocol.response(req, "ERROR", "Username sudah dipakai.")
                uid = db.execute("INSERT INTO users(username,password_hash,balance,held,bal,hold) VALUES(?,?,?,0,?,'0')", (u, pw, min(bal, MAXI), str(bal))).lastrowid
                self._txn(db, uid, None, "INITIAL", bal, bal, 0, "Saldo awal saat registrasi")
        except sqlite3.IntegrityError:
            return protocol.response(req, "ERROR", "Username sudah dipakai.")
        return protocol.response(req, "SUCCESS", "Registrasi berhasil.", {"username": u, "balance": str(bal)})

    def h_login(self, s, req):
        d = req.get("data", {}); u = str(d.get("username", "")); p = str(d.get("password", "")); role = "admin" if d.get("role") == "admin" else "user"
        with dbm.get_db() as db:
            row = db.execute("SELECT * FROM %s WHERE username=?" % ("admin" if role == "admin" else "users"), (u,)).fetchone()
        if not row or not dbm.verify_password(p, row["password_hash"]):
            return protocol.response(req, "ERROR", "Username atau password salah.")
        with self.lock:
            if s.role and (s.role != role or s.user_id != row["id"]):
                return protocol.response(req, "ERROR", "Koneksi ini sudah login sebagai akun lain.")
            s.role, s.user_id, s.username = role, row["id"], row["username"]
        data = {"role": s.role, "username": s.username}
        if s.role == "user":
            bal, hold = int(row["bal"]), int(row["hold"])
            data.update(balance=str(bal), held=str(hold), available=str(bal - hold))
            with dbm.get_db() as db:
                ar = db.execute("SELECT p.room_id FROM room_participants p JOIN rooms r ON r.id=p.room_id WHERE p.user_id=? AND p.left_at IS NULL LIMIT 1", (s.user_id,)).fetchone()
            data["active_room"] = ar["room_id"] if ar else None
            if ar:
                self._set_user_room(s.user_id, ar["room_id"])
                self.presence(ar["room_id"], s.username, True)
        return protocol.response(req, "SUCCESS", "Login berhasil.", data)

    def h_balance(self, s, req):
        if s.role != "user": return protocol.response(req, "ERROR", "Hanya untuk peserta.")
        with dbm.get_db() as db: bal, hold = self._money(db, s.user_id)
        return protocol.response(req, "SUCCESS", data={"balance": str(bal), "held": str(hold), "available": str(bal - hold)})

    def h_top_up(self, s, req):
        if s.role != "user": return protocol.response(req, "ERROR", "Hanya peserta yang dapat menambah saldo.")
        data = req.get("data", {})
        amount = parse_money(data.get("amount"))
        if amount is None or amount < 1:
            return protocol.response(req, "ERROR", "Nominal tambah saldo harus berupa angka bulat positif.")
        key = data.get("idempotency_key")
        if not isinstance(key, str) or not IDEMPOTENCY_KEY_RE.fullmatch(key):
            return protocol.response(req, "ERROR", "Kunci transaksi tambah saldo tidak valid.")
        key = key.lower()

        duplicate = False
        with dbm.get_db(immediate=True) as db:
            # Satu-satunya sumber kebenaran: keanggotaan di database yang belum ditinggalkan.
            if db.execute("SELECT 1 FROM room_participants WHERE user_id=? AND left_at IS NULL", (s.user_id,)).fetchone():
                return protocol.response(req, "ERROR", "Tambah saldo terkunci. Tekan Keluar Room terlebih dahulu.")

            prior = db.execute(
                "SELECT kind,amount_txt FROM balance_transactions WHERE user_id=? AND idempotency_key=?",
                (s.user_id, key),
            ).fetchone()
            if prior:
                if prior["kind"] != "TOP_UP" or prior["amount_txt"] != str(amount):
                    return protocol.response(req, "ERROR", "Kunci transaksi sudah digunakan untuk nominal lain.")
                duplicate = True
                bal, hold = self._money(db, s.user_id)
                txn_id = db.execute(
                    "SELECT id FROM balance_transactions WHERE user_id=? AND idempotency_key=?",
                    (s.user_id, key),
                ).fetchone()["id"]
            else:
                bal, hold = self._money(db, s.user_id)
                bal += amount
                self._set_money(db, s.user_id, bal, hold)
                self._txn(db, s.user_id, None, "TOP_UP", amount, bal, hold, "Tambah saldo peserta", key)
                txn_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]

        self.send_user(s.user_id, self._bal_event(bal, hold))
        message = "Permintaan tambah saldo sudah diproses." if duplicate else "Saldo berhasil ditambahkan."
        return protocol.response(req, "SUCCESS", message, {
            "transaction_id": txn_id, "amount": str(amount), "balance": str(bal),
            "held": str(hold), "available": str(bal - hold),
        })

    def h_add_item(self, s, req):
        for k in ("start_price", "bid_step"):
            try: v = int(req.get("data", {}).get(k))
            except (TypeError, ValueError): continue
            if v > 10 ** 15: return protocol.response(req, "ERROR", "Harga awal/kelipatan maksimal Rp1.000.000.000.000.000.")
        return super().h_add_item(s, req)

    # ---------- state ruang / lelang ----------
    def _snapshot(self, db, rid, item, status):
        last = db.execute("SELECT b.id,b.amount_txt,u.username FROM bids b JOIN users u ON u.id=b.user_id WHERE b.room_id=? ORDER BY b.id DESC LIMIT 1", (rid,)).fetchone()
        cnt = db.execute("SELECT COUNT(*) FROM bids WHERE room_id=?", (rid,)).fetchone()[0]
        end = db.execute("SELECT end_epoch FROM rooms WHERE id=?", (rid,)).fetchone()[0]
        rem = max(0, int((end - time.time()) * 1000)) if status == "RUNNING" and end else 0
        snap = {"bid_count": cnt, "highest": last["amount_txt"] if last else None, "highest_id": last["id"] if last else 0,
                "leader": last["username"] if last else None, "remaining_ms": rem}
        if item: snap["min_bid"] = str((int(last["amount_txt"]) if last else item["start_price"]) + item["bid_step"])
        snap["bids"] = [dict(r) for r in db.execute("SELECT b.id,u.username,b.amount_txt AS amount,b.created_at FROM bids b JOIN users u ON u.id=b.user_id WHERE b.room_id=? ORDER BY b.id DESC LIMIT 30", (rid,))]
        return snap

    def _result(self, db, rid):
        r = db.execute("SELECT a.outcome,a.reason,a.final_price_txt,a.total_bids,a.ended_at,u.username AS winner FROM auction_results a LEFT JOIN users u ON u.id=a.winner_id WHERE a.room_id=?", (rid,)).fetchone()
        return {"outcome": r["outcome"], "reason": r["reason"], "final_price": r["final_price_txt"], "total_bids": r["total_bids"], "ended_at": r["ended_at"], "winner": r["winner"]} if r else None

    def _state(self, db, rid, admin=False):
        st = super()._state(db, rid, admin)
        st["auction"] = self._snapshot(db, rid, st["item"], st["room"]["status"])
        st["result"] = self._result(db, rid) if st["room"]["status"] == "FINISHED" else None
        return st

    # ---------- chat ----------
    def post_chat(self, rid, sender, role, text):
        with dbm.get_db() as db:
            cur = db.execute("INSERT INTO chat_messages(room_id,sender,message,sender_role) VALUES(?,?,?,?)", (rid, sender, text, role))
            msg = dict(db.execute("SELECT id,room_id,sender,sender_role AS role,message,created_at FROM chat_messages WHERE id=?", (cur.lastrowid,)).fetchone())
        self.broadcast(protocol.event("NEW_MESSAGE", msg), room_id=rid)
        return msg

    def _can_access(self, db, s, rid):
        if s.role == "admin": return True
        return s.role == "user" and db.execute("SELECT 1 FROM room_participants WHERE room_id=? AND user_id=?", (rid, s.user_id)).fetchone() is not None

    def h_send_message(self, s, req):
        rid = self._rid(req); text = str(req.get("data", {}).get("message", "")).strip()    # pengirim SELALU dari sesi
        if rid is None: return protocol.response(req, "ERROR", "ID room tidak valid.")
        if not text: return protocol.response(req, "ERROR", "Pesan tidak boleh kosong.")
        if len(text) > 500: return protocol.response(req, "ERROR", "Pesan maksimal 500 karakter.")
        with dbm.get_db() as db:
            room = db.execute("SELECT status FROM rooms WHERE id=?", (rid,)).fetchone()
            if not room: return protocol.response(req, "ERROR", "Room tidak ditemukan.")
            if not self._can_access(db, s, rid): return protocol.response(req, "ERROR", "Anda bukan peserta room ini.")
            if room["status"] == "FINISHED": return protocol.response(req, "ERROR", "Lelang sudah selesai, chat ditutup.")
        sender, role = ("Admin", "admin") if s.role == "admin" else (s.username, "user")
        return protocol.response(req, "SUCCESS", "Pesan terkirim.", {"message": self.post_chat(rid, sender, role, text)})

    def h_chat_history(self, s, req):
        rid = self._rid(req)
        with dbm.get_db() as db:
            if rid is None or not db.execute("SELECT 1 FROM rooms WHERE id=?", (rid,)).fetchone() or not self._can_access(db, s, rid):
                return protocol.response(req, "ERROR", "Anda bukan peserta room ini.")
            rows = db.execute("SELECT id,room_id,sender,sender_role AS role,message,created_at FROM chat_messages WHERE room_id=? ORDER BY id DESC LIMIT 300", (rid,)).fetchall()
        return protocol.response(req, "SUCCESS", data={"messages": [dict(r) for r in reversed(rows)]})

    # ---------- mulai lelang (timer berbasis waktu server) ----------
    def h_start_auction(self, s, req):
        if s.role != "admin": return protocol.response(req, "ERROR", "Hanya Admin yang boleh memulai lelang.")
        rid = self._rid(req)
        if rid is None: return protocol.response(req, "ERROR", "ID room tidak valid.")
        with self.auction_lock:
            with dbm.get_db(immediate=True) as db:
                room = self._room_row(db, rid)
                if not room: return protocol.response(req, "ERROR", "Room tidak ditemukan.")
                if room["status"] == "RUNNING": return protocol.response(req, "ERROR", "Lelang sudah berlangsung.")
                if room["status"] == "FINISHED": return protocol.response(req, "ERROR", "Lelang sudah selesai.")
                item = db.execute("SELECT name,description,start_price,bid_step,duration_sec FROM items WHERE room_id=?", (rid,)).fetchone()
                if room["status"] != "READY" or not item: return protocol.response(req, "ERROR", "Room belum memiliki barang. Tambahkan barang terlebih dahulu.")
                if room["participants"] < 1: return protocol.response(req, "ERROR", "Belum ada peserta yang bergabung.")
                now = time.time()
                db.execute("UPDATE rooms SET status='RUNNING', started_at=CURRENT_TIMESTAMP, start_epoch=?, end_epoch=? WHERE id=?", (now, now + item["duration_sec"], rid))
                started = db.execute("SELECT started_at FROM rooms WHERE id=?", (rid,)).fetchone()[0]
                snap = self._snapshot(db, rid, dict(item), "RUNNING")
            self.broadcast(protocol.event("AUCTION_STARTED", {"room_id": rid, "room_name": room["name"], "item": dict(item), "started_at": started, "auction": snap}), room_id=rid)
            self.room_changed(rid)
            self.post_chat(rid, "Server", "system", f"Lelang {item['name']} dimulai. Harga awal {rp(item['start_price'])}, kelipatan {rp(item['bid_step'])}.")
        return protocol.response(req, "SUCCESS", "Lelang dimulai.", {"room_id": rid, "participants": room["participants"]})

    def h_join_room(self, s, req):
        response = super().h_join_room(s, req)
        if response.get("status") == "SUCCESS":
            self._set_user_room(s.user_id, s.room_id)
        return response

    def h_leave_room(self, s, req):
        rid = self._rid(req)
        if s.role == "user" and rid is not None:
            with dbm.get_db(immediate=True) as db:
                fin = db.execute("SELECT r.status FROM rooms r JOIN room_participants p ON p.room_id=r.id WHERE r.id=? AND p.user_id=?", (rid, s.user_id)).fetchone()
                finished = bool(fin) and fin["status"] == "FINISHED"
                if finished:   # baris tetap disimpan untuk riwayat; hanya ditandai sudah keluar
                    db.execute("UPDATE room_participants SET left_at=COALESCE(left_at,CURRENT_TIMESTAMP) WHERE room_id=? AND user_id=?", (rid, s.user_id))
            if finished:
                self._set_user_room(s.user_id, None)
                return protocol.response(req, "SUCCESS", "Kembali ke dashboard.")
        response = super().h_leave_room(s, req)
        if response.get("status") == "SUCCESS" and s.role == "user":
            self._set_user_room(s.user_id, None)
        return response

    # ---------- bid ----------
    def h_place_bid(self, s, req):
        def rej(msg):
            r = protocol.response(req, "ERROR", msg); r["code"] = "BID_REJECTED"; return r
        if s.role != "user": return rej("Hanya peserta yang dapat mengajukan penawaran.")
        rid = self._rid(req); amount = parse_money(req.get("data", {}).get("amount"))   # identitas = sesi, bukan data request
        if rid is None: return rej("ID room tidak valid.")
        if amount is None or amount < 1: return rej("Nominal penawaran harus berupa angka bulat positif.")
        with self.auction_lock:
            with dbm.get_db(immediate=True) as db:
                room = db.execute("SELECT name,status,end_epoch FROM rooms WHERE id=?", (rid,)).fetchone()
                if not room: return rej("Room tidak ditemukan.")
                if not db.execute("SELECT 1 FROM room_participants WHERE room_id=? AND user_id=?", (rid, s.user_id)).fetchone(): return rej("Anda bukan peserta room ini.")
                if room["status"] in ("WAITING", "READY"): return rej("Lelang belum dimulai.")
                if room["status"] == "FINISHED": return rej("Lelang sudah selesai.")
                if not room["end_epoch"] or time.time() >= room["end_epoch"]: return rej("Waktu lelang telah habis.")
                item = db.execute("SELECT start_price,bid_step FROM items WHERE room_id=?", (rid,)).fetchone()
                start, step = item["start_price"], item["bid_step"]
                last = db.execute("SELECT id,user_id,amount_txt FROM bids WHERE room_id=? ORDER BY id DESC LIMIT 1", (rid,)).fetchone()
                high = int(last["amount_txt"]) if last else None
                minimum = (high if last else start) + step
                if last and amount <= high: return rej(f"Penawaran harus lebih tinggi dari harga tertinggi saat ini ({rp(high)}).")
                if amount < minimum: return rej(f"Penawaran minimal {rp(minimum)}.")
                if (amount - start) % step: return rej(f"Nominal harus mengikuti kelipatan {rp(step)} dari harga awal {rp(start)}.")
                bal, hold = self._money(db, s.user_id)
                self_lead = bool(last) and last["user_id"] == s.user_id
                need = amount - (high if self_lead else 0)               # menaikkan bid sendiri: hanya selisih yang ditahan
                if bal - hold < need: return rej(f"Saldo tidak mencukupi. Dibutuhkan tambahan {rp(need)}, saldo tersedia {rp(bal - hold)}.")
                hold += need; self._set_money(db, s.user_id, bal, hold)
                self._txn(db, s.user_id, rid, "HOLD", need, bal, hold, f"Penawaran {rp(amount)} di {room['name']}")
                prev = None
                if last and not self_lead:                                # penawar sebelumnya dikalahkan -> hold dilepas
                    pb, ph = self._money(db, last["user_id"]); ph -= high
                    self._set_money(db, last["user_id"], pb, ph)
                    self._txn(db, last["user_id"], rid, "RELEASE", high, pb, ph, "Dikalahkan penawar lain")
                    prev = (last["user_id"], pb, ph)
                bid_id = db.execute("INSERT INTO bids(room_id,user_id,amount,amount_txt) VALUES(?,?,?,?)", (rid, s.user_id, min(amount, MAXI), str(amount))).lastrowid
                cnt = db.execute("SELECT COUNT(*) FROM bids WHERE room_id=?", (rid,)).fetchone()[0]
                created = db.execute("SELECT created_at FROM bids WHERE id=?", (bid_id,)).fetchone()[0]
                remaining = int((room["end_epoch"] - time.time()) * 1000)
            self.broadcast(protocol.event("NEW_BID", {"room_id": rid, "bid_id": bid_id, "username": s.username, "amount": str(amount), "min_bid": str(amount + step),
                                                      "bid_count": cnt, "remaining_ms": remaining, "created_at": created}), room_id=rid)
            self.send_user(s.user_id, self._bal_event(bal, hold))
            if prev: self.send_user(prev[0], self._bal_event(prev[1], prev[2]))
            self.post_chat(rid, "Server", "system", f"Penawaran {s.username} diterima. Harga tertinggi sekarang {rp(amount)}.")
        resp = protocol.response(req, "SUCCESS", "Penawaran diterima.", {"bid_id": bid_id, "amount": str(amount), "balance": str(bal), "held": str(hold), "available": str(bal - hold)})
        resp["code"] = "BID_ACCEPTED"
        return resp

    # ---------- akhir lelang (idempoten) ----------
    def finish(self, rid, reason, cancel=False):
        with self.auction_lock:
            with dbm.get_db(immediate=True) as db:
                room = db.execute("SELECT name,status FROM rooms WHERE id=?", (rid,)).fetchone()
                if not room or room["status"] != "RUNNING": return None          # sudah selesai / belum mulai -> tidak diproses ulang
                item = db.execute("SELECT name FROM items WHERE room_id=?", (rid,)).fetchone()
                last = db.execute("SELECT user_id,amount_txt FROM bids WHERE room_id=? ORDER BY id DESC LIMIT 1", (rid,)).fetchone()
                cnt = db.execute("SELECT COUNT(*) FROM bids WHERE room_id=?", (rid,)).fetchone()[0]
                winner = price = money = None; outcome = "CANCELLED" if cancel else "NO_WINNER"; wid = None
                if last:
                    amt = int(last["amount_txt"]); lid = last["user_id"]; bal, hold = self._money(db, lid)
                    lname = db.execute("SELECT username FROM users WHERE id=?", (lid,)).fetchone()[0]
                    hold -= amt
                    if cancel:
                        self._set_money(db, lid, bal, hold); self._txn(db, lid, rid, "RELEASE", amt, bal, hold, f"Lelang {room['name']} dibatalkan")
                    else:
                        bal -= amt; self._set_money(db, lid, bal, hold); self._txn(db, lid, rid, "CHARGE", amt, bal, hold, f"Memenangkan {item['name']} di {room['name']}")
                        outcome, winner, price, wid = "WINNER", lname, amt, lid
                    money = (lid, bal, hold)
                db.execute("UPDATE rooms SET status='FINISHED', ended_at=CURRENT_TIMESTAMP, winner_id=?, final_price=?, final_price_txt=? WHERE id=?",
                           (wid, min(price, MAXI) if price else None, str(price) if price else None, rid))
                db.execute("INSERT INTO auction_results(room_id,outcome,reason,winner_id,final_price_txt,total_bids) VALUES(?,?,?,?,?,?)",
                           (rid, outcome, reason, wid, str(price) if price else None, cnt))
            res = {"room_id": rid, "room_name": room["name"], "item_name": item["name"] if item else None, "outcome": outcome, "reason": reason,
                   "winner": winner, "final_price": str(price) if price else None, "total_bids": cnt}
            self.broadcast(protocol.event("AUCTION_ENDED", res), room_id=rid)
            if winner: self.broadcast(protocol.event("AUCTION_WINNER", {"room_id": rid, "winner": winner, "final_price": str(price), "item_name": res["item_name"]}), room_id=rid)
            if money: self.send_user(money[0], self._bal_event(money[1], money[2]))
            self.room_changed(rid)
            txt = {"WINNER": f"Lelang selesai. Pemenang: {winner} dengan {rp(price) if price else ''}.", "NO_WINNER": "Lelang selesai tanpa pemenang (tidak ada penawaran).",
                   "CANCELLED": "Lelang dibatalkan oleh Admin. Semua dana yang ditahan dilepaskan."}[outcome]
            self.post_chat(rid, "Server", "system", txt)
            return res

    def _admin_finish(self, s, req, cancel):
        if s.role != "admin": return protocol.response(req, "ERROR", "Hanya Admin yang boleh melakukan ini.")
        rid = self._rid(req)
        res = self.finish(rid, "CANCEL" if cancel else "ADMIN", cancel) if rid is not None else None
        if res is None: return protocol.response(req, "ERROR", "Lelang tidak sedang berlangsung (belum dimulai atau sudah selesai).")
        return protocol.response(req, "SUCCESS", "Lelang dibatalkan." if cancel else "Lelang diakhiri.", res)
    def h_end_auction(self, s, req): return self._admin_finish(s, req, False)
    def h_cancel_auction(self, s, req): return self._admin_finish(s, req, True)

    def _scheduler(self):
        """Penyelesai timer berbasis waktu server; aman terhadap restart (membaca end_epoch dari database)."""
        while True:
            time.sleep(0.4)
            try:
                with dbm.get_db() as db:
                    ids = [r["id"] for r in db.execute("SELECT id FROM rooms WHERE status='RUNNING' AND end_epoch IS NOT NULL AND end_epoch<=?", (time.time(),))]
                for rid in ids: self.finish(rid, "TIMER")
            except Exception as e: print("[!] scheduler:", e)

    # ---------- riwayat ----------
    def h_auction_history(self, s, req):
        uid = s.user_id if s.role == "user" else None
        join = "JOIN room_participants me ON me.room_id=r.id AND me.user_id=?" if uid else ""
        q = f"""SELECT r.id,r.name,r.status,r.created_at,r.started_at,r.ended_at,i.name AS item,i.start_price,i.bid_step,
          (SELECT COUNT(*) FROM room_participants p WHERE p.room_id=r.id) AS participants,
          (SELECT COUNT(*) FROM bids b WHERE b.room_id=r.id) AS bid_count,
          a.outcome,a.reason,a.final_price_txt AS final_price,w.username AS winner,a.winner_id,
          (SELECT b.amount_txt FROM bids b WHERE b.room_id=r.id AND b.user_id=? ORDER BY b.id DESC LIMIT 1) AS my_last_bid,
          (SELECT COUNT(*) FROM bids b WHERE b.room_id=r.id AND b.user_id=?) AS my_bids
          FROM rooms r {join} LEFT JOIN items i ON i.room_id=r.id LEFT JOIN auction_results a ON a.room_id=r.id LEFT JOIN users w ON w.id=a.winner_id
          ORDER BY r.id DESC LIMIT 500"""
        with dbm.get_db() as db: rows = [dict(r) for r in db.execute(q, [uid or 0, uid or 0] + ([uid] if uid else []))]
        for r in rows:
            r["display"] = display_status(r["status"], r["participants"])
            if uid:
                r["my_result"] = "ONGOING" if r["status"] != "FINISHED" else ("WIN" if r["winner_id"] == uid else "LOSE") if r["outcome"] == "WINNER" else (r["outcome"] or "-")
            r.pop("winner_id")
        return protocol.response(req, "SUCCESS", data={"auctions": rows})

    def h_bid_history(self, s, req):
        rid = self._rid(req)
        with dbm.get_db() as db:
            if rid is None or not db.execute("SELECT 1 FROM rooms WHERE id=?", (rid,)).fetchone() or not self._can_access(db, s, rid):
                return protocol.response(req, "ERROR", "Anda bukan peserta room ini.")
            rows = db.execute("SELECT b.id,u.username,b.amount_txt AS amount,b.created_at FROM bids b JOIN users u ON u.id=b.user_id WHERE b.room_id=? ORDER BY b.id", (rid,)).fetchall()
        return protocol.response(req, "SUCCESS", data={"bids": [dict(r) for r in rows]})

    def h_balance_history(self, s, req):
        where, args = "WHERE t.user_id=?", [s.user_id]
        if s.role == "admin":
            uname = req.get("data", {}).get("username")
            where, args = ("WHERE u.username=?", [str(uname)]) if uname else ("", [])
        q = f"""SELECT t.id,u.username,r.name AS room,t.room_id,t.kind,COALESCE(t.amount_txt,CAST(t.amount AS TEXT)) AS amount,t.bal_after,t.hold_after,t.note,t.created_at
                FROM balance_transactions t JOIN users u ON u.id=t.user_id LEFT JOIN rooms r ON r.id=t.room_id {where} ORDER BY t.id DESC LIMIT 500"""
        with dbm.get_db() as db: rows = [dict(r) for r in db.execute(q, args)]
        return protocol.response(req, "SUCCESS", data={"transactions": rows})

    # ---------- koneksi (versi diperkeras: batas ukuran baris & validasi bentuk request) ----------
    def handle_client(self, conn, addr):
        s = Session(conn, addr)
        with self.lock: self.sessions.add(s)
        print(f"[+] {addr} terhubung")
        try:
            f = conn.makefile("rb")
            for line in iter(lambda: f.readline(MAX_LINE), b""):
                if len(line) >= MAX_LINE and not line.endswith(b"\n"): break      # baris terlalu panjang -> putus koneksi
                if not line.strip(): continue
                try:
                    req = protocol.decode(line)
                    if not isinstance(req, dict): raise ValueError
                    if not isinstance(req.get("data", {}), dict): req["data"] = {}
                    action = req.get("action")
                    if action not in ("REGISTER", "LOGIN") and not s.role: resp = protocol.response(req, "ERROR", "Silakan login terlebih dahulu.")
                    elif action in self.handlers: resp = self.handlers[action](s, req)
                    else: resp = protocol.response(req, "ERROR", f"Aksi '{action}' tidak dikenal.")
                except ValueError:
                    resp = {"type": "RESPONSE", "status": "ERROR", "message": "JSON tidak valid."}
                except Exception as e:
                    print("[!] error:", repr(e)); resp = {"type": "RESPONSE", "id": req.get("id") if isinstance(locals().get("req"), dict) else None, "status": "ERROR", "message": "Kesalahan server."}
                s.send(resp)
        except OSError: pass
        finally:
            with self.lock:
                self.sessions.discard(s)
                still_online = any(
                    session.role == "user" and session.user_id == s.user_id and session.room_id == s.room_id
                    for session in self.sessions
                )
            if s.role == "user" and s.room_id and not still_online and not s.replaced:
                self.presence(s.room_id, s.username, False)
            conn.close(); print(f"[-] {addr} terputus ({s.username})")

    def run(self):
        dbm.init_db(); migrations.migrate()
        threading.Thread(target=self._scheduler, daemon=True).start()
        super().run()

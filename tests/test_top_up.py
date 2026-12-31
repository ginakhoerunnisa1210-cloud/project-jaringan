"""Isolated integration test for authenticated, idempotent participant balance top-ups."""
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print("PASS " + name)


class Peer:
    def __init__(self, port):
        from client.network import NetworkClient

        self.events = []
        self.net = NetworkClient(on_event=self.events.append)
        self.net.connect("127.0.0.1", port)

    def request(self, action, data=None):
        return self.net.request(action, data or {})

    def login(self, username, password="Rahasia1!", role="user"):
        return self.request("LOGIN", {"username": username, "password": password, "role": role})

    def wait_event(self, name, predicate=lambda data: True, timeout=3):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any(event["event"] == name and predicate(event["data"]) for event in self.events):
                return True
            time.sleep(0.03)
        return False

    def close(self):
        self.net.close()


def main():
    from shared import config

    with tempfile.TemporaryDirectory(prefix="auction-topup-") as temp:
        port = free_port()
        db_path = os.path.join(temp, "auction.db")
        upload_path = os.path.join(temp, "uploads")
        os.makedirs(upload_path)
        env = os.environ.copy()
        env.update({
            "AUCTION_DB_PATH": db_path,
            "AUCTION_UPLOAD_DIR": upload_path,
            "AUCTION_SERVER_HOST": "127.0.0.1",
            "AUCTION_SERVER_PORT": str(port),
        })
        log_path = os.path.join(temp, "server.log")
        with open(log_path, "w", encoding="utf-8") as log:
            server = subprocess.Popen(
                [sys.executable, "-u", "-m", "server.main"],
                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
        peers = []
        try:
            ready = False
            for _ in range(120):
                if server.poll() is not None:
                    break
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                        ready = True
                        break
                except OSError:
                    time.sleep(0.1)
            if not ready:
                with open(log_path, encoding="utf-8") as log:
                    raise RuntimeError("Server gagal start:\n" + log.read())

            admin = Peer(port)
            anonymous = Peer(port)
            first = Peer(port)
            mirror = Peer(port)
            other = Peer(port)
            peers.extend((admin, anonymous, first, mirror, other))
            check("request tanpa login ditolak", anonymous.request("TOP_UP", {
                "amount": "500", "idempotency_key": str(uuid.uuid4()),
            }).get("status") == "ERROR")
            check("request tambah saldo Admin ditolak", admin.login(
                config.DEFAULT_ADMIN[0], config.DEFAULT_ADMIN[1], "admin"
            ).get("status") == "SUCCESS"
                and admin.request("TOP_UP", {
                    "amount": "500", "idempotency_key": str(uuid.uuid4()),
                }).get("status") == "ERROR")

            suffix = uuid.uuid4().hex[:8]
            user = "topup_" + suffix
            second_user = "other_" + suffix
            identity_user = "Peserta & QA " + suffix
            check("username non-karakter-akses akun diterima",
                  anonymous.request("REGISTER", {
                      "username": identity_user, "password": "Rahasia1!", "balance": "100",
                  }).get("status") == "SUCCESS")
            check("password lemah ditolak",
                  anonymous.request("REGISTER", {
                      "username": "weak_" + suffix, "password": "rahasiaku", "balance": "100",
                  }).get("status") == "ERROR")
            check("username duplikat tak peduli huruf besar/kecil ditolak",
                  anonymous.request("REGISTER", {
                      "username": identity_user.upper(), "password": "Rahasia1!", "balance": "100",
                  }).get("status") == "ERROR")
            check("registrasi dua peserta berhasil",
                  anonymous.request("REGISTER", {
                      "username": user, "password": "Rahasia1!", "balance": "1000000",
                  }).get("status") == "SUCCESS"
                  and anonymous.request("REGISTER", {
                      "username": second_user, "password": "Rahasia1!", "balance": "1",
                  }).get("status") == "SUCCESS")
            check("dua Client dengan akun yang sama dapat login bersamaan",
                  first.login(user).get("status") == "SUCCESS"
                  and mirror.login(user).get("status") == "SUCCESS")
            check("akun berbeda berhasil login",
                  other.login(second_user).get("status") == "SUCCESS")

            invalid = [None, "0", "-1", "1.5", "abc", 0, -4, True, 1.5, [], {}]
            rejected = all(
                first.request("TOP_UP", {
                    "amount": value, "idempotency_key": str(uuid.uuid4()),
                }).get("status") == "ERROR"
                for value in invalid
            )
            check("nominal nol, negatif, desimal, dan format tidak valid ditolak", rejected)

            key = str(uuid.uuid4())
            added = first.request("TOP_UP", {"amount": "100000", "idempotency_key": key})
            check("top-up positif mengembalikan saldo terbaru",
                  added.get("status") == "SUCCESS"
                  and added["data"]["balance"] == "1100000"
                  and added["data"]["available"] == "1100000")
            check("saldo tersinkron ke dua sesi akun yang sama",
                  first.wait_event("BALANCE_UPDATED", lambda data: data.get("balance") == "1100000")
                  and mirror.wait_event("BALANCE_UPDATED", lambda data: data.get("balance") == "1100000")
                  and not other.wait_event("BALANCE_UPDATED", lambda data: data.get("balance") == "1100000", 0.2))
            duplicate = mirror.request("TOP_UP", {"amount": "100000", "idempotency_key": key})
            reused = first.request("TOP_UP", {"amount": "100001", "idempotency_key": key})
            check("request ulang idempoten dan kunci tidak dapat dipakai untuk nominal lain",
                  duplicate.get("status") == "SUCCESS" and duplicate["data"]["balance"] == "1100000"
                  and reused.get("status") == "ERROR")

            concurrent_key = str(uuid.uuid4())
            barrier = threading.Barrier(2)
            responses = []

            def submit(peer):
                barrier.wait()
                responses.append(peer.request("TOP_UP", {
                    "amount": "77", "idempotency_key": concurrent_key,
                }))

            workers = [threading.Thread(target=submit, args=(peer,)) for peer in (first, mirror)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=10)
            check("request idempoten paralel hanya menambah satu kali",
                  all(not worker.is_alive() for worker in workers)
                  and len(responses) == 2
                  and all(response.get("status") == "SUCCESS" for response in responses)
                  and responses[0]["data"]["balance"] == responses[1]["data"]["balance"] == "1100077")

            huge_amount = "123456789012345678901234567890123456789"
            huge = other.request("TOP_UP", {
                "amount": huge_amount, "idempotency_key": str(uuid.uuid4()),
            })
            other_balance = other.request("GET_BALANCE")
            check("nominal besar tetap presisi tanpa batas maksimum aplikasi",
                  huge.get("status") == "SUCCESS"
                  and other_balance["data"]["balance"] == str(int(huge_amount) + 1))
            check("saldo peserta lain tidak berubah oleh top-up akun pertama",
                  first.request("GET_BALANCE")["data"]["balance"] == "1100077")

            room = admin.request("CREATE_ROOM", {"name": "Room Top-Up"})
            room_id = room["data"]["room_id"]
            admin.request("ADD_ITEM", {
                "room_id": room_id, "name": "Barang", "description": "Uji saldo",
                "start_price": 300000, "bid_step": 10000, "duration_sec": 60,
            })
            joined = first.request("JOIN_ROOM", {"room_id": room_id})
            check("join room mengunci top-up pada semua sesi akun",
                  joined.get("status") == "SUCCESS"
                  and mirror.wait_event("ACTIVE_ROOM_CHANGED",
                                        lambda data: data.get("room_id") == room_id)
                  and mirror.request("TOP_UP", {
                      "amount": "100", "idempotency_key": str(uuid.uuid4()),
                  }).get("status") == "ERROR")
            first.request("LEAVE_ROOM", {"room_id": room_id})
            left = first.request("TOP_UP", {
                "amount": "100", "idempotency_key": str(uuid.uuid4()),
            })
            check("leave room mengaktifkan top-up kembali",
                  left.get("status") == "SUCCESS"
                  and left["data"]["balance"] == "1100177"
                  and mirror.wait_event("ACTIVE_ROOM_CHANGED", lambda data: data.get("room_id") is None))

            first.request("JOIN_ROOM", {"room_id": room_id})
            admin_participants = admin.request("GET_PARTICIPANTS", {"room_id": room_id})
            check("Admin melihat saldo terbaru setelah top-up",
                  admin_participants.get("status") == "SUCCESS"
                  and admin_participants["data"]["participants"][0]["available"] == "1100177")
            admin.request("START_AUCTION", {"room_id": room_id})
            bid = first.request("PLACE_BID", {"room_id": room_id, "amount": "310000"})
            before_rejected = first.request("GET_BALANCE")["data"]
            live_rejected = mirror.request("TOP_UP", {
                "amount": "900", "idempotency_key": str(uuid.uuid4()),
                "user_id": other.login(second_user)["data"].get("user_id"),
            })
            after_rejected = first.request("GET_BALANCE")["data"]
            check("LIVE menolak top-up langsung dan mempertahankan hold bid",
                  bid.get("status") == "SUCCESS" and live_rejected.get("status") == "ERROR"
                  and before_rejected == after_rejected
                  and after_rejected["held"] == "310000")
            admin.request("END_AUCTION", {"room_id": room_id})
            finished_rejected = first.request("TOP_UP", {
                "amount": "900", "idempotency_key": str(uuid.uuid4()),
            })
            check("room selesai tetap terkunci sampai peserta keluar",
                  finished_rejected.get("status") == "ERROR")
            first.request("LEAVE_ROOM", {"room_id": room_id})
            final = mirror.request("TOP_UP", {
                "amount": "900", "idempotency_key": str(uuid.uuid4()),
            })
            check("sesudah keluar dari room selesai saldo dapat ditambah lagi",
                  final.get("status") == "SUCCESS"
                  and final["data"]["balance"] == "791077"
                  and final["data"]["held"] == "0")

            history = first.request("GET_BALANCE_HISTORY")
            topup_rows = [row for row in history["data"]["transactions"] if row["kind"] == "TOP_UP"]
            db = sqlite3.connect(db_path)
            try:
                stored = db.execute(
                    "SELECT kind,amount_txt,room_id FROM balance_transactions "
                    "WHERE user_id=(SELECT id FROM users WHERE username=?) AND kind='TOP_UP'",
                    (user,),
                ).fetchall()
            finally:
                db.close()
            check("riwayat dan database mencatat top-up tanpa room serta tanpa duplikasi",
                  len(topup_rows) == 4 and len(stored) == 4
                  and all(row[2] is None for row in stored)
                  and any(row["amount"] == "100000" for row in topup_rows))
        finally:
            for peer in peers:
                peer.close()
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


if __name__ == "__main__":
    main()

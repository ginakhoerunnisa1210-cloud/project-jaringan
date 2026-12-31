"""End-to-end WebSocket gateway test using an isolated database and temporary ports."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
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


class WebPeer:
    def __init__(self, port):
        from websockets.sync.client import connect
        self.connection = connect(
            "ws://127.0.0.1:%s/ws" % port,
            origin="http://127.0.0.1:%s" % port,
            open_timeout=5,
            close_timeout=2,
        )
        self.socket = self.connection.__enter__()
        self.next_id = 0
        self.events = []
        self.responses = {}

    def request(self, action, data=None, timeout=8):
        self.next_id += 1
        request_id = self.next_id
        self.socket.send(json.dumps({
            "type": "REQUEST", "id": request_id, "action": action, "data": data or {},
        }))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            packet = self.responses.pop(request_id, None)
            if packet is not None:
                return packet
            packet = json.loads(self.socket.recv(timeout=max(0.1, deadline - time.monotonic())))
            if packet.get("type") == "EVENT":
                self.events.append(packet)
            elif packet.get("type") == "RESPONSE":
                self.responses[packet.get("id")] = packet.get("response")
        raise TimeoutError("WebSocket request timed out: %s" % action)

    def wait_event(self, name, predicate=None, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for index, event in enumerate(self.events):
                data = event.get("data", {})
                if event.get("event") == name and (predicate is None or predicate(data)):
                    return self.events.pop(index)
            packet = json.loads(self.socket.recv(timeout=max(0.1, deadline - time.monotonic())))
            if packet.get("type") == "EVENT":
                self.events.append(packet)
            elif packet.get("type") == "RESPONSE":
                self.responses[packet.get("id")] = packet.get("response")
        raise TimeoutError("WebSocket event timed out: %s" % name)

    def close(self):
        self.connection.__exit__(None, None, None)


class TcpPeer:
    def __init__(self, port):
        from client.network import NetworkClient

        self.events = []
        self.client = NetworkClient(on_event=self.events.append)
        self.client.connect("127.0.0.1", port)

    def request(self, action, data=None):
        return self.client.request(action, data or {})

    def wait_event(self, name, predicate=None, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(event.get("event") == name
                   and (predicate is None or predicate(event.get("data", {})))
                   for event in self.events):
                return True
            time.sleep(0.03)
        return False

    def close(self):
        self.client.close()


def main():
    with tempfile.TemporaryDirectory(prefix="auction-web-test-") as temp:
        db_path = os.path.join(temp, "auction.db")
        upload_path = os.path.join(temp, "uploads")
        os.makedirs(upload_path)
        tcp_port, web_port = free_port(), free_port()
        env = os.environ.copy()
        env.update({
            "AUCTION_DB_PATH": db_path,
            "AUCTION_UPLOAD_DIR": upload_path,
            "AUCTION_SERVER_HOST": "127.0.0.1",
            "AUCTION_SERVER_PORT": str(tcp_port),
            "AUCTION_WEB_HOST": "0.0.0.0",
            "AUCTION_WEB_PORT": str(web_port),
        })
        log_path = os.path.join(temp, "web.log")
        log = open(log_path, "w", encoding="utf-8")
        server = subprocess.Popen(
            [sys.executable, "-m", "server.web"],
            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        log.close()
        admin = None
        peers = []
        secondary = None
        try:
            ready = False
            for _ in range(160):
                if server.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(
                        "http://127.0.0.1:%s/api/network" % web_port, timeout=1
                    ) as response:
                        if response.status == 200:
                            ready = True
                            break
                except (OSError, urllib.error.URLError):
                    time.sleep(0.1)
            if not ready:
                with open(log_path, encoding="utf-8") as output:
                    raise RuntimeError("Web Server gagal start:\n" + output.read())
            check("Web Server aktif dan dapat bind ke jaringan", ready)

            with urllib.request.urlopen("http://127.0.0.1:%s/" % web_port) as response:
                page = response.read().decode("utf-8")
            check("halaman Client memakai bridge WebSocket dan aset client yang ada",
                  'src="/web/bridge.js"' in page and 'src="/client/script.js"' in page)
            with urllib.request.urlopen("http://127.0.0.1:%s/manage" % web_port) as response:
                check("halaman manajemen QR tersedia", response.status == 200)
            with urllib.request.urlopen("http://127.0.0.1:%s/api/network" % web_port) as response:
                network_info = json.loads(response.read().decode("utf-8"))
            if network_info["url"]:
                check("alamat akses LAN dinamis bukan localhost",
                      "localhost" not in network_info["url"] and network_info["ip"])
                with urllib.request.urlopen("http://127.0.0.1:%s/qr.png" % web_port) as response:
                    check("endpoint QR menghasilkan PNG", response.headers["Content-Type"] == "image/png"
                          and response.read(8) == b"\x89PNG\r\n\x1a\n")
            else:
                check("QR memberi status jelas ketika IPv4 belum tersedia",
                      urllib_error_status(web_port) == 503)
            try:
                urllib.request.urlopen(
                    "http://127.0.0.1:%s/database/auction.db" % web_port, timeout=2
                )
                raise AssertionError("database SQLite tidak boleh dipublikasikan")
            except urllib.error.HTTPError as exc:
                check("database tidak diekspos melalui HTTP", exc.code == 404)

            secondary_port = free_port()
            secondary_env = env.copy()
            secondary_env["AUCTION_WEB_HOST"] = "127.0.0.1"
            secondary_env["AUCTION_WEB_PORT"] = str(secondary_port)
            secondary_log_path = os.path.join(temp, "secondary.log")
            secondary_log = open(secondary_log_path, "w", encoding="utf-8")
            secondary = subprocess.Popen(
                [sys.executable, "-m", "server.web"],
                cwd=ROOT, env=secondary_env, stdout=secondary_log, stderr=subprocess.STDOUT,
            )
            secondary_log.close()
            secondary_ready = False
            for _ in range(100):
                if secondary.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(
                        "http://127.0.0.1:%s/api/network" % secondary_port, timeout=1
                    ) as response:
                        if response.status == 200:
                            secondary_ready = True
                            break
                except (OSError, urllib.error.URLError):
                    time.sleep(0.1)
            if not secondary_ready:
                with open(secondary_log_path, encoding="utf-8") as output:
                    raise RuntimeError("Gateway kedua gagal tersambung ke Server yang sama:\n" + output.read())
            check("gateway kedua memakai Server TCP yang sudah aktif tanpa membuat manager baru",
                  secondary_ready)

            collision_env = secondary_env.copy()
            collision = subprocess.run(
                [sys.executable, "-m", "server.web"],
                cwd=ROOT, env=collision_env, capture_output=True, text=True, timeout=10,
            )
            check("port Web yang terpakai menghasilkan pesan error jelas",
                  collision.returncode != 0 and "Web Server tidak dapat memakai" in collision.stderr)

            from client.network import NetworkClient
            from shared import config
            admin = NetworkClient()
            admin.connect("127.0.0.1", tcp_port)
            login = admin.request("LOGIN", {
                "username": config.DEFAULT_ADMIN[0],
                "password": config.DEFAULT_ADMIN[1],
                "role": "admin",
            })
            check("Admin desktop TCP tetap terhubung ke server yang sama",
                  login.get("status") == "SUCCESS")
            room = admin.request("CREATE_ROOM", {"name": "Room Web Test"})
            room_id = room["data"]["room_id"]
            item = admin.request("ADD_ITEM", {
                "room_id": room_id, "name": "Barang Web", "description": "Uji integrasi",
                "start_price": 300000, "bid_step": 10000, "duration_sec": 30,
            })
            check("Admin membuat room dan barang pada server TCP", item.get("status") == "SUCCESS")

            suffix = uuid.uuid4().hex[:6]
            names = ["web_a_" + suffix, "web_b_" + suffix]
            first, second = WebPeer(web_port), WebPeer(web_port)
            peers.extend((first, second))
            for peer, username, balance in (
                (first, names[0], "1000000"), (second, names[1], "2000000"),
            ):
                registered = peer.request("REGISTER", {
                    "username": username, "password": "Rahasia1!", "balance": balance,
                })
                check("registrasi Web Client menyimpan saldo awal", registered.get("status") == "SUCCESS")
                logged_in = peer.request("LOGIN", {"username": username, "password": "Rahasia1!"})
                check("login Web Client berhasil", logged_in.get("status") == "SUCCESS"
                      and logged_in["data"]["available"] == balance)
            mirror = TcpPeer(tcp_port)
            peers.append(mirror)
            mirror_login = mirror.request("LOGIN", {
                "username": names[0], "password": "Rahasia1!", "role": "user",
            })
            check("Client Desktop dapat login bersamaan dengan Web Client pada akun yang sama",
                  mirror_login.get("status") == "SUCCESS")
            topup_key = str(uuid.uuid4())
            topup = first.request("TOP_UP", {
                "amount": "100000", "idempotency_key": topup_key,
            })
            check("Web Client menambah saldo melalui TCP Server yang sama",
                  topup.get("status") == "SUCCESS"
                  and topup["data"]["balance"] == "1100000")
            check("saldo TOP_UP real-time tersinkron antara Desktop TCP dan Web Client",
                  first.wait_event("BALANCE_UPDATED", lambda data: data.get("balance") == "1100000")
                  and mirror.wait_event("BALANCE_UPDATED", lambda data: data.get("balance") == "1100000"))
            repeated = mirror.request("TOP_UP", {
                "amount": "100000", "idempotency_key": topup_key,
            })
            second_balance = second.request("GET_BALANCE")
            check("retry TOP_UP tidak menggandakan saldo dan akun lain tetap terpisah",
                  repeated.get("status") == "SUCCESS"
                  and repeated["data"]["balance"] == "1100000"
                  and second_balance["data"]["balance"] == "2000000"
                  and not any(event.get("event") == "BALANCE_UPDATED"
                              and event.get("data", {}).get("balance") == "1100000"
                              for event in second.events))
            denied = first.request("LOGIN", {
                "username": config.DEFAULT_ADMIN[0], "password": config.DEFAULT_ADMIN[1],
                "role": "admin",
            })
            check("gateway menolak login Admin dari Web Client", denied.get("status") == "ERROR")

            for peer in (first, second):
                joined = peer.request("JOIN_ROOM", {"room_id": room_id})
                check("peserta bergabung pada room yang sama", joined.get("status") == "SUCCESS"
                      and joined["data"]["room"]["id"] == room_id)
            locked = mirror.request("TOP_UP", {
                "amount": "500", "idempotency_key": str(uuid.uuid4()),
            })
            check("Web Client menolak TOP_UP saat akun telah JOIN ROOM",
                  locked.get("status") == "ERROR")
            chat = first.request("SEND_MESSAGE", {
                "room_id": room_id, "message": "Pesan real-time dari Web Client",
            })
            check("Live Chat menerima pesan peserta", chat.get("status") == "SUCCESS")
            received_chat = second.wait_event(
                "NEW_MESSAGE", lambda data: data.get("message") == "Pesan real-time dari Web Client"
            )
            check("Live Chat dibroadcast ke peserta room", received_chat["data"]["sender"] == names[0])

            started = admin.request("START_AUCTION", {"room_id": room_id})
            check("Admin memulai lelang yang sama", started.get("status") == "SUCCESS")
            start_event = first.wait_event("AUCTION_STARTED")
            check("timer lelang berasal dari server", 0 < start_event["data"]["auction"]["remaining_ms"] <= 30000)

            bid_one = first.request("PLACE_BID", {"room_id": room_id, "amount": "310000"})
            check("bid pertama divalidasi dan diterima server", bid_one.get("status") == "SUCCESS")
            second.wait_event("NEW_BID", lambda data: data.get("amount") == "310000")
            bid_two = second.request("PLACE_BID", {"room_id": room_id, "amount": "320000"})
            check("bid peserta kedua memperbarui harga tertinggi", bid_two.get("status") == "SUCCESS")
            first.wait_event("NEW_BID", lambda data: data.get("amount") == "320000")
            invalid_bid = first.request("PLACE_BID", {"room_id": room_id, "amount": "330001"})
            check("validasi kelipatan bid tetap di server", invalid_bid.get("status") == "ERROR")
            too_large = first.request("PLACE_BID", {"room_id": room_id, "amount": "5000000"})
            check("saldo tidak cukup untuk bid ditolak oleh server", too_large.get("status") == "ERROR"
                  and "Saldo tidak mencukupi" in too_large.get("message", ""))

            ended = second.wait_event("AUCTION_ENDED", timeout=38)
            check("timer server mengakhiri lelang secara otomatis",
                  ended["data"]["outcome"] == "WINNER" and ended["data"]["winner"] == names[1])
            first_history = first.request("GET_AUCTION_HISTORY")
            second_history = second.request("GET_AUCTION_HISTORY")
            check("riwayat lelang dan pemenang tersimpan", first_history["data"]["auctions"][0]["my_result"] == "LOSE"
                  and second_history["data"]["auctions"][0]["my_result"] == "WIN")
            balance = second.request("GET_BALANCE")
            check("saldo pemenang dipotong dan hold dilepas", balance["data"]["balance"] == "1680000"
                  and balance["data"]["held"] == "0")
            transactions = second.request("GET_BALANCE_HISTORY")
            first_transactions = first.request("GET_BALANCE_HISTORY")
            check("riwayat akun mencatat TOP_UP dan saldo pemenang tetap mencatat INITIAL, HOLD, CHARGE",
                  {row["kind"] for row in transactions["data"]["transactions"]}
                  >= {"INITIAL", "HOLD", "CHARGE"}
                  and any(row["kind"] == "TOP_UP" for row in first_transactions["data"]["transactions"]))
            import sqlite3
            db = sqlite3.connect(db_path)
            try:
                stored_users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            finally:
                db.close()
            check("Web Client memakai database SQLite Server yang sama", stored_users == 2)
        finally:
            for peer in peers:
                peer.close()
            if secondary:
                secondary.terminate()
                try:
                    secondary.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    secondary.kill()
                    secondary.wait(timeout=5)
            if admin:
                admin.close()
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def urllib_error_status(port):
    try:
        urllib.request.urlopen("http://127.0.0.1:%s/qr.png" % port, timeout=2)
    except urllib.error.HTTPError as exc:
        return exc.code
    return 200


if __name__ == "__main__":
    main()

"""HTTP/WebSocket gateway for browser participants; TCP FullServer remains authoritative."""
import asyncio
import ipaddress
import json
import logging
import socket
import threading
import time
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import qrcode
import uvicorn
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response

from client.network import NetworkClient
from server.auction_manager import FullServer
from shared import config, protocol

ROOT = Path(__file__).resolve().parent.parent
CLIENT_DIR = ROOT / "frontend" / "client"
WEB_DIR = ROOT / "frontend" / "web"
MAX_REQUEST_BYTES = 64 * 1024
MAX_WEBSOCKET_BYTES = 16 * 1024 * 1024
MAX_CONNECTIONS = 256
CLIENT_ACTIONS = frozenset({
    "REGISTER", "LOGIN", "GET_BALANCE", "TOP_UP", "GET_ROOMS", "GET_PHOTO",
    "JOIN_ROOM", "LEAVE_ROOM", "GET_PARTICIPANTS", "GET_ROOM_STATE",
    "GET_CHAT_HISTORY", "SEND_MESSAGE", "PLACE_BID", "GET_AUCTION_HISTORY",
    "GET_BID_HISTORY", "GET_BALANCE_HISTORY", "RESOLVE_SHARE",
})
logger = logging.getLogger(__name__)


def discover_lan_ipv4():
    """Find the IPv4 address selected by the local routing table."""
    route_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # A UDP connect only selects a route; no packet is sent to this address.
        route_socket.connect(("192.0.2.1", 80))
        address = route_socket.getsockname()[0]
        if not ipaddress.IPv4Address(address).is_loopback and not ipaddress.IPv4Address(address).is_link_local:
            return address
    except OSError:
        pass
    finally:
        route_socket.close()

    try:
        addresses = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return None
    for entry in addresses:
        address = entry[4][0]
        parsed = ipaddress.IPv4Address(address)
        if not parsed.is_loopback and not parsed.is_link_local:
            return address
    return None


def _network_info():
    if config.PUBLIC_BASE_URL:
        return {"ip": None, "port": None, "url": config.PUBLIC_BASE_URL}
    address = discover_lan_ipv4()
    url = "http://%s:%s" % (address, config.WEB_PORT) if address else None
    return {"ip": address, "port": config.WEB_PORT, "url": url}


def _origin_matches_host(websocket):
    origin = websocket.headers.get("origin")
    if not origin:
        return True
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    host = websocket.headers.get("host", "")
    return parsed.scheme in ("http", "https") and parsed.netloc.casefold() == host.casefold()


def _tcp_server_available():
    request = protocol.encode({
        "type": "REQUEST", "id": 1, "action": "GET_ROOMS", "data": {},
    })
    with socket.create_connection((config.TCP_CONNECT_HOST, config.SERVER_PORT), timeout=1.5) as conn:
        conn.settimeout(1.5)
        conn.sendall(request)
        line = bytearray()
        while b"\n" not in line and len(line) < 64 * 1024:
            chunk = conn.recv(4096)
            if not chunk:
                break
            line.extend(chunk)
    if b"\n" not in line:
        return False
    try:
        response = protocol.decode(bytes(line).split(b"\n", 1)[0])
    except (UnicodeDecodeError, ValueError, TypeError):
        return False
    if not isinstance(response, dict):
        return False
    return (response.get("type") == "RESPONSE"
            and response.get("status") == "ERROR"
            and response.get("message") == "Silakan login terlebih dahulu.")


def _tcp_port_open():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as conn:
        conn.settimeout(0.5)
        return conn.connect_ex((config.TCP_CONNECT_HOST, config.SERVER_PORT)) == 0


def _ensure_tcp_server():
    for _ in range(5):
        try:
            if _tcp_server_available():
                return
        except OSError:
            pass
        time.sleep(0.1)

    if _tcp_port_open():
        raise RuntimeError(
            "Port TCP %s sedang digunakan layanan yang bukan Server Auction Room yang kompatibel."
            % config.SERVER_PORT
        )

    errors = []

    def run_server():
        try:
            FullServer().run()
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=run_server, name="auction-tcp-server", daemon=True)
    thread.start()
    for _ in range(150):
        try:
            if _tcp_server_available():
                print("Server TCP Auction Room aktif pada port %s." % config.SERVER_PORT)
                return
        except OSError:
            pass
        if errors:
            raise RuntimeError("Server TCP gagal dijalankan: %s" % errors[0]) from errors[0]
        if not thread.is_alive():
            raise RuntimeError("Proses Server TCP berhenti sebelum siap.")
        time.sleep(0.1)
    raise RuntimeError("Server TCP tidak merespons pada port %s." % config.SERVER_PORT)


def create_app():
    @asynccontextmanager
    async def lifespan(_app):
        try:
            compatible = await asyncio.to_thread(_tcp_server_available)
        except OSError as exc:
            raise RuntimeError(
                "Server TCP tidak tersedia di %s:%s."
                % (config.TCP_CONNECT_HOST, config.SERVER_PORT)
            ) from exc
        if not compatible:
            raise RuntimeError("Server TCP yang ditemukan bukan Server Auction Room yang kompatibel.")
        _app.state.tcp_server_available = True
        yield

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.connection_limit = asyncio.Semaphore(MAX_CONNECTIONS)
    attempts = {}   # IP -> waktu percobaan login/registrasi (60 detik terakhir)

    def limited(ip):
        now = time.monotonic()
        recent = [t for t in attempts.get(ip, []) if now - t < 60]
        attempts[ip] = recent + [now]
        return len(recent) >= 20

    @app.middleware("http")
    async def add_security_headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path in ("/", "/manage", "/api/network", "/qr.png"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", response_class=HTMLResponse)
    async def client_page():
        source = (CLIENT_DIR / "index.html").read_text(encoding="utf-8")
        replacements = (
            ('href="style.css"', 'href="/client/style.css"><link rel="stylesheet" href="/web/mobile.css"'),
            ('src="script.js"', 'src="/web/bridge.js"></script><script src="/client/script.js"'),
            ("<body>", '<body class="web-client">'),
        )
        for old, new in replacements:
            if old not in source:
                raise RuntimeError("Template frontend/client/index.html tidak sesuai untuk Web Client.")
            source = source.replace(old, new, 1)
        return HTMLResponse(source)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/room/{token}", response_class=HTMLResponse)
    async def room_page(token: str):
        response = await client_page()
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/manage", response_class=HTMLResponse)
    async def management_page():
        return FileResponse(WEB_DIR / "manage.html", media_type="text/html")

    @app.get("/api/network")
    async def network_info():
        return _network_info()

    @app.get("/qr.png")
    async def qr_code():
        info = _network_info()
        if not info["url"]:
            raise HTTPException(status_code=503, detail="IPv4 jaringan lokal belum terdeteksi.")
        image = qrcode.make(info["url"])
        output = BytesIO()
        image.save(output, format="PNG")
        return Response(output.getvalue(), media_type="image/png",
                        headers={"Cache-Control": "no-store"})

    @app.get("/client/style.css")
    async def client_styles():
        return FileResponse(CLIENT_DIR / "style.css", media_type="text/css")

    @app.get("/client/script.js")
    async def client_script():
        return FileResponse(CLIENT_DIR / "script.js", media_type="application/javascript")

    @app.get("/web/bridge.js")
    async def browser_bridge():
        return FileResponse(WEB_DIR / "bridge.js", media_type="application/javascript")

    @app.get("/web/mobile.css")
    async def mobile_styles():
        return FileResponse(WEB_DIR / "mobile.css", media_type="text/css")

    @app.get("/favicon.ico")
    async def favicon():
        return Response(status_code=204)

    @app.websocket("/ws")
    async def websocket_gateway(websocket: WebSocket):
        if not _origin_matches_host(websocket):
            await websocket.close(code=1008, reason="Origin tidak diizinkan.")
            return
        limit = app.state.connection_limit
        if limit.locked():
            await websocket.close(code=1013, reason="Kapasitas Web Client penuh.")
            return

        async with limit:
            loop = asyncio.get_running_loop()
            event_queue = asyncio.Queue()
            closing = threading.Event()

            def forward_event(event):
                if closing.is_set():
                    return
                try:
                    loop.call_soon_threadsafe(event_queue.put_nowait, event)
                except RuntimeError:
                    logger.debug("Mengabaikan event TCP setelah koneksi WebSocket ditutup.")

            network = NetworkClient(on_event=forward_event)
            try:
                await asyncio.to_thread(
                    network.connect, config.TCP_CONNECT_HOST, config.SERVER_PORT, 5
                )
            except OSError:
                network.close()
                await websocket.close(code=1013, reason="Server TCP Auction Room tidak tersedia.")
                return

            await websocket.accept()
            send_lock = asyncio.Lock()

            async def send_packet(packet):
                async with send_lock:
                    await websocket.send_json(packet)

            async def send_events():
                while True:
                    event = await event_queue.get()
                    await send_packet(event)

            sender = asyncio.create_task(send_events())
            try:
                while True:
                    raw = await websocket.receive_text()
                    if len(raw.encode("utf-8")) > MAX_REQUEST_BYTES:
                        await websocket.close(code=1009, reason="Ukuran request terlalu besar.")
                        break
                    try:
                        request = json.loads(raw)
                    except json.JSONDecodeError:
                        await send_packet({
                            "type": "RESPONSE", "id": None,
                            "response": {"status": "ERROR", "message": "JSON tidak valid."},
                        })
                        continue

                    request_id = request.get("id") if isinstance(request, dict) else None
                    action = request.get("action") if isinstance(request, dict) else None
                    data = request.get("data", {}) if isinstance(request, dict) else {}
                    error = None
                    if not isinstance(request, dict) or request.get("type") != "REQUEST":
                        error = "Format request tidak valid."
                    elif isinstance(request_id, bool) or not isinstance(request_id, int) or request_id < 1:
                        error = "ID request tidak valid."
                    elif not isinstance(action, str) or action not in CLIENT_ACTIONS:
                        error = "Aksi tidak diizinkan dari Web Client."
                    elif not isinstance(data, dict):
                        error = "Data request harus berupa object."
                    elif len(json.dumps(data, ensure_ascii=True).encode("ascii")) > MAX_REQUEST_BYTES:
                        error = "Ukuran data request terlalu besar."
                    elif action == "LOGIN" and data.get("role", "user") != "user":
                        error = "Web Client hanya menyediakan akses peserta."

                    if not error and action in ("LOGIN", "REGISTER") and limited(websocket.client.host):
                        error = "Terlalu banyak percobaan. Coba lagi dalam 1 menit."

                    if error:
                        response = {"status": "ERROR", "message": error}
                    else:
                        if action == "LOGIN":
                            data = dict(data)
                            data["role"] = "user"
                        try:
                            response = await asyncio.to_thread(network.request, action, data, 30)
                        except OSError as exc:
                            logger.warning("Request gateway TCP gagal: %s", exc)
                            response = {"status": "ERROR", "message": "Koneksi ke Server Auction Room terputus."}
                    await send_packet({
                        "type": "RESPONSE", "id": request_id, "response": response,
                    })
            except WebSocketDisconnect:
                pass
            finally:
                closing.set()
                sender.cancel()
                try:
                    await sender
                except asyncio.CancelledError:
                    pass
                network.close()

    return app


def _open_web_listener():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind((config.WEB_HOST, config.WEB_PORT))
        listener.listen(128)
        listener.setblocking(False)
        listener.set_inheritable(False)
    except OSError as exc:
        listener.close()
        raise RuntimeError(
            "Web Server tidak dapat memakai %s:%s. Periksa apakah port sedang digunakan "
            "atau ubah WEB_PORT di shared/config.py. Detail: %s"
            % (config.WEB_HOST, config.WEB_PORT, exc)
        ) from exc
    return listener


def main():
    listener = _open_web_listener()
    config.WEB_PORT = listener.getsockname()[1]
    try:
        _ensure_tcp_server()
        info = _network_info()
        if info["url"]:
            print("Web Client: %s" % info["url"])
            print("QR / alamat akses: %s/manage" % info["url"])
        else:
            print("IPv4 LAN belum terdeteksi; buka /manage setelah laptop terhubung ke Wi-Fi.")
        print("Web Server bind pada %s:%s." % (config.WEB_HOST, config.WEB_PORT))
        server = uvicorn.Server(uvicorn.Config(
            create_app(),
            host=config.WEB_HOST,
            port=config.WEB_PORT,
            log_level="info",
            ws_max_size=MAX_WEBSOCKET_BYTES,
            ws_ping_interval=20,
            ws_ping_timeout=20,
        ))
        server.run(sockets=[listener])
    finally:
        listener.close()


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc

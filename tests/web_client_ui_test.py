"""Browser smoke test for the mobile Web Client; requires Playwright Chromium."""
import os
import socket
import subprocess
import sys
import tempfile
import time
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


def main():
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory(prefix="auction-web-ui-") as temp:
        tcp_port, web_port = free_port(), free_port()
        env = os.environ.copy()
        env.update({
            "AUCTION_DB_PATH": os.path.join(temp, "auction.db"),
            "AUCTION_UPLOAD_DIR": os.path.join(temp, "uploads"),
            "AUCTION_SERVER_HOST": "127.0.0.1",
            "AUCTION_SERVER_PORT": str(tcp_port),
            "AUCTION_WEB_HOST": "0.0.0.0",
            "AUCTION_WEB_PORT": str(web_port),
        })
        os.makedirs(env["AUCTION_UPLOAD_DIR"])
        log_path = os.path.join(temp, "web.log")
        log = open(log_path, "w", encoding="utf-8")
        server = subprocess.Popen(
            [sys.executable, "-m", "server.web"],
            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        log.close()
        admin = None
        browser = None
        playwright_context = None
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
                except OSError:
                    time.sleep(0.1)
            if not ready:
                with open(log_path, encoding="utf-8") as output:
                    raise RuntimeError("Web Server gagal start:\n" + output.read())

            from client.network import NetworkClient
            from shared import config
            admin = NetworkClient()
            admin.connect("127.0.0.1", tcp_port)
            login = admin.request("LOGIN", {
                "username": config.DEFAULT_ADMIN[0],
                "password": config.DEFAULT_ADMIN[1],
                "role": "admin",
            })
            check("Admin TCP dapat login", login.get("status") == "SUCCESS")
            room = admin.request("CREATE_ROOM", {"name": "Room Browser"})
            room_id = room["data"]["room_id"]
            item = admin.request("ADD_ITEM", {
                "room_id": room_id, "name": "Barang Browser", "description": "Uji tampilan mobile",
                "start_price": 300000, "bid_step": 10000, "duration_sec": 30,
            })
            check("Admin menyiapkan room yang sama untuk Web Client", item.get("status") == "SUCCESS")

            errors = []
            playwright_context = sync_playwright().start()
            browser = playwright_context.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
            page.goto("http://127.0.0.1:%s/" % web_port, wait_until="networkidle")
            phone_sizes = ((320, 640), (360, 740), (390, 844), (414, 896), (430, 932))
            responsive_sizes = phone_sizes + ((768, 1024),)
            for width, height in responsive_sizes:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(80)
                check("login tidak overflow pada %s px" % width,
                      page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            page.click('.tab[data-mode="register"]')
            for width, height in responsive_sizes:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(80)
                check("registrasi tidak overflow pada %s px" % width,
                      page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            page.set_viewport_size({"width": 390, "height": 844})
            username = "browser_" + uuid.uuid4().hex[:6]
            page.fill("#username", username)
            page.fill("#password", "Rahasia1!")
            page.fill("#confirm", "Rahasia1!")
            page.fill("#balance", "1000000")
            page.click("#auth-btn")
            page.wait_for_function(
                "document.querySelector('#auth-msg').textContent.includes('Registrasi berhasil')"
            )
            page.fill("#password", "Rahasia1!")
            page.click("#auth-btn")
            page.wait_for_selector("#app:not([hidden])")
            check("registrasi dan login berhasil dari browser HP", page.locator("#me").inner_text() == username)
            page.set_viewport_size({"width": 390, "height": 844})
            check("navigasi bawah dan ringkasan akun tersedia",
                  page.locator("#mobile-account").is_visible()
                  and page.locator("#bal .stat").count() == 3)
            page.click("#mobile-account")
            page.wait_for_selector("#m-account:not([hidden])")
            check("panel akun menampilkan nama dan saldo dari sesi",
                  page.locator("#account-name").inner_text() == username
                  and "1.000.000" in page.locator("#account-available").inner_text())
            page.click("#m-account [data-close]")
            page.click("#topup-open")
            page.fill("#topup-amount", "0")
            page.click("#topup-submit")
            page.wait_for_function("!document.querySelector('#topup-message').hidden")
            check("form tambah saldo menolak nominal nol di Web Client HP",
                  "positif" in page.locator("#topup-message").inner_text())
            page.fill("#topup-amount", "5000000")
            page.click("#topup-submit")
            page.wait_for_function(
                "document.querySelector('#bal').innerText.includes('6.000.000')"
            )
            check("Web Client HP berhasil tambah saldo melalui Server",
                  "6.000.000" in page.locator("#bal").inner_text())
            for width, height in responsive_sizes:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(80)
                check("Dashboard tidak overflow pada %s px" % width,
                      page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            page.locator('.room [data-act="join"]').click()
            page.wait_for_selector("#v-wait:not([hidden])")
            check("peserta masuk ke ruang tunggu melalui UI web",
                  "Room Browser" in page.locator("#w-title").inner_text())
            page.wait_for_function("document.querySelector('#topup-open').disabled")
            check("tambah saldo dikunci setelah JOIN ROOM di Web Client HP",
                  page.locator("#topup-open").is_disabled()
                  and "Top-up dikunci selama Anda masih bergabung ke room."
                  in page.locator("#topup-locked").inner_text())
            page.click("#leave")
            page.wait_for_selector("#m-confirm:not([hidden])")
            page.click("#c-yes")
            page.wait_for_selector("#v-dashboard:not([hidden])")
            check("tambah saldo aktif kembali setelah LEAVE ROOM",
                  page.locator("#topup-open").is_enabled())
            page.click("#topup-open")
            page.wait_for_selector("#topup-form:not([hidden])")
            page.fill("#topup-amount", "1")
            page.click("#topup-submit")
            page.wait_for_function(
                "document.querySelector('#bal').innerText.includes('6.000.001')"
            )
            check("Web Client dapat menambah saldo lagi setelah keluar dari room",
                  "6.000.001" in page.locator("#bal").inner_text())
            page.locator('.room [data-act="join"]').click()
            page.wait_for_selector("#v-wait:not([hidden])")
            check("peserta dan chat terlipat secara ringkas di mobile",
                  not page.locator(".participant-details").evaluate("(el) => el.open")
                  and not page.locator(".chat-card").evaluate("(el) => el.open"))
            for width, height in responsive_sizes:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(80)
                check("ruang tunggu tidak overflow pada %s px" % width,
                      page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))

            page.set_viewport_size({"width": 390, "height": 844})
            page.click(".chat-card > summary")
            page.fill("#chat-input", "Chat lewat browser")
            page.click("#chat-form .primary")
            try:
                page.wait_for_function(
                    "document.querySelector('#chat-log').innerText.includes('Chat lewat browser')",
                    timeout=5000,
                )
            except Exception:
                print("CHAT_DIAG", page.evaluate("""() => ({
                    open: document.querySelector('.chat-card').open,
                    input: document.querySelector('#chat-input').value,
                    log: document.querySelector('#chat-log').innerText,
                    toast: document.querySelector('#toast').innerText,
                    connection: document.querySelector('#conn').innerText,
                    formRect: document.querySelector('#chat-form').getBoundingClientRect().toJSON(),
                    buttonRect: document.querySelector('#chat-form .primary').getBoundingClientRect().toJSON()
                })"""))
                raise
            admin.request("START_AUCTION", {"room_id": room_id})
            page.wait_for_function(
                "getComputedStyle(document.querySelector('#r-live')).display !== 'none'"
            )
            page.click("#bid-min")
            page.click("#bid-btn")
            page.wait_for_function(
                "document.querySelector('#highest').textContent.includes('310.000')"
            )
            check("Live Chat dan penawaran tampil melalui UI browser", True)
            page.set_viewport_size({"width": 390, "height": 844})
            check("panel bid berada di atas informasi barang pada lelang aktif",
                  page.locator("#r-live").bounding_box()["y"]
                  < page.locator("#w-item").bounding_box()["y"])

            for width, height in responsive_sizes:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(80)
                check("Live Auction tidak overflow pada %s px" % width,
                      page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            page.click('[data-view="history"]')
            page.wait_for_selector("#h-rooms tr")
            check("riwayat tampil sebagai kartu transaksi pada mobile",
                  page.locator("#h-rooms td").count() > 0
                  and page.locator("#h-tx td").count() > 0)
            for width, height in responsive_sizes:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(80)
                check("riwayat tidak overflow pada %s px" % width,
                      page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            for width, height in ((1024, 768), (1280, 720), (1366, 768)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(80)
                check("desktop %s px tidak overflow dan tanpa navigasi mobile" % width,
                      page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                      and not page.locator("#mobile-account").is_visible())
            check("tidak ada error JavaScript pada halaman Client", not errors)
        finally:
            try:
                if browser:
                    browser.close()
            finally:
                try:
                    if playwright_context:
                        playwright_context.stop()
                finally:
                    if admin:
                        admin.close()
                    server.terminate()
                    try:
                        server.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=5)


if __name__ == "__main__":
    main()

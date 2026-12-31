"""Tes UI Tahap 5: 3 jendela Client + 1 jendela Admin (Chromium headless) ke satu server TCP nyata.
Memakai kelas Api yang sama dengan PyWebView (client/bridge.py) lewat shim window.pywebview.
Pemakaian: python tests/ui_test_stage5.py <folder_screenshot>"""
import sys, os, zlib, struct, socket, base64
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright
from client.bridge import Api
from client.network import NetworkClient
from shared import config

OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
def png(w, h):
    rows = b"".join(b"\x00" + b"".join(bytes((30 + 200 * x // w, 80 + 120 * y // h, 190 - 90 * x // w)) for x in range(w)) for y in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(rows)) + ch(b"IEND", b"")
fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)

# --- data awal lewat TCP (Admin): 2 room, 1 berisi barang + foto, 1 belum ada barang; peserta Budi & Citra
adm = NetworkClient(); adm.connect("127.0.0.1", config.SERVER_PORT)
adm.request("LOGIN", {"username": config.DEFAULT_ADMIN[0], "password": config.DEFAULT_ADMIN[1], "role": "admin"})
r1 = adm.request("CREATE_ROOM", {"name": "Lelang Laptop"})["data"]["room_id"]; adm.request("CREATE_ROOM", {"name": "Lelang Kamera"})
adm.request("ADD_ITEM", dict(room_id=r1, name="Laptop Gaming", description="RAM 16 GB, SSD 512 GB, kondisi mulus.", start_price=5000000, bid_step=100000, duration_sec=600,
                              photo_b64=base64.b64encode(png(640, 400)).decode()))
for u in ("budi", "citra"):
    c = NetworkClient(); c.connect("127.0.0.1", config.SERVER_PORT); c.request("REGISTER", {"username": u, "password": "Rahasia1!", "balance": "1000000"}); c.close()

SHIM = "window.pywebview={api:{connect:(h,p)=>window.__connect(h,p),request:(a,d)=>window.__request(a,d),poll:()=>window.__poll(),close:()=>window.__close()}};"
def page(b, html):
    api = Api(); pg = b.new_page(viewport={"width": 1220, "height": 800}); logs = []
    pg.on("console", lambda m: logs.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None); pg.on("pageerror", lambda e: logs.append(str(e)))
    for n, f in (("__connect", api.connect), ("__request", api.request), ("__poll", api.poll), ("__close", api.close)): pg.expose_function(n, f)
    pg.add_init_script(SHIM); pg.goto("file://" + os.path.join(config.BASE_DIR, "frontend", html, "index.html"))
    pg.fill("#port", str(config.SERVER_PORT))
    return pg, api, logs
def ui_login(pg, u):
    pg.fill("#username", u); pg.fill("#password", "Rahasia1!"); pg.click("#auth-btn"); pg.wait_for_selector("#app", state="visible")
def join(pg, room):
    pg.click(f".room:has-text('{room}') [data-act=join]"); pg.wait_for_selector("#v-wait", state="visible")
cnt = lambda pg: pg.inner_text("#w-count")

with sync_playwright() as p:
    b = p.chromium.launch()
    A, apiA, logA = page(b, "client"); B, apiB, logB = page(b, "client"); C, apiC, logC = page(b, "client"); AD, apiAD, logAD = page(b, "admin")

    # ---- A: login/registrasi
    A.fill("#username", "admin"); A.fill("#password", config.DEFAULT_ADMIN[1]); A.click("#auth-btn"); A.wait_for_selector("#auth-msg", state="visible")
    check("akun Admin tidak bisa masuk sebagai peserta", "salah" in A.inner_text("#auth-msg") and A.is_hidden("#app"))
    A.click(".tab[data-mode=register]"); A.fill("#balance", "1000000"); A.fill("#username", "andi"); A.fill("#password", "abc"); A.fill("#confirm", "abc"); A.click("#auth-btn")
    check("validasi: password terlalu pendek", "8-100" in A.inner_text("#auth-msg"))
    A.fill("#password", "Rahasia1!"); A.fill("#confirm", "beda"); A.click("#auth-btn"); check("validasi: konfirmasi password berbeda", "Konfirmasi" in A.inner_text("#auth-msg"))
    A.fill("#confirm", "Rahasia1!"); A.screenshot(path=os.path.join(OUT, "client-01-registrasi.png")); A.click("#auth-btn")
    A.wait_for_function("document.querySelector('#auth-msg').textContent.includes('Registrasi berhasil')")
    A.fill("#password", "Rahasia1!"); A.click("#auth-btn"); A.wait_for_selector("#app", state="visible")
    check("registrasi + login peserta berhasil (sapaan & saldo dari server)", "andi" in A.inner_text("#greet") and "1.000.000" in A.inner_text("#bal"))
    A.wait_for_selector(".room"); t = A.inner_text("#rooms")
    check("dashboard: 2 room, status & info barang dari database", A.locator(".room").count() == 2 and "Menunggu Peserta" in t and "Menunggu Barang" in t and "Laptop Gaming" in t and "Rp5.000.000" in t)
    A.wait_for_function("document.querySelector('.cover:not([data-photo=\"\"])')?.style.backgroundImage.includes('data:image')"); A.screenshot(path=os.path.join(OUT, "client-02-dashboard.png"))

    # ---- B join, lalu A join -> B melihat real-time
    ui_login(B, "budi"); join(B, "Lelang Laptop"); check("B masuk ruang tunggu (1 peserta)", cnt(B) == "1" and "Anda berhasil bergabung ke Lelang Laptop" in B.inner_text("#w-status"))
    A.click(".room:has-text('Lelang Laptop') [data-act=join]"); A.wait_for_selector("#v-wait", state="visible")
    B.wait_for_function("document.querySelector('#w-count').textContent==='2'")
    check("B melihat A masuk secara real-time (tanpa refresh)", "andi" in B.inner_text("#w-people") and cnt(A) == "2")
    A.wait_for_function("document.querySelector('#w-img')?.style.backgroundImage.includes('data:image')")
    t = A.inner_text("#w-item"); check("ruang tunggu: barang, deskripsi, harga awal, kelipatan, durasi, foto", all(x in t for x in ("Laptop Gaming", "RAM 16 GB", "Rp5.000.000", "Rp100.000", "10 menit")))
    check("ruang tunggu: info menunggu Admin", "Menunggu Admin memulai lelang" in A.inner_text("#w-status")); A.screenshot(path=os.path.join(OUT, "client-03-ruang-tunggu.png"))

    # ---- C di room lain
    ui_login(C, "citra"); join(C, "Lelang Kamera")
    check("C (room lain) tidak melihat peserta room Laptop", cnt(C) == "1" and "andi" not in C.inner_text("#w-people") and "budi" not in C.inner_text("#w-people") and "belum menambahkan barang" in C.inner_text("#w-item"))
    A.click(".nav[data-view=dashboard]"); A.wait_for_function("document.querySelector('.room:nth-child(2)')!==null")
    check("dashboard: tombol Join berganti 'Ke Ruang Tunggu' untuk room sendiri", A.locator("[data-act=open]").count() == 1); A.click("[data-act=open]"); A.wait_for_selector("#v-wait", state="visible")

    # ---- Admin: integrasi
    AD.fill("#password", config.DEFAULT_ADMIN[1]); AD.click("#login-btn"); AD.wait_for_selector("#app", state="visible"); AD.click("[data-view=rooms]")
    AD.wait_for_function("document.querySelector('#rooms-body').innerText.includes('Siap Dimulai')", timeout=8000)
    check("Admin: room Laptop 'Siap Dimulai' + tombol Mulai; room tanpa barang tanpa tombol Mulai",
          AD.locator("tr:has-text('Lelang Laptop') [data-act=start]").count() == 1 and AD.locator("tr:has-text('Lelang Kamera') [data-act=start]").count() == 0)
    AD.screenshot(path=os.path.join(OUT, "admin-05-room-siap.png"))
    AD.click("tr:has-text('Lelang Laptop') [data-act=who]"); AD.wait_for_selector("#m-people .recent-row", state="visible")
    check("Admin: daftar peserta + status online + saldo", all(x in AD.inner_text("#people-list") for x in ("andi", "budi", "online", "Rp1.000.000"))); AD.screenshot(path=os.path.join(OUT, "admin-06-peserta.png"))
    AD.click("#m-people [data-close]")
    AD.click("tr:has-text('Lelang Laptop') [data-act=start]")
    for pg_ in (A, B): pg_.wait_for_selector("#w-started", state="visible", timeout=6000)
    check("Admin Mulai Lelang -> A dan B menerima AUCTION_STARTED", "berlangsung" in A.inner_text("#w-status") and "berlangsung" in B.inner_text("#w-status")); A.screenshot(path=os.path.join(OUT, "client-04-lelang-dimulai.png"))
    check("C (room lain) tidak menerima pemberitahuan lelang dimulai", C.is_hidden("#w-started"))
    AD.wait_for_function("[...document.querySelectorAll('#rooms-body tr')].find(r=>r.innerText.includes('Lelang Laptop')).innerText.includes('Berlangsung')", timeout=8000)
    check("Admin: status room menjadi Berlangsung, tombol Mulai hilang", AD.locator("tr:has-text('Lelang Laptop') [data-act=start]").count() == 0)
    A.click(".nav[data-view=dashboard]"); A.wait_for_function("document.querySelector('.room [data-act=open]')!==null"); check("dashboard A: room berlangsung ditandai Berlangsung", "Berlangsung" in A.inner_text(".room:has-text('Lelang Laptop')")); A.click("#nav-wait")

    # ---- koneksi A putus lalu tersambung otomatis
    apiA._net.sock.shutdown(socket.SHUT_RDWR)
    A.wait_for_selector("#banner", state="visible", timeout=6000);
    A.wait_for_selector("#banner", state="hidden", timeout=15000); A.wait_for_selector("#v-wait", state="visible")
    check("A: banner koneksi putus tampil lalu sambung ulang otomatis ke ruang tunggu", cnt(A) == "2" and A.is_visible("#w-started"))
    B.wait_for_function("document.querySelectorAll('.person .dot.on').length===2", timeout=6000)
    check("B: A tampil online lagi, jumlah tetap 2 (tidak duplikat)", cnt(B) == "2" and B.locator(".person").count() == 2)
    for n, l in (("A", logA), ("B", logB), ("C", logC), ("Admin", logAD)): check(f"tidak ada error JavaScript di jendela {n}", not l)
    for l in (logA, logB, logC, logAD): print("console:", l)
    b.close()
print(f"\nHasil UI Tahap 5: {'SEMUA LULUS' if not fails else 'GAGAL: ' + str(fails)}"); sys.exit(1 if fails else 0)

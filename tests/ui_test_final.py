"""Tes UI end-to-end penuh (Chromium headless; Api yang sama dengan PyWebView) ke server TCP nyata yang dikelola skrip ini.
Alur: Admin buat room & barang (UI) -> 3 peserta registrasi dengan saldo awal (UI) -> join -> chat -> Admin mulai -> Live Auction ->
bid -> server DIMATIKAN PAKSA lalu HIDUP lagi -> Admin akhiri -> hasil pemenang -> riwayat.   python tests/ui_test_final.py <folder_screenshot>"""
import sys, os, zlib, struct, glob, time, socket, subprocess
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright
from client.bridge import Api
from shared import config

OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True); PORT = config.SERVER_PORT; LOG = open("/tmp/ui_final_srv.log", "w"); fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)
def start_server():
    p = subprocess.Popen([sys.executable, "-u", "-m", "server.main"], cwd=config.BASE_DIR, stdout=LOG, stderr=subprocess.STDOUT)
    for _ in range(80):
        try: socket.create_connection(("127.0.0.1", PORT), 0.3).close(); return p
        except OSError: time.sleep(0.1)
    raise RuntimeError("server tidak start")
def png(w, h):
    rows = b"".join(b"\x00" + b"".join(bytes((30 + 200 * x // w, 80 + 120 * y // h, 190 - 90 * x // w)) for x in range(w)) for y in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(rows)) + ch(b"IEND", b"")
IMG = os.path.join(OUT, "_foto.png"); open(IMG, "wb").write(png(640, 400)); IMG2 = os.path.join(OUT, "_foto2.png"); open(IMG2, "wb").write(png(400, 400))
for f in glob.glob(config.DB_PATH + "*") + glob.glob(os.path.join(config.UPLOAD_DIR, "*")): os.remove(f)
import atexit; srv = start_server(); atexit.register(lambda: srv.kill())
SHIM = "window.pywebview={api:{connect:(h,p)=>window.__connect(h,p),request:(a,d)=>window.__request(a,d),poll:()=>window.__poll(),close:()=>window.__close()}};"
def page(b, html, w=1280, h=900):
    api = Api(); pg = b.new_page(viewport={"width": w, "height": h}); logs = []
    pg.on("console", lambda m: logs.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None); pg.on("pageerror", lambda e: logs.append(str(e)))
    for n, f in (("__connect", api.connect), ("__request", api.request), ("__poll", api.poll), ("__close", api.close)): pg.expose_function(n, f)
    pg.add_init_script(SHIM); pg.goto("file://" + os.path.join(config.BASE_DIR, "frontend", html, "index.html"))
    if pg.locator("#port").count(): pg.fill("#port", str(PORT))
    return pg, logs
def shot(pg, name, full=False): pg.screenshot(path=os.path.join(OUT, name), full_page=full)
def register(pg, u, saldo):
    pg.click(".tab[data-mode=register]"); pg.fill("#username", u); pg.fill("#password", "rahasia"); pg.fill("#confirm", "rahasia"); pg.fill("#balance", saldo); pg.click("#auth-btn")
    pg.wait_for_function("document.querySelector('#auth-msg').textContent.includes('Registrasi berhasil')"); pg.fill("#password", "rahasia"); pg.click("#auth-btn"); pg.wait_for_selector("#app", state="visible")
def join(pg, room): pg.click(f".room:has-text('{room}') [data-act=join]"); pg.wait_for_selector("#v-wait", state="visible")
txt = lambda pg, sel: pg.inner_text(sel)

with sync_playwright() as p:
    b = p.chromium.launch()
    AD, lAD = page(b, "admin"); A, lA = page(b, "client"); B, lB = page(b, "client"); C, lC = page(b, "client")

    # ---------- Admin: login, buat room, tambah barang (UI) ----------
    AD.fill("#password", config.DEFAULT_ADMIN[1]); AD.click("#login-btn"); AD.wait_for_selector("#app", state="visible"); shot(AD, "01-admin-dashboard.png")
    for name in ("Lelang Headphone Wireless", "Lelang Jam Tangan"):
        AD.click("#new-room"); AD.fill("#room-name", name); AD.click("#room-form .primary"); AD.wait_for_selector(f"tr:has-text('{name}')") if False else AD.click("[data-view=rooms]"); AD.wait_for_selector(f"tr:has-text('{name}')")
    def add_item(room, name, desc, img):
        AD.locator("tr", has_text=room).locator("[data-act=item]").click(); AD.fill("#i-name", name); AD.fill("#i-desc", desc); AD.fill("#i-start", "300000"); AD.fill("#i-step", "10000"); AD.fill("#i-dur", "5")
        AD.set_input_files("#i-photo", img); AD.wait_for_function("document.querySelector('#pv-img').style.backgroundImage.includes('data:image')"); AD.click("#item-form .primary"); AD.wait_for_selector("#m-item", state="hidden")
    add_item("Headphone", "Headphone Wireless", "Noise cancelling, baterai 30 jam, kondisi sangat baik.", IMG); add_item("Jam Tangan", "Jam Tangan Klasik", "Otomatis, stainless steel.", IMG2)
    AD.wait_for_selector("tr:has-text('Headphone') img.thumb"); check("Admin membuat 2 room + barang + foto lewat UI (status Menunggu Peserta)", AD.locator("#rooms-body tr").count() == 2 and "Menunggu Peserta" in txt(AD, "#rooms-body")); shot(AD, "02-admin-room.png")

    # ---------- Peserta: registrasi dengan saldo awal ----------
    A.click(".tab[data-mode=register]"); A.fill("#username", "andi"); A.fill("#password", "rahasia"); A.fill("#confirm", "rahasia"); A.click("#auth-btn")
    check("registrasi tanpa saldo ditolak (validasi UI)", "Saldo awal wajib" in txt(A, "#auth-msg"))
    A.fill("#balance", "12ab,3"); check("kolom saldo hanya menerima angka", A.input_value("#balance") == "123"); A.fill("#balance", "1000000"); shot(A, "03-client-registrasi.png")
    A.click("#auth-btn"); A.wait_for_function("document.querySelector('#auth-msg').textContent.includes('Registrasi berhasil')"); A.fill("#password", "rahasia"); A.click("#auth-btn"); A.wait_for_selector("#app", state="visible")
    register(B, "budi", "2000000"); register(C, "citra", "500000")
    check("saldo awal dari server tampil di dashboard (Andi Rp1.000.000, Budi Rp2.000.000)", "1.000.000" in txt(A, "#bal") and "2.000.000" in txt(B, "#bal") and "500.000" in txt(C, "#bal"))
    A.wait_for_function("document.querySelectorAll('.room').length===2"); A.wait_for_function("document.querySelector('.cover[data-photo]:not([data-photo=\"\"])')?.style.backgroundImage.includes('data:image')"); shot(A, "04-client-dashboard.png")
    A.click("#topup-open"); A.fill("#topup-amount", "0"); A.click("#topup-submit")
    A.wait_for_function("!document.querySelector('#topup-message').hidden")
    check("UI Desktop menolak nominal tambah saldo nol", "positif" in txt(A, "#topup-message"))
    A.fill("#topup-amount", "250000"); A.click("#topup-submit")
    A.wait_for_function("document.querySelector('#topup-available').textContent.includes('1.250.000')")
    check("UI Desktop top-up memperbarui saldo tersedia dari Server",
          "1.250.000" in txt(A, "#bal") and "2.000.000" in txt(B, "#bal")
          and "500.000" in txt(C, "#bal"))

    # ---------- Join + ruang tunggu + Live Chat ----------
    join(A, "Headphone"); join(B, "Headphone"); join(C, "Jam Tangan")
    check("top-up dinonaktifkan setelah JOIN ROOM",
          A.is_disabled("#topup-open")
          and "Tambah saldo hanya tersedia sebelum bergabung ke room." in txt(A, "#topup-locked"))
    A.wait_for_function("document.querySelector('#w-count').textContent==='2'")
    A.fill("#chat-input", "Saya ikut menawar."); A.click("#chat-form .primary"); B.wait_for_function("document.querySelector('#chat-log').innerText.includes('Saya ikut menawar.')")
    AD.locator("tr", has_text="Headphone").locator("[data-act=detail]").click(); AD.wait_for_function("document.querySelector('#dt-chat').innerText.includes('Saya ikut menawar.')")
    AD.fill("#dt-chat-input", "Barang dalam kondisi baik."); AD.click("#dt-chat-form .primary")
    B.fill("#chat-input", "Barangnya masih bagus?"); B.click("#chat-form .primary"); A.wait_for_function("document.querySelector('#chat-log').innerText.includes('kondisi baik') && document.querySelector('#chat-log').innerText.includes('masih bagus')")
    check("Live Chat real-time: peserta <-> peserta <-> Admin (nama, waktu, isi), room lain terpisah", all(x in txt(A, "#chat-log") for x in ("andi", "Admin", "budi", "Barangnya masih bagus?")) and "Saya ikut" not in txt(C, "#chat-log") and bool(__import__("re").search(r"\d\d[.:]\d\d", txt(A, "#chat-log"))))
    A.wait_for_selector("#w-img"); A.wait_for_function("document.querySelector('#w-img').style.backgroundImage.includes('data:image')"); shot(A, "05-client-ruang-tunggu-chat.png", True)

    # ---------- Admin mulai lelang -> peserta otomatis ke Live Auction ----------
    AD.wait_for_selector("#dt-btns [data-do=start]"); AD.click("#dt-btns [data-do=start]")
    for pg_ in (A, B): pg_.wait_for_selector("#r-live", state="visible", timeout=8000)
    check("Admin Mulai -> semua peserta room otomatis masuk Live Auction (timer, harga awal, tombol bid); room lain tidak", all(x in txt(A, "#r-live") for x in ("Sisa waktu", "Ajukan Bid")) and bool(__import__("re").search(r"0[45]:\d\d", txt(A, "#timer"))) and C.is_hidden("#r-live") and C.is_hidden("#w-started"))
    shot(A, "06-client-live-auction.png", True)

    # ---------- Bid ----------
    A.click("#bid-min"); check("tombol 'Bid minimum' mengisi Rp310.000", A.input_value("#bid-amount") == "310000"); A.click("#bid-btn")
    B.wait_for_function("document.querySelector('#highest').textContent.includes('310.000')"); check("A bid 310rb -> harga tertinggi & pemimpin tampil real-time di Budi", "andi" in txt(B, "#leader") and "310.000" in txt(B, "#r-bids"))
    check("saldo A ditahan (tersedia Rp940.000), saldo tidak dipotong", "940.000" in txt(A, "#bid-hint") and "1.250.000" in txt(A, "#bal"))
    B.fill("#bid-amount", "325000"); B.click("#bid-btn"); B.wait_for_function("document.querySelector('#bid-msg').textContent.includes('kelipatan')")
    B.fill("#bid-amount", "310000"); B.click("#bid-btn"); B.wait_for_function("document.querySelector('#bid-msg').textContent.includes('lebih tinggi')")
    check("bid tidak valid ditolak server dengan alasan (kelipatan, <= tertinggi)", B.locator("#bid-msg.bad").count() == 1)
    B.click("#bid-min"); B.click("#bid-btn"); A.wait_for_function("document.querySelector('#highest').textContent.includes('320.000')")
    A.wait_for_function("document.querySelector('#bid-hint').textContent.includes('Rp1.250.000')")
    check("B bid 320rb -> A kalah, hold A dilepas (tersedia kembali Rp1.250.000), hold B Rp320.000", "budi" in txt(A, "#leader") and "1.680.000" in txt(B, "#bid-hint"))
    A.fill("#bid-amount", "5000000"); A.click("#bid-btn"); A.wait_for_function("document.querySelector('#bid-msg').textContent.includes('Saldo tidak mencukupi')")
    check("bid melebihi saldo tersedia ditolak (saldo tidak berubah)", "1.250.000" in txt(A, "#bid-hint") and A.locator("#bid-msg.bad").count() == 1)
    B.wait_for_function("document.querySelector('#chat-log').innerText.includes('Penawaran budi diterima')"); shot(B, "07-client-proses-bid.png", True)
    AD.wait_for_function("document.querySelector('#dt-high').textContent.includes('320.000')"); check("Admin memantau live: timer, harga tertinggi, pemimpin, riwayat bid, saldo peserta", "budi" in txt(AD, "#dt-leader") and "andi" in txt(AD, "#dt-bids") and "Saldo" in txt(AD, "#dt-people")); shot(AD, "08-admin-monitor-live.png")

    # ---------- Server dimatikan paksa lalu dinyalakan lagi di tengah lelang ----------
    srv.kill(); srv.wait()
    for pg_ in (A, B, AD): pg_.wait_for_selector("#banner", state="visible", timeout=10000)
    check("server mati: banner + indikator 'Terputus' di Client & Admin", "Terputus" in txt(A, "#conn") and "Terputus" in txt(AD, "#conn")); shot(A, "09-client-server-terputus.png")
    A.wait_for_timeout(1500); srv = start_server()
    for pg_ in (A, B, AD): pg_.wait_for_selector("#banner", state="hidden", timeout=25000)
    A.wait_for_selector("#r-live", state="visible")
    check("server hidup lagi: Client & Admin tersambung otomatis, lelang tetap berjalan, harga tertinggi Rp320.000 utuh, tanpa duplikasi peserta", "320.000" in txt(A, "#highest") and "budi" in txt(A, "#leader") and txt(A, "#w-count") == "2" and "Terhubung" in txt(A, "#conn")
          and bool(__import__("re").search(r"0[1-4]:\d\d", txt(A, "#timer"))))
    A.fill("#chat-input", "Server sempat mati, lanjut!"); A.click("#chat-form .primary"); B.wait_for_function("document.querySelector('#chat-log').innerText.includes('lanjut!')")

    # ---------- Admin akhiri lelang (dengan konfirmasi) -> hasil pemenang ----------
    AD.wait_for_selector("#dt-btns [data-do=end]"); AD.click("#dt-btns [data-do=end]"); AD.wait_for_selector("#m-confirm", state="visible"); AD.click("#c-yes")
    for pg_ in (A, B): pg_.wait_for_selector("#r-result", state="visible", timeout=8000)
    check("hasil: pemenang Budi, harga akhir Rp320.000, status Selesai (nama barang & foto), kalah mendapat info dana kembali", all(x in txt(B, "#r-result") for x in ("budi", "Rp320.000", "Headphone Wireless", "dipotong")) and "Dana yang Anda tahan sudah dikembalikan" in txt(A, "#r-result") and "Selesai" in txt(B, "#w-badge") and C.is_hidden("#r-result"))
    B.click("[data-view=dashboard]"); A.click("[data-view=dashboard]"); B.wait_for_function("document.querySelector('#bal').innerText.includes('1.680.000')")
    check("saldo pemenang dipotong (Rp2.000.000 -> Rp1.680.000); saldo peserta lain tetap & tidak ditahan", "1.680.000" in txt(B, "#bal") and "1.250.000" in txt(A, "#bal") and "Rp0" in txt(A, "#bal"))
    B.click("[data-view=wait]"); shot(B, "10-client-hasil-pemenang.png", True); A.click("[data-view=wait]")
    check("setelah selesai: bid & chat ditutup", A.is_disabled("#chat-input") and AD.is_disabled("#dt-chat-input"))
    check("tambah saldo tetap terkunci pada halaman hasil sebelum keluar room",
          A.is_disabled("#topup-open")
          and "Tambah saldo hanya tersedia sebelum bergabung ke room." in txt(A, "#topup-locked"))
    A.click("#leave"); A.wait_for_selector("#v-dashboard", state="visible")
    check("keluar dari room mengaktifkan kembali top-up",
          not A.is_disabled("#topup-open") and "Tambah Saldo" in txt(A, "#topup-open"))

    # ---------- Riwayat ----------
    A.click("[data-view=history]"); A.wait_for_selector("#h-rooms tr"); A.wait_for_function("document.querySelector('#h-tx').innerText.includes('Dana ditahan')")
    check("riwayat peserta mencatat tambah saldo, lelang, dan saldo hold",
          all(x in txt(A, "#h-rooms") for x in ("Kalah", "Rp310.000", "Rp320.000"))
          and all(x in txt(A, "#h-tx") for x in ("Saldo awal", "Tambah saldo", "Dana ditahan", "Hold dilepas")))
    B.click("[data-view=history]"); B.wait_for_function("document.querySelector('#h-tx').innerText.includes('Dipotong')"); check("riwayat pemenang: 'Menang' + transaksi 'Dipotong (menang)'", "Menang" in txt(B, "#h-rooms") and "Dipotong" in txt(B, "#h-tx"))
    shot(B, "11-client-riwayat.png", True); B.click("#h-rooms button"); B.wait_for_selector("#m-detail", state="visible"); B.wait_for_function("document.querySelector('#d-body').innerText.includes('Barangnya masih bagus?')")
    check("detail riwayat: seluruh bid & chat tersimpan", all(x in txt(B, "#d-body") for x in ("Rp310.000", "Rp320.000", "lanjut!", "Admin")))
    AD.click("#m-detail [data-close]") if AD.is_visible("#m-detail") else None; AD.click("[data-view=history]"); AD.wait_for_selector("#ah-rooms tr"); AD.wait_for_function("document.querySelector('#ah-tx').innerText.includes('Dipotong')")
    check("riwayat Admin: pemenang dan transaksi tambah saldo", all(x in txt(AD, "#ah-rooms") for x in ("budi", "Rp320.000", "Headphone Wireless", "Ada pemenang")) and all(x in txt(AD, "#ah-tx") for x in ("andi", "budi", "citra", "Saldo awal", "Tambah saldo")))
    shot(AD, "12-admin-riwayat.png", True); AD.click("[data-view=dashboard]"); AD.wait_for_function("document.querySelector('#stats').innerText.includes('Selesai')"); shot(AD, "13-admin-dashboard-akhir.png")
    for n, l in (("Admin", lAD), ("A", lA), ("B", lB), ("C", lC)): check(f"tidak ada error JavaScript di jendela {n}", not l)
    for l in (lAD, lA, lB, lC): print("console:", l)
    b.close()
srv.kill(); [os.remove(f) for f in (IMG, IMG2)]
print("errors di log server:", open("/tmp/ui_final_srv.log").read().count("[!]"))
print(f"\nHasil UI final: {'SEMUA LULUS' if not fails else 'GAGAL: ' + str(fails)}"); sys.exit(1 if fails else 0)

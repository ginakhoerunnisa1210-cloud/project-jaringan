"""Tes UI end-to-end: membuka frontend/admin/index.html di Chromium headless.
window.pywebview.api diganti shim yang meneruskan ke NetworkClient asli -> server TCP asli.
(Jendela PyWebView native tidak bisa dibuka di server tanpa layar; kode frontend & jalur data identik.)
Pemakaian: python tests/ui_test_stage4.py <folder_screenshot>"""
import sys, os, zlib, struct, glob
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright
from client.network import NetworkClient
from shared import config

OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
def png(w, h):
    rows = b"".join(b"\x00" + b"".join(bytes((40 + 180 * x // w, 90 + 100 * y // h, 200 - 120 * x // w)) for x in range(w)) for y in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(rows)) + ch(b"IEND", b"")
IMG = os.path.join(OUT, "_foto_uji.png"); open(IMG, "wb").write(png(600, 400))
BIG = os.path.join(OUT, "_besar.png"); open(BIG, "wb").write(b"\x89PNG\r\n\x1a\n" + b"0" * (6 * 1024 * 1024))
net = {}
def connect(h, p):
    try: n = NetworkClient(); n.connect(h, int(p)); net["n"] = n; return {"status": "SUCCESS"}
    except Exception as e: return {"status": "ERROR", "message": f"Tidak dapat terhubung ke {h}:{p} ({e})"}
request = lambda a, d: net["n"].request(a, d or {}, timeout=30)
fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)

with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1220, "height": 800})
    logs = []; pg.on("console", lambda m: logs.append(m.text) if m.type == "error" else None); pg.on("pageerror", lambda e: logs.append(str(e)))
    pg.expose_function("__connect", connect); pg.expose_function("__request", request)
    pg.add_init_script("window.pywebview={api:{connect:(h,p)=>window.__connect(h,p),request:(a,d)=>window.__request(a,d)}};")
    pg.goto("file://" + os.path.join(config.BASE_DIR, "frontend", "admin", "index.html"))
    shot = lambda n: pg.screenshot(path=os.path.join(OUT, n))

    pg.fill("#password", "x"); pg.fill("#port", "5999"); pg.click("#login-btn"); pg.wait_for_selector("#login-err:not([hidden])")
    check("server tak terjangkau -> pesan error", "Tidak dapat terhubung" in pg.inner_text("#login-err")); pg.fill("#port", str(config.SERVER_PORT))
    pg.fill("#password", "salah"); pg.click("#login-btn"); pg.wait_for_function("document.querySelector('#login-err').textContent.includes('salah')")
    check("password salah ditolak", pg.is_hidden("#app")); shot("01-login.png")
    pg.fill("#password", config.DEFAULT_ADMIN[1]); pg.click("#login-btn"); pg.wait_for_selector("#app:not([hidden])")
    check("login Admin berhasil -> dashboard", pg.inner_text("#me") == "admin" and pg.locator(".stat").count() == 9)

    def new_room(name):
        pg.click("#new-room"); pg.fill("#room-name", name); pg.click("#room-form .primary"); pg.wait_for_selector(f"tr:has-text(\"{name}\")" if '"' not in name else "tr", timeout=5000)
    new_room("Lelang Headphone Wireless"); new_room("Lelang Jam Tangan Klasik")
    check("daftar room tampil (2 room, status Menunggu)", pg.locator("#rooms-body tr").count() == 2 and "Menunggu Barang" in pg.inner_text("#rooms-body")); shot("03-rooms-menunggu.png")

    row = pg.locator("tr", has_text="Headphone"); row.locator("[data-act=item]").click()
    pg.fill("#i-name", "Headphone Wireless"); pg.fill("#i-desc", "Noise cancelling, baterai 30 jam, kondisi sangat baik.")
    pg.fill("#i-start", "300000"); pg.fill("#i-step", "10000"); pg.fill("#i-dur", "10"); pg.set_input_files("#i-photo", IMG)
    pg.wait_for_function("document.querySelector('#pv-img').style.backgroundImage.includes('data:image')")
    check("preview barang tampil (nama, harga, foto)", "Headphone" in pg.inner_text("#pv-name") and "300.000" in pg.inner_text("#pv-start")); shot("04-tambah-barang.png")
    pg.click("#item-form .primary"); pg.wait_for_selector("#m-item", state="hidden"); pg.wait_for_selector("tr:has-text('Headphone') img.thumb")
    txt = pg.inner_text("tr:has-text('Headphone')")
    check("barang tersimpan: status Siap Dimulai + info harga + thumbnail", "Menunggu Peserta" in txt and "300.000" in txt and "10.000" in txt and "10 mnt" in txt)
    check("foto ada di assets/uploads", len(glob.glob(os.path.join(config.UPLOAD_DIR, "*.png"))) >= 1); shot("05-rooms-barang.png")

    pg.click("#new-room"); pg.fill("#room-name", "<img src=x onerror=window.__xss=1>"); pg.click("#room-form .primary"); pg.wait_for_selector("tr:has-text('<img')")
    check("nama room berisi HTML tidak dieksekusi (anti-XSS)", pg.evaluate("window.__xss") is None)
    xr = pg.locator("tr", has_text="<img"); xr.locator("[data-act=item]").click()
    pg.set_input_files("#i-photo", BIG); check("foto >5 MB ditolak di UI", "5 MB" in pg.inner_text("#item-err"))
    pg.fill("#i-name", "   "); pg.fill("#i-start", "1000"); pg.fill("#i-step", "100"); pg.click("#item-form .primary"); pg.wait_for_function("document.querySelector('#item-err').textContent.includes('Nama')")
    check("error dari server tampil di form", pg.is_visible("#m-item")); pg.click("#item-form [data-close]")
    xr.locator("[data-act=del]").click(); xr.locator("[data-act=del]").click(); pg.wait_for_function("!document.body.innerText.includes('<img src=x')")
    check("hapus room (2 klik konfirmasi) berhasil", pg.locator("#rooms-body tr").count() == 2)

    pg.click("[data-view=dashboard]"); pg.wait_for_timeout(300); st = pg.inner_text("#stats")
    check("dashboard: 2 room, 1 menunggu, 1 siap dimulai, 1 barang", "2\nTotal Room" in st and "1\nMenunggu Barang" in st and "1\nMenunggu Peserta" in st and "1\nBarang Terdaftar" in st); shot("02-dashboard.png")
    check("tidak ada error console JavaScript", not logs or all("Failed to load resource" in l for l in logs)); print("console:", logs)
    b.close()
for f in (IMG, BIG): os.remove(f)
print(f"\nHasil UI: {'SEMUA LULUS' if not fails else 'GAGAL: ' + str(fails)}"); sys.exit(1 if fails else 0)

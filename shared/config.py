import os
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC_BASE_URL = os.environ.get("AUCTION_PUBLIC_BASE_URL", "").strip().rstrip("/")
PRODUCTION = PUBLIC_BASE_URL.startswith("https://")
# Di production, TCP hanya lokal: tidak pernah terbuka ke internet tanpa enkripsi.
SERVER_HOST = os.environ.get("AUCTION_SERVER_HOST", "127.0.0.1" if PRODUCTION else "0.0.0.0")
ADMIN_PASSWORD = os.environ.get("AUCTION_ADMIN_PASSWORD", "")
SERVER_PORT = int(os.environ.get("AUCTION_SERVER_PORT", "5555"))
TCP_CONNECT_HOST = os.environ.get("AUCTION_TCP_CONNECT_HOST", "127.0.0.1")
WEB_HOST = os.environ.get("AUCTION_WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.environ.get("PORT", os.environ.get("AUCTION_WEB_PORT", "8000")))
DB_PATH = os.environ.get("AUCTION_DB_PATH", os.path.join(BASE_DIR, "database", "auction.db"))
UPLOAD_DIR = os.environ.get("AUCTION_UPLOAD_DIR", os.path.join(BASE_DIR, "assets", "uploads"))
DEFAULT_ADMIN = ("admin", "admin123")   # hanya fallback lokal/testing; production wajib AUCTION_ADMIN_PASSWORD
DEFAULT_BALANCE = 1_000_000

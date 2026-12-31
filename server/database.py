import sqlite3, os, hashlib, hmac, secrets
from contextlib import contextmanager
from shared import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS admin(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  balance INTEGER NOT NULL DEFAULT 0, held INTEGER NOT NULL DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY, name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'WAITING', created_at TEXT DEFAULT CURRENT_TIMESTAMP, started_at TEXT, ended_at TEXT,
  winner_id INTEGER, final_price INTEGER);
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, room_id INTEGER UNIQUE NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
  name TEXT NOT NULL, description TEXT, photo_path TEXT, start_price INTEGER NOT NULL, bid_step INTEGER NOT NULL, duration_sec INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS room_participants(room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id), joined_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(room_id,user_id));
CREATE TABLE IF NOT EXISTS bids(id INTEGER PRIMARY KEY, room_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  amount INTEGER NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS chat_messages(id INTEGER PRIMARY KEY, room_id INTEGER NOT NULL, sender TEXT NOT NULL,
  message TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS balance_transactions(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, room_id INTEGER,
  kind TEXT NOT NULL, amount INTEGER NOT NULL, idempotency_key TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""

def hash_password(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + "$" + h.hex()

def verify_password(pw, stored):
    salt_hex, h_hex = stored.split("$")
    return hmac.compare_digest(hash_password(pw, bytes.fromhex(salt_hex)).split("$")[1], h_hex)

@contextmanager
def get_db(immediate=False):
    """Satu koneksi per operasi; commit otomatis (transaksi atomik), rollback jika error."""
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        if immediate: conn.execute("BEGIN IMMEDIATE")   # kunci tulis di awal: cegah race join vs mulai lelang
        yield conn
        conn.commit()
    except Exception:
        conn.rollback(); raise
    finally:
        conn.close()

def init_db():
    os.makedirs(os.path.dirname(config.DB_PATH), exist_ok=True)
    os.makedirs(config.UPLOAD_DIR, exist_ok=True)
    with get_db() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        u, p = config.DEFAULT_ADMIN
        new = config.ADMIN_PASSWORD
        row = db.execute("SELECT password_hash FROM admin WHERE username=?", (u,)).fetchone()
        if config.PRODUCTION and (len(new) < 12 or new == p):
            raise RuntimeError("Isi AUCTION_ADMIN_PASSWORD (minimal 12 karakter) sebelum menjalankan production.")
        if row and new and verify_password(p, row[0]):
            db.execute("UPDATE admin SET password_hash=? WHERE username=?", (hash_password(new), u))
        p = new or p
        if not row:
            db.execute("INSERT INTO admin(username,password_hash) VALUES(?,?)", (u, hash_password(p)))

"""Migrasi skema yang aman & idempoten (boleh dijalankan berulang kali). Tidak menghapus data lama.
Kolom uang disimpan sebagai TEXT agar nominal sebesar apa pun tetap presisi (INTEGER SQLite hanya 64-bit);
kolom INTEGER lama dipertahankan sebagai 'legacy'."""
from server import database as dbm

def _cols(db, t): return {r[1] for r in db.execute(f"PRAGMA table_info({t})")}
def _add(db, t, col, decl):
    if col not in _cols(db, t): db.execute(f"ALTER TABLE {t} ADD COLUMN {col} {decl}")

def migrate():
    with dbm.get_db() as db:
        _add(db, "users", "bal", "TEXT"); _add(db, "users", "hold", "TEXT")
        db.execute("UPDATE users SET bal=CAST(balance AS TEXT) WHERE bal IS NULL")
        db.execute("UPDATE users SET hold=CAST(held AS TEXT) WHERE hold IS NULL")
        if "left_at" not in _cols(db, "room_participants"):
            if not db.in_transaction: db.execute("BEGIN IMMEDIATE")   # kolom + isian data lama satu transaksi
            _add(db, "room_participants", "left_at", "TEXT")
            # Data lama: lelang yang sudah selesai sebelum pembaruan dianggap sudah ditinggalkan.
            db.execute("UPDATE room_participants SET left_at=CURRENT_TIMESTAMP "
                       "WHERE room_id IN (SELECT id FROM rooms WHERE status='FINISHED')")
        _add(db, "rooms", "start_epoch", "REAL"); _add(db, "rooms", "end_epoch", "REAL"); _add(db, "rooms", "final_price_txt", "TEXT")
        _add(db, "bids", "amount_txt", "TEXT")
        db.execute("UPDATE bids SET amount_txt=CAST(amount AS TEXT) WHERE amount_txt IS NULL")
        _add(db, "chat_messages", "sender_role", "TEXT NOT NULL DEFAULT 'user'")
        for c in ("amount_txt", "bal_after", "hold_after", "note", "idempotency_key"): _add(db, "balance_transactions", c, "TEXT")
        db.executescript("""
CREATE TABLE IF NOT EXISTS auction_results(room_id INTEGER PRIMARY KEY REFERENCES rooms(id) ON DELETE CASCADE,
  outcome TEXT NOT NULL, reason TEXT, winner_id INTEGER, final_price_txt TEXT, total_bids INTEGER NOT NULL DEFAULT 0,
  ended_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_bids_room ON bids(room_id,id);
CREATE INDEX IF NOT EXISTS idx_chat_room ON chat_messages(room_id,id);
CREATE INDEX IF NOT EXISTS idx_tx_user ON balance_transactions(user_id,id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tx_user_idempotency ON balance_transactions(user_id,idempotency_key)
  WHERE idempotency_key IS NOT NULL;
CREATE TABLE IF NOT EXISTS room_shares(room_id INTEGER PRIMARY KEY REFERENCES rooms(id) ON DELETE CASCADE,
  token TEXT UNIQUE NOT NULL, revoked INTEGER NOT NULL DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
PRAGMA user_version=5;""")

"""Uji migrasi: DB skema lama (Tahap 1-5) berisi data -> migrate() -> data utuh; dijalankan 2x tanpa merusak."""
import sys, os, sqlite3, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import config
from server import database as dbm, migrations
fails = []
def check(n, c):
    print(("PASS " if c else "FAIL ") + n)
    if not c: fails.append(n)
tmp = tempfile.mkdtemp(); config.DB_PATH = os.path.join(tmp, "old.db"); config.UPLOAD_DIR = os.path.join(tmp, "up")
c = sqlite3.connect(config.DB_PATH); c.executescript(dbm.SCHEMA.replace(", idempotency_key TEXT", ""))  # skema sebelum idempotensi
c.execute("INSERT INTO users(username,password_hash,balance,held) VALUES('lama',?,750000,100000)", (dbm.hash_password("pw"),))
c.execute("INSERT INTO rooms(name,status) VALUES('R-lama','FINISHED')"); c.execute("INSERT INTO bids(room_id,user_id,amount) VALUES(1,1,123000)")
c.execute("INSERT INTO chat_messages(room_id,sender,message) VALUES(1,'lama','halo')"); c.commit(); c.close()
for i in (1, 2):
    dbm.init_db(); migrations.migrate()
    with dbm.get_db() as db:
        u = db.execute("SELECT * FROM users").fetchone(); b = db.execute("SELECT * FROM bids").fetchone(); m = db.execute("SELECT * FROM chat_messages").fetchone()
        check(f"migrasi #{i}: saldo & hold lama dipindah ke kolom presisi", (u["bal"], u["hold"]) == ("750000", "100000") and u["balance"] == 750000)
        check(f"migrasi #{i}: bid & chat lama utuh", b["amount_txt"] == "123000" and m["message"] == "halo" and m["sender_role"] == "user")
        check(f"migrasi #{i}: tabel auction_results ada, jumlah user tetap 1", db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1 and db.execute("SELECT COUNT(*) FROM auction_results").fetchone()[0] == 0)
        check(f"migrasi #{i}: password lama masih valid (hash tidak berubah)", dbm.verify_password("pw", u["password_hash"]))
        check(f"migrasi #{i}: kolom idempotensi tambah saldo tersedia", "idempotency_key" in {r[1] for r in db.execute("PRAGMA table_info(balance_transactions)")}
              and any(r[1] == "idx_tx_user_idempotency" for r in db.execute("PRAGMA index_list(balance_transactions)")))
print("Hasil:", "SEMUA LULUS" if not fails else "GAGAL " + str(fails)); sys.exit(1 if fails else 0)

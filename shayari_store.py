import json
import sqlite3
from pathlib import Path

from config import DB_PATH

POOLS: dict[str, str] = {
    "shayari": ".shayari",
    "raid": ".raid",
    "replyraid": ".replyraid",
    "sraid": ".sraid",
    "joke": ".joke",
}


class ShayariStore:
    def __init__(self, db_path: str = DB_PATH) -> None:
        self.db_path = db_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS content_pool (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pool TEXT NOT NULL DEFAULT 'shayari',
                    text TEXT NOT NULL,
                    added_by INTEGER NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS profile_backups (
                    owner_id INTEGER PRIMARY KEY,
                    backup_json TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_sessions (
                    tg_user_id INTEGER PRIMARY KEY,
                    phone TEXT NOT NULL,
                    session_string TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kv_settings (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def add_item(self, pool: str, text: str, added_by: int) -> int:
        clean_pool = pool.strip().lower()
        clean_text = text.strip()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO content_pool (pool, text, added_by) VALUES (?, ?, ?)",
                (clean_pool, clean_text, added_by),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_items(self, pool: str, limit: int = 10) -> list[dict]:
        clean_pool = pool.strip().lower()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, pool, text, added_by, created_at FROM content_pool "
                "WHERE pool = ? ORDER BY id DESC LIMIT ?",
                (clean_pool, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_random_item(self, pool: str) -> str | None:
        clean_pool = pool.strip().lower()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT text FROM content_pool WHERE pool = ? ORDER BY RANDOM() LIMIT 1",
                (clean_pool,),
            ).fetchone()
            return str(row["text"]) if row else None

    def delete_item(self, item_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM content_pool WHERE id = ?", (item_id,))
            conn.commit()
            return cur.rowcount > 0

    def count_items(self, pool: str | None = None) -> int:
        with self._connect() as conn:
            if pool:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM content_pool WHERE pool = ?",
                    (pool.strip().lower(),),
                ).fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM content_pool").fetchone()
            return int(row["cnt"]) if row else 0

    def save_profile_backup(self, owner_id: int, backup_data: dict) -> None:
        payload = json.dumps(backup_data, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO profile_backups (owner_id, backup_json, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(owner_id) DO UPDATE SET
                    backup_json = excluded.backup_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (owner_id, payload),
            )
            conn.commit()

    def get_profile_backup(self, owner_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT backup_json FROM profile_backups WHERE owner_id = ?",
                (owner_id,),
            ).fetchone()
            if not row:
                return None
            return json.loads(row["backup_json"])

    def save_user_session(self, tg_user_id: int, phone: str, session_string: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_sessions (tg_user_id, phone, session_string, updated_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(tg_user_id) DO UPDATE SET
                    phone = excluded.phone,
                    session_string = excluded.session_string,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (tg_user_id, phone.strip(), session_string.strip()),
            )
            conn.commit()

    def delete_user_session(self, tg_user_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM user_sessions WHERE tg_user_id = ?", (tg_user_id,))
            conn.commit()
            return cur.rowcount > 0

    def list_active_sessions(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT tg_user_id, phone, updated_at FROM user_sessions ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def list_active_sessions_with_strings(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT tg_user_id, phone, session_string, updated_at FROM user_sessions ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO kv_settings (k, v) VALUES (?, ?)
                ON CONFLICT(k) DO UPDATE SET v = excluded.v
                """,
                (key, value),
            )
            conn.commit()

    def seed_defaults_if_empty(self, defaults: dict[str, list[str]], added_by: int = 0) -> int:
        inserted = 0
        with self._connect() as conn:
            for pool, lines in defaults.items():
                clean_pool = pool.strip().lower()
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM content_pool WHERE pool = ?",
                    (clean_pool,),
                ).fetchone()
                cnt = int(row["cnt"]) if row else 0
                if cnt == 0:
                    for line in lines:
                        clean_line = (line or "").strip()
                        if clean_line:
                            conn.execute(
                                "INSERT INTO content_pool (pool, text, added_by) VALUES (?, ?, ?)",
                                (clean_pool, clean_line, added_by),
                            )
                            inserted += 1
            conn.commit()
        return inserted

    def seed_from_pool_files(self, pools_dir: str = "pools", added_by: int = 0) -> int:
        base = Path(pools_dir)
        if not base.exists() or not base.is_dir():
            return 0

        inserted = 0
        with self._connect() as conn:
            for pool_name in POOLS.keys():
                file_path = base / f"{pool_name}.txt"
                if not file_path.exists() or not file_path.is_file():
                    continue

                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM content_pool WHERE pool = ?",
                    (pool_name,),
                ).fetchone()
                if int(row["cnt"] if row else 0) > 0:
                    continue

                raw = file_path.read_text(encoding="utf-8")
                blocks = [b.strip() for b in raw.split("\n---\n") if b.strip()]
                if len(blocks) == 1 and "\n\n" in blocks[0]:
                    blocks = [b.strip() for b in blocks[0].split("\n\n") if b.strip()]

                for item in blocks:
                    conn.execute(
                        "INSERT INTO content_pool (pool, text, added_by) VALUES (?, ?, ?)",
                        (pool_name, item, added_by),
                    )
                    inserted += 1
            conn.commit()
        return inserted

    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT v FROM kv_settings WHERE k = ?", (key,)).fetchone()
            return str(row["v"]) if row else default

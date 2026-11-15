"""A small SQLite store. Each collection keeps its records as JSON, validated by the models on the way in and out."""
import json
import sqlite3
import threading
from typing import Iterable, Optional, Type, TypeVar

from pydantic import BaseModel

from . import config

M = TypeVar("M", bound=BaseModel)
_lock = threading.RLock()  # one connection is shared by the server threads, so every use goes through this lock


class Store:
    def __init__(self, path: str | None = None):
        self.conn = sqlite3.connect(str(path or config.DB_PATH), check_same_thread=False)
        self.conn.execute("CREATE TABLE IF NOT EXISTS records (collection TEXT, id TEXT, body TEXT, seq INTEGER, PRIMARY KEY (collection, id))")
        self.conn.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, body TEXT)")
        self.conn.commit()

    # ---- records
    def put(self, collection: str, key: str, item: BaseModel) -> None:
        with _lock:
            row = self.conn.execute("SELECT seq FROM records WHERE collection=? AND id=?", (collection, key)).fetchone()
            seq = row[0] if row else (self.conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM records WHERE collection=?", (collection,)).fetchone()[0])
            self.conn.execute("INSERT OR REPLACE INTO records VALUES (?, ?, ?, ?)", (collection, key, item.model_dump_json(by_alias=True), seq))
            self.conn.commit()

    def get(self, collection: str, key: str, model: Type[M]) -> Optional[M]:
        with _lock:
            row = self.conn.execute("SELECT body FROM records WHERE collection=? AND id=?", (collection, key)).fetchone()
        return model.model_validate_json(row[0]) if row else None

    def all(self, collection: str, model: Type[M], newest_first: bool = False) -> list[M]:
        order = "DESC" if newest_first else "ASC"
        with _lock:
            rows = self.conn.execute(f"SELECT body FROM records WHERE collection=? ORDER BY seq {order}", (collection,)).fetchall()
        return [model.model_validate_json(r[0]) for r in rows]

    def delete(self, collection: str, key: str) -> bool:
        with _lock:
            cur = self.conn.execute("DELETE FROM records WHERE collection=? AND id=?", (collection, key))
            self.conn.commit()
            return cur.rowcount > 0

    def clear(self, collections: Iterable[str]) -> None:
        with _lock:
            for c in collections:
                self.conn.execute("DELETE FROM records WHERE collection=?", (c,))
            self.conn.commit()

    # ---- cache for map lookups and travel times
    def cache_get(self, key: str):
        with _lock:
            row = self.conn.execute("SELECT body FROM cache WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def cache_put(self, key: str, value) -> None:
        with _lock:
            self.conn.execute("INSERT OR REPLACE INTO cache VALUES (?, ?)", (key, json.dumps(value)))
            self.conn.commit()

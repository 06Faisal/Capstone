"""Where everything is saved. Records are kept as JSON, checked by the models on the way in and out.

Uses Postgres when DATABASE_URL (or POSTGRES_URL) is set, e.g. a free Neon database on Vercel;
otherwise a SQLite file on this computer (data/coldchain.db).
"""
import json
import os
import sqlite3
import threading
from typing import Any, Iterable, Optional, Type, TypeVar

from pydantic import BaseModel

from . import config

M = TypeVar("M", bound=BaseModel)

SCHEMA = [
    "CREATE TABLE IF NOT EXISTS records (collection TEXT, id TEXT, body TEXT, seq INTEGER, PRIMARY KEY (collection, id))",
    "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, body TEXT)",
]


class Store:
    def __init__(self, path: str | None = None, url: str | None = None):
        self.url = url if url is not None else (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "")
        self.path = str(path or config.DB_PATH)
        self.lock = threading.RLock()  # one connection is shared by the server threads
        self.conn: Any = None
        self._connect()
        for sql in SCHEMA:
            self._run(sql)

    @property
    def kind(self) -> str:
        return "postgres" if self.url else "sqlite"

    def _connect(self) -> None:
        if self.url:
            import psycopg
            self.conn = psycopg.connect(self.url, autocommit=True)
        else:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)

    def _run(self, sql: str, args: tuple = (), fetch: str = "") -> Any:
        """Runs one statement. `?` placeholders work for both databases. Reconnects once if the connection dropped."""
        if self.url:
            sql = sql.replace("?", "%s")
        with self.lock:
            for attempt in (1, 2):
                try:
                    cur = self.conn.execute(sql, args)
                    if fetch == "one":
                        return cur.fetchone()
                    if fetch == "all":
                        return cur.fetchall()
                    return cur.rowcount
                except Exception:
                    if attempt == 2 or not self.url:
                        raise
                    self._connect()

    # ---- records
    def put(self, collection: str, key: str, item: BaseModel) -> None:
        body = item.model_dump_json(by_alias=True)
        with self.lock:
            row = self._run("SELECT seq FROM records WHERE collection=? AND id=?", (collection, key), "one")
            if row:
                self._run("UPDATE records SET body=? WHERE collection=? AND id=?", (body, collection, key))
            else:
                seq = self._run("SELECT COALESCE(MAX(seq), 0) + 1 FROM records WHERE collection=?", (collection,), "one")[0]
                self._run("INSERT INTO records (collection, id, body, seq) VALUES (?, ?, ?, ?)", (collection, key, body, seq))

    def get(self, collection: str, key: str, model: Type[M]) -> Optional[M]:
        row = self._run("SELECT body FROM records WHERE collection=? AND id=?", (collection, key), "one")
        return model.model_validate_json(row[0]) if row else None

    def all(self, collection: str, model: Type[M], newest_first: bool = False) -> list[M]:
        order = "DESC" if newest_first else "ASC"
        rows = self._run(f"SELECT body FROM records WHERE collection=? ORDER BY seq {order}", (collection,), "all")
        return [model.model_validate_json(r[0]) for r in rows]

    def delete(self, collection: str, key: str) -> bool:
        return self._run("DELETE FROM records WHERE collection=? AND id=?", (collection, key)) > 0

    def clear(self, collections: Iterable[str]) -> None:
        for c in collections:
            self._run("DELETE FROM records WHERE collection=?", (c,))

    # ---- cache for map lookups and travel times
    def cache_get(self, key: str):
        row = self._run("SELECT body FROM cache WHERE key=?", (key,), "one")
        return json.loads(row[0]) if row else None

    def cache_put(self, key: str, value) -> None:
        body = json.dumps(value)
        with self.lock:
            if self._run("UPDATE cache SET body=? WHERE key=?", (body, key)) == 0:
                self._run("INSERT INTO cache (key, body) VALUES (?, ?)", (key, body))

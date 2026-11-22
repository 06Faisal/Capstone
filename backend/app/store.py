"""Where everything is saved. Records are kept as JSON, checked by the models on the way in and out.

Uses Postgres when DATABASE_URL (or POSTGRES_URL) is set, e.g. a free Neon database on Vercel;
otherwise a SQLite file on this computer (data/coldchain.db).
"""
import json
import logging
import os
import random
import sqlite3
import threading
import time
from typing import Any, Iterable, Optional, Type, TypeVar

from pydantic import BaseModel, ValidationError

from . import config

M = TypeVar("M", bound=BaseModel)
log = logging.getLogger("coldchain.store")

# The database's shape, as numbered steps. Each runs once per database, in order, and is recorded in schema_version.
# Add a new step at the end for any change; never edit or remove a step that has run. Steps must be safe to run twice
# (IF NOT EXISTS, ON CONFLICT ...), because two copies of the server may start at the same moment.
MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (1, "records, cache and request limits", [
        "CREATE TABLE IF NOT EXISTS records (collection TEXT, id TEXT, body TEXT, seq INTEGER, PRIMARY KEY (collection, id))",
        "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, body TEXT)",
        "CREATE TABLE IF NOT EXISTS rate_limits (key TEXT PRIMARY KEY, window_start BIGINT, hits INTEGER)",
    ]),
    # Monthly allowances for paid services. Kept apart from rate_limits, whose old rows are cleared, so a quiet day never resets them.
    (2, "monthly allowances", ["CREATE TABLE IF NOT EXISTS budgets (key TEXT PRIMARY KEY, used INTEGER)"]),
    # Records are read and numbered in order of `seq` within a collection; with a long activity log this keeps that quick.
    (3, "records in order", ["CREATE INDEX IF NOT EXISTS records_by_seq ON records (collection, seq)"]),
]


class Store:
    def __init__(self, path: str | None = None, url: str | None = None):
        self.url = url if url is not None else (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "")
        self.path = str(path or config.DB_PATH)
        self.lock = threading.RLock()  # one connection is shared by the server threads
        self.conn: Any = None
        self._connect()
        self.migrate()

    def migrate(self) -> int:
        """Brings the database up to the latest shape. Returns its version."""
        self._run("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, name TEXT, applied_at BIGINT)")
        done = {row[0] for row in self._run("SELECT version FROM schema_version", (), "all")}
        for version, name, steps in MIGRATIONS:
            if version in done:
                continue
            for sql in steps:
                self._run(sql)
            self._run("INSERT INTO schema_version (version, name, applied_at) VALUES (?, ?, ?) ON CONFLICT (version) DO NOTHING", (version, name, int(time.time())))
            log.info("Database updated to version %s (%s)", version, name)
        return max(v for v, _, _ in MIGRATIONS)

    @property
    def kind(self) -> str:
        return "postgres" if self.url else "sqlite"

    def close(self) -> None:
        """Gives the connection back; a hosted Postgres allows only so many at once."""
        with self.lock:
            if self.conn is not None:
                try:
                    self.conn.close()
                except Exception:  # already broken: nothing to give back
                    pass
                self.conn = None

    def _connect(self) -> None:
        self.close()  # a reconnect must not leave the dropped connection open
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
            if self.conn is None:  # closed (the server stopped, or a test finished with it): open it again
                self._connect()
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
    _INSERT = ("INSERT INTO records (collection, id, body, seq) VALUES (?, ?, ?, (SELECT COALESCE(MAX(seq), 0) + 1 FROM records WHERE collection=?)) "
               "ON CONFLICT (collection, id) DO ")

    def put(self, collection: str, key: str, item: BaseModel) -> None:
        """Saves a record, replacing one with the same key. One statement, so two servers saving at once cannot clash."""
        self._run(self._INSERT + "UPDATE SET body = excluded.body", (collection, key, item.model_dump_json(by_alias=True), collection))

    def get_raw(self, collection: str, key: str) -> Optional[str]:
        """A record exactly as saved, for `replace_if`."""
        row = self._run("SELECT body FROM records WHERE collection=? AND id=?", (collection, key), "one")
        return row[0] if row else None

    def replace_if(self, collection: str, key: str, item: BaseModel, expected: Optional[str]) -> bool:
        """Saves a record only if it is still exactly as read (`expected`; None: it must not exist yet).
        False, changing nothing, when another request changed it in between, so neither change is lost unseen."""
        body = item.model_dump_json(by_alias=True)
        if expected is None:
            return self._run(self._INSERT + "NOTHING", (collection, key, body, collection)) > 0
        return self._run("UPDATE records SET body=? WHERE collection=? AND id=? AND body=?", (body, collection, key, expected)) > 0

    def _load(self, collection: str, key: str, body: str, model: Type[M]) -> Optional[M]:
        """A saved record that no longer passes the model's checks (saved by an older version, or damaged) is skipped
        and logged, so one bad record can never stop every screen from loading. It is kept, never deleted, so a
        mistake in a new version can be put right without losing data."""
        try:
            return model.model_validate_json(body)
        except ValidationError as e:
            log.warning("Skipped unreadable record %s/%s: %s", collection, key, e.errors(include_input=False, include_url=False)[:3])
            return None

    def get(self, collection: str, key: str, model: Type[M]) -> Optional[M]:
        row = self._run("SELECT body FROM records WHERE collection=? AND id=?", (collection, key), "one")
        return self._load(collection, key, row[0], model) if row else None

    def all(self, collection: str, model: Type[M], newest_first: bool = False) -> list[M]:
        order = "DESC" if newest_first else "ASC"  # one of two fixed words, never user input
        rows = self._run(f"SELECT id, body FROM records WHERE collection=? ORDER BY seq {order}", (collection,), "all")
        return [m for m in (self._load(collection, r[0], r[1], model) for r in rows) if m is not None]

    def latest(self, collection: str, model: Type[M], limit: int) -> list[M]:
        """The newest `limit` records of a collection, newest first, without reading the rest."""
        rows = self._run("SELECT id, body FROM records WHERE collection=? ORDER BY seq DESC LIMIT ?", (collection, int(limit)), "all")
        return [m for m in (self._load(collection, r[0], r[1], model) for r in rows) if m is not None]

    def page(self, collection: str, model: Type[M], limit: int, before: Optional[str] = None, contains: Optional[str] = None) -> list[M]:
        """Records with the highest keys first (keys that start with a date: newest first), at most `limit`, with a key
        below `before` when given, and whose saved text contains `contains` (any case) when given. Only those are read."""
        sql, args = "SELECT id, body FROM records WHERE collection=?", [collection]
        if before:
            sql += " AND id < ?"
            args.append(before)
        if contains:
            escaped = contains.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            sql += " AND LOWER(body) LIKE ? ESCAPE '\\'"
            args.append(f"%{escaped}%")
        rows = self._run(sql + " ORDER BY id DESC LIMIT ?", (*args, int(limit)), "all")
        return [m for m in (self._load(collection, r[0], r[1], model) for r in rows) if m is not None]

    def keys(self, collection: str) -> list[str]:
        return [row[0] for row in self._run("SELECT id FROM records WHERE collection = ?", (collection,), "all")]

    def count(self, collection: str) -> int:
        return self._run("SELECT COUNT(*) FROM records WHERE collection=?", (collection,), "one")[0]

    def delete(self, collection: str, key: str) -> bool:
        return self._run("DELETE FROM records WHERE collection=? AND id=?", (collection, key)) > 0

    def delete_before(self, collection: str, key: str) -> int:
        """Deletes the records whose key sorts before `key` (keys that start with a date: everything before that day)."""
        return self._run("DELETE FROM records WHERE collection=? AND id < ?", (collection, key))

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

    # ---- changes already made, by the key the sender gave them (kept two days)
    def once_get(self, key: str):
        today = time.strftime("%Y-%m-%d", time.gmtime())
        yesterday = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))
        return self.cache_get(f"once:{today}:{key}") or self.cache_get(f"once:{yesterday}:{key}")

    def once_reserve(self, key: str) -> bool:
        """Claims a change's key before making the change. False when another request already claimed it (made, or being made)."""
        stamp = f"once:{time.strftime('%Y-%m-%d', time.gmtime())}:{key}"
        if self.once_get(key) is not None:
            return False
        return self._run("INSERT INTO cache (key, body) VALUES (?, ?) ON CONFLICT (key) DO NOTHING", (stamp, json.dumps("pending"))) > 0

    def once_release(self, key: str) -> None:
        """The change failed: its key may be used again."""
        self._run("DELETE FROM cache WHERE key = ?", (f"once:{time.strftime('%Y-%m-%d', time.gmtime())}:{key}",))

    def once_put(self, key: str, value) -> None:
        self.cache_put(f"once:{time.strftime('%Y-%m-%d', time.gmtime())}:{key}", value)
        if random.random() < 0.01:
            # the pattern is a parameter: a literal % in the statement is read as a placeholder by the Postgres driver
            self._run("DELETE FROM cache WHERE key LIKE ? AND key < ?", ("once:%", f"once:{time.strftime('%Y-%m-%d', time.gmtime(time.time() - 2 * 86400))}"))

    # ---- request limits, shared by every copy of the server because they live in the database
    def allow(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Counts one request against `key`. Returns (allowed, seconds until the count starts again)."""
        now = int(time.time())
        start = now - now % window_seconds
        row = self._run(
            "INSERT INTO rate_limits (key, window_start, hits) VALUES (?, ?, 1) "
            "ON CONFLICT (key) DO UPDATE SET hits = CASE WHEN rate_limits.window_start = excluded.window_start THEN rate_limits.hits + 1 ELSE 1 END, "
            "window_start = excluded.window_start RETURNING hits", (key, start), "one")
        if random.random() < 0.01:  # now and then, forget addresses not seen for a day
            self._run("DELETE FROM rate_limits WHERE window_start < ?", (now - 86400,))
        return row[0] <= limit, start + window_seconds - now

    def spend(self, key: str, amount: int, limit: int) -> bool:
        """Takes `amount` from a budget of `limit` kept under `key` (e.g. one per month). False, and nothing taken, if that would pass the limit."""
        total = self._run("INSERT INTO budgets (key, used) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET used = budgets.used + excluded.used RETURNING used",
                          (key, amount), "one")[0]
        if total > limit:
            self._run("UPDATE budgets SET used = used - ? WHERE key = ?", (amount, key))
            return False
        return True

    def spent(self, key: str) -> int:
        row = self._run("SELECT used FROM budgets WHERE key = ?", (key,), "one")
        return row[0] if row else 0

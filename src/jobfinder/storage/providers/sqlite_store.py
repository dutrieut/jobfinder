"""SQLite implementation of the StoreClient interface.

Six tables, in a single file (WAL mode, so a reader never blocks the writer)::

    jobs   (uid PRIMARY KEY, data)                          the parsed Job, as JSON
    discoveries (uid PRIMARY KEY -> jobs.uid ON DELETE CASCADE,
            found_at)                                       ISO 8601, UTC
    scores (uid PRIMARY KEY -> jobs.uid ON DELETE CASCADE,  the score of a job
            value, payload)                                 `value` is indexed
    applications (uid PRIMARY KEY -> jobs.uid ON DELETE CASCADE,
            applied_at)                                     ISO 8601, UTC
    likes  (uid PRIMARY KEY -> jobs.uid ON DELETE CASCADE,
            liked_at)                                       ISO 8601, UTC
    expirations (uid PRIMARY KEY -> jobs.uid ON DELETE CASCADE,
            expired_at)                                     ISO 8601, UTC

`value` is kept out of the JSON payload column so that `top_scored` sorts in SQL
without reading any payload. `found_at` is written by `add_jobs` with the job; the
jobs stored before schema version 5 have none. Deleting a job deletes its score,
its marks and its discovery date through the foreign key. Every write runs in one
transaction, so `add_jobs` and `delete_jobs` are atomic for the whole batch.

The standard `sqlite3` module is blocking: every call runs in a thread, one at a
time (a threading lock guards the single connection). The store is therefore
usable from any event loop, and safe for concurrent calls. Several processes
may share the same file; SQLite serialises their writes.
"""

import asyncio
import json
import logging
import sqlite3
import threading
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

from jobfinder.models import Job
from jobfinder.storage.providers.base import StoredJob, StoreError

logger = logging.getLogger(__name__)

_SCHEMA_VERSION = 5
_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    uid  TEXT PRIMARY KEY,
    data TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS discoveries (
    uid      TEXT PRIMARY KEY REFERENCES jobs (uid) ON DELETE CASCADE,
    found_at TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS scores (
    uid     TEXT PRIMARY KEY REFERENCES jobs (uid) ON DELETE CASCADE,
    value   REAL,
    payload TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS applications (
    uid        TEXT PRIMARY KEY REFERENCES jobs (uid) ON DELETE CASCADE,
    applied_at TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS likes (
    uid      TEXT PRIMARY KEY REFERENCES jobs (uid) ON DELETE CASCADE,
    liked_at TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS expirations (
    uid        TEXT PRIMARY KEY REFERENCES jobs (uid) ON DELETE CASCADE,
    expired_at TEXT NOT NULL
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS scores_by_value ON scores (value);
"""
# stays well under the limit of variables of a SQL statement
_CHUNK = 500

# uid, job as JSON, score as JSON, application, like, expiration, discovery dates
_Row = tuple[str, str, str | None, str | None, str | None, str | None, str | None]
_ENTRY = (
    "SELECT j.uid, j.data, s.payload, a.applied_at, l.liked_at, e.expired_at, "
    "d.found_at "
    "FROM jobs j "
    "LEFT JOIN scores s ON s.uid = j.uid "
    "LEFT JOIN applications a ON a.uid = j.uid "
    "LEFT JOIN likes l ON l.uid = j.uid "
    "LEFT JOIN expirations e ON e.uid = j.uid "
    "LEFT JOIN discoveries d ON d.uid = j.uid"
)


def _dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False)


@contextmanager
def _transaction(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _load_job(uid: str, data: str) -> Job:
    try:
        return Job.from_dict(json.loads(data))
    except (ValueError, KeyError, TypeError) as exc:
        raise StoreError(f"cannot load job {uid}") from exc


def _load_entry(row: _Row) -> StoredJob:
    uid, data, payload, applied, liked, expired, found = row
    job = _load_job(uid, data)
    try:
        score = None if payload is None else json.loads(payload)
    except ValueError as exc:
        raise StoreError(f"cannot load score of {uid}") from exc
    try:
        applied_at = None if applied is None else datetime.fromisoformat(applied)
        liked_at = None if liked is None else datetime.fromisoformat(liked)
        expired_at = None if expired is None else datetime.fromisoformat(expired)
        found_at = None if found is None else datetime.fromisoformat(found)
    except ValueError as exc:
        raise StoreError(f"cannot load the dates of {uid}") from exc
    return StoredJob(
        job=job,
        score=score,
        applied_at=applied_at,
        liked_at=liked_at,
        expired_at=expired_at,
        found_at=found_at,
    )


def _load_entries(rows: Sequence[_Row]) -> list[StoredJob]:
    """Entries of the rows; an unreadable one is logged and skipped."""
    entries = []
    for row in rows:
        try:
            entries.append(_load_entry(row))
        except StoreError as exc:
            cause = exc.__cause__ or exc
            logger.warning(
                "skipping corrupted entry %s: %s: %s",
                row[0],
                type(cause).__name__,
                cause,
            )
    return entries


class SqliteStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._conn: sqlite3.Connection | None = None
        # `sqlite3` calls run in worker threads, never two at the same time
        self._lock = threading.Lock()

    def _open(self) -> None:
        with self._lock:
            if self._conn is not None:
                return
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                # isolation_level=None: no implicit transaction, see `_transaction`
                conn = sqlite3.connect(
                    self._path, check_same_thread=False, isolation_level=None
                )
            except (OSError, sqlite3.Error) as exc:
                raise StoreError(f"cannot open {self._path}: {exc}") from exc
            try:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("PRAGMA synchronous = NORMAL")
                conn.execute("PRAGMA foreign_keys = ON")
                conn.execute("PRAGMA busy_timeout = 5000")
                [version] = conn.execute("PRAGMA user_version").fetchone()
                if version > _SCHEMA_VERSION:
                    raise StoreError(
                        f"{self._path} has schema version {version}, "
                        f"this program knows up to {_SCHEMA_VERSION}"
                    )
                conn.executescript(_SCHEMA)
                conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            except sqlite3.Error as exc:
                conn.close()
                raise StoreError(f"cannot open {self._path}: {exc}") from exc
            except StoreError:
                conn.close()
                raise
            self._conn = conn

    def _close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    async def __aenter__(self) -> Self:
        await asyncio.to_thread(self._open)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await asyncio.to_thread(self._close)

    async def _run[T](self, func: Callable[..., T], *args: Any) -> T:
        def locked() -> T:
            with self._lock:
                if self._conn is None:
                    raise StoreError("the store is not open")
                try:
                    return func(self._conn, *args)
                except sqlite3.Error as exc:
                    raise StoreError(f"{self._path}: {exc}") from exc

        return await asyncio.to_thread(locked)

    @staticmethod
    def _add_jobs(conn: sqlite3.Connection, jobs: Sequence[Job]) -> list[Job]:
        unique: dict[str, Job] = {}
        for job in jobs:
            unique.setdefault(job.uid, job)
        new = []
        found_at = datetime.now(UTC).isoformat()  # one instant for the whole batch
        with _transaction(conn):
            for uid, job in unique.items():
                cursor = conn.execute(
                    "INSERT OR IGNORE INTO jobs (uid, data) VALUES (?, ?)",
                    (uid, _dumps(job.to_dict())),
                )
                if cursor.rowcount == 1:
                    conn.execute(
                        "INSERT OR REPLACE INTO discoveries (uid, found_at) "
                        "VALUES (?, ?)",
                        (uid, found_at),
                    )
                    new.append(job)
        return new

    async def add_jobs(self, jobs: Sequence[Job]) -> list[Job]:
        return await self._run(self._add_jobs, jobs)

    @staticmethod
    def _get_job(conn: sqlite3.Connection, uid: str) -> Job | None:
        row = conn.execute("SELECT data FROM jobs WHERE uid = ?", (uid,)).fetchone()
        return None if row is None else _load_job(uid, row[0])

    async def get_job(self, uid: str) -> Job | None:
        return await self._run(self._get_job, uid)

    @staticmethod
    def _list_job_uids(conn: sqlite3.Connection) -> set[str]:
        return {uid for (uid,) in conn.execute("SELECT uid FROM jobs")}

    async def list_job_uids(self) -> set[str]:
        return await self._run(self._list_job_uids)

    @staticmethod
    def _delete_jobs(conn: sqlite3.Connection, uids: Sequence[str]) -> int:
        deleted = 0
        with _transaction(conn):  # the scores go with their job (foreign key)
            for start in range(0, len(uids), _CHUNK):
                chunk = uids[start : start + _CHUNK]
                marks = ",".join("?" * len(chunk))
                cursor = conn.execute(
                    f"DELETE FROM jobs WHERE uid IN ({marks})",  # noqa: S608
                    chunk,
                )
                deleted += cursor.rowcount
        return deleted

    async def delete_jobs(self, uids: Collection[str]) -> int:
        return await self._run(self._delete_jobs, list(set(uids)))

    @staticmethod
    def _put_score(
        conn: sqlite3.Connection, uid: str, payload: str, value: float | None
    ) -> None:
        with _transaction(conn):
            if conn.execute("SELECT 1 FROM jobs WHERE uid = ?", (uid,)).fetchone():
                conn.execute(
                    "INSERT INTO scores (uid, value, payload) VALUES (?, ?, ?) "
                    "ON CONFLICT (uid) DO UPDATE "
                    "SET value = excluded.value, payload = excluded.payload",
                    (uid, value, payload),
                )
            else:
                raise KeyError(uid)

    async def put_score(
        self, uid: str, payload: dict[str, Any], *, value: float | None
    ) -> None:
        """Creates or replaces the job's score. `value` is the 0-100 score (None if
        rejected or not evaluable).
        Raises KeyError if the job does not exist."""
        if value is not None and not 0 <= value <= 100:
            raise ValueError(
                f"value must be a number within 0-100 or None, got {value!r}"
            )
        await self._run(
            self._put_score, uid, _dumps({**payload, "value": value}), value
        )

    @staticmethod
    def _set_applied(
        conn: sqlite3.Connection, uid: str, applied_at: str | None
    ) -> None:
        with _transaction(conn):
            if not conn.execute("SELECT 1 FROM jobs WHERE uid = ?", (uid,)).fetchone():
                raise KeyError(uid)
            if applied_at is None:
                conn.execute("DELETE FROM applications WHERE uid = ?", (uid,))
            else:
                conn.execute(
                    "INSERT INTO applications (uid, applied_at) VALUES (?, ?) "
                    "ON CONFLICT (uid) DO UPDATE SET applied_at = excluded.applied_at",
                    (uid, applied_at),
                )

    async def set_applied(self, uid: str, applied_at: datetime | None) -> None:
        """Records that the user applied to the job at `applied_at`, or clears it
        with None. Raises KeyError if the job does not exist."""
        if applied_at is not None and applied_at.tzinfo is None:
            raise ValueError("applied_at must be timezone-aware")
        stored = None if applied_at is None else applied_at.astimezone(UTC).isoformat()
        await self._run(self._set_applied, uid, stored)

    @staticmethod
    def _set_liked(conn: sqlite3.Connection, uid: str, liked_at: str | None) -> None:
        with _transaction(conn):
            if not conn.execute("SELECT 1 FROM jobs WHERE uid = ?", (uid,)).fetchone():
                raise KeyError(uid)
            if liked_at is None:
                conn.execute("DELETE FROM likes WHERE uid = ?", (uid,))
            else:
                conn.execute(
                    "INSERT INTO likes (uid, liked_at) VALUES (?, ?) "
                    "ON CONFLICT (uid) DO UPDATE SET liked_at = excluded.liked_at",
                    (uid, liked_at),
                )

    async def set_liked(self, uid: str, liked_at: datetime | None) -> None:
        """Records that the user liked the job at `liked_at`, or clears it with
        None. Raises KeyError if the job does not exist."""
        if liked_at is not None and liked_at.tzinfo is None:
            raise ValueError("liked_at must be timezone-aware")
        stored = None if liked_at is None else liked_at.astimezone(UTC).isoformat()
        await self._run(self._set_liked, uid, stored)

    @staticmethod
    def _set_expired(
        conn: sqlite3.Connection, uid: str, expired_at: str | None
    ) -> None:
        with _transaction(conn):
            if not conn.execute("SELECT 1 FROM jobs WHERE uid = ?", (uid,)).fetchone():
                raise KeyError(uid)
            if expired_at is None:
                conn.execute("DELETE FROM expirations WHERE uid = ?", (uid,))
            else:
                conn.execute(
                    "INSERT INTO expirations (uid, expired_at) VALUES (?, ?) "
                    "ON CONFLICT (uid) DO UPDATE SET expired_at = excluded.expired_at",
                    (uid, expired_at),
                )

    async def set_expired(self, uid: str, expired_at: datetime | None) -> None:
        """Records that the job is no longer listed by its ATS since `expired_at`,
        or clears it with None. Raises KeyError if the job does not exist."""
        if expired_at is not None and expired_at.tzinfo is None:
            raise ValueError("expired_at must be timezone-aware")
        stored = None if expired_at is None else expired_at.astimezone(UTC).isoformat()
        await self._run(self._set_expired, uid, stored)

    @staticmethod
    def _list_jobs_with_scores(
        conn: sqlite3.Connection, uid: str | None
    ) -> list[StoredJob]:
        if uid is not None:
            row = conn.execute(f"{_ENTRY} WHERE j.uid = ?", (uid,)).fetchone()
            return [] if row is None else [_load_entry(row)]
        return _load_entries(conn.execute(f"{_ENTRY} ORDER BY j.uid").fetchall())

    async def list_jobs_with_scores(self, uid: str | None = None) -> list[StoredJob]:
        """All jobs with their score, if any, in a single query. With `uid`, at most
        one entry. Empty list if nothing matches. Entries are ordered by uid. An
        unreadable entry is logged and skipped, except when `uid` is given, where
        StoreError is raised."""
        return await self._run(self._list_jobs_with_scores, uid)

    @staticmethod
    def _top_scored(
        conn: sqlite3.Connection, min_value: float, limit: int | None
    ) -> list[StoredJob]:
        rows = conn.execute(
            f"{_ENTRY} WHERE s.value IS NOT NULL AND s.value >= ? "
            "ORDER BY s.value DESC, j.uid ASC LIMIT ?",
            (min_value, -1 if limit is None else limit),
        ).fetchall()
        return _load_entries(rows)

    async def top_scored(
        self, *, min_value: float = 0, limit: int | None = None
    ) -> list[StoredJob]:
        """Scored jobs with value >= min_value, sorted by value in descending order.
        Ties are ordered by uid. Jobs whose score has no value (rejected or not
        evaluable) are excluded. `limit` caps the result (None: no cap).
        Raises ValueError if `limit` is negative."""
        if limit is not None and limit < 0:
            raise ValueError(f"limit must be >= 0 or None, got {limit!r}")
        return await self._run(self._top_scored, min_value, limit)

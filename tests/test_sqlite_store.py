"""What is specific to SqliteStore. The shared behaviour is in test_store.py."""

import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from jobfinder import load_config
from jobfinder.storage import build_store
from jobfinder.storage.providers import SqliteStore
from jobfinder.storage.providers.base import StoreError


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "data" / "jobfinder.db"


@pytest.fixture
def sqlite_store(db_path):
    """An opened store, closed at teardown."""
    store = SqliteStore(db_path)
    run(store.__aenter__())
    yield store
    run(store.__aexit__(None, None, None))


def query(db_path, sql: str, *params):
    """Read the database file directly, with another connection."""
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


# ---------------------------------------------------------------------
# Database file
# ---------------------------------------------------------------------


def test_database_uses_wal_and_a_versioned_schema(sqlite_store, db_path):
    assert query(db_path, "PRAGMA journal_mode") == [("wal",)]
    assert query(db_path, "PRAGMA user_version") == [(5,)]
    tables = query(db_path, "SELECT name FROM sqlite_master WHERE type = 'table'")
    assert {"jobs", "scores"} <= {name for (name,) in tables}


def test_opening_a_database_made_by_a_newer_version_fails(db_path):
    db_path.parent.mkdir(parents=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA user_version = 99")
    conn.close()

    with pytest.raises(StoreError, match="schema version 99"):
        run(SqliteStore(db_path).__aenter__())


def test_opening_a_file_that_is_not_a_database_fails(db_path):
    db_path.parent.mkdir(parents=True)
    db_path.write_bytes(b"this is not a sqlite database" * 100)

    with pytest.raises(StoreError):
        run(SqliteStore(db_path).__aenter__())


def test_opening_twice_keeps_the_same_connection(sqlite_store, make_job):
    run(sqlite_store.add_jobs([make_job()]))

    run(sqlite_store.__aenter__())

    assert run(sqlite_store.list_job_uids()) == {"greenhouse:acme:1"}


def test_using_a_store_that_is_not_open_raises_a_store_error(db_path):
    with pytest.raises(StoreError, match="not open"):
        run(SqliteStore(db_path).list_job_uids())


def test_using_a_closed_store_raises_a_store_error(db_path):
    async def scenario() -> None:
        async with SqliteStore(db_path) as store:
            pass
        await store.list_job_uids()

    with pytest.raises(StoreError, match="not open"):
        run(scenario())


def test_closing_twice_is_harmless(db_path):
    store = SqliteStore(db_path)
    run(store.__aenter__())

    run(store.__aexit__(None, None, None))
    run(store.__aexit__(None, None, None))


def test_two_stores_can_share_the_same_file(db_path, make_job):
    async def scenario() -> set[str]:
        async with SqliteStore(db_path) as writer, SqliteStore(db_path) as reader:
            await writer.add_jobs([make_job(job_id="1")])
            await reader.add_jobs([make_job(job_id="2")])
            return await reader.list_job_uids()

    assert run(scenario()) == {"greenhouse:acme:1", "greenhouse:acme:2"}


# ---------------------------------------------------------------------
# Transactions
# ---------------------------------------------------------------------


def test_add_jobs_is_all_or_nothing(sqlite_store, make_job):
    good = make_job(job_id="1")
    bad = make_job(job_id="2", extra={"x": object()})  # cannot be written as JSON

    with pytest.raises(TypeError):
        run(sqlite_store.add_jobs([good, bad]))

    assert run(sqlite_store.list_job_uids()) == set()


def test_store_still_works_after_a_failed_batch(sqlite_store, make_job):
    with pytest.raises(TypeError):
        run(sqlite_store.add_jobs([make_job(salary=object())]))

    assert [j.uid for j in run(sqlite_store.add_jobs([make_job()]))] == [
        "greenhouse:acme:1"
    ]


def test_unserializable_score_keeps_the_previous_one(sqlite_store, make_job):
    job = make_job()
    run(sqlite_store.add_jobs([job]))
    run(sqlite_store.put_score(job.uid, {"a": 1}, value=40.0))

    with pytest.raises(TypeError):
        run(sqlite_store.put_score(job.uid, {"a": object()}, value=90.0))

    [stored] = run(sqlite_store.list_jobs_with_scores(job.uid))
    assert stored.score == {"a": 1, "value": 40.0}


def test_value_out_of_range_is_refused_and_keeps_the_previous_score(
    sqlite_store, make_job
):
    job = make_job()
    run(sqlite_store.add_jobs([job]))
    run(sqlite_store.put_score(job.uid, {}, value=40.0))

    for value in (-1, 101, float("nan")):
        with pytest.raises(ValueError):
            run(sqlite_store.put_score(job.uid, {}, value=value))

    assert run(sqlite_store.top_scored())[0].score["value"] == 40.0


# ---------------------------------------------------------------------
# Cascade and size
# ---------------------------------------------------------------------


def test_deleting_a_job_deletes_its_score_row(sqlite_store, db_path, make_job):
    job = make_job()
    run(sqlite_store.add_jobs([job]))
    run(sqlite_store.put_score(job.uid, {}, value=10.0))

    run(sqlite_store.delete_jobs([job.uid]))

    assert query(db_path, "SELECT COUNT(*) FROM scores") == [(0,)]


def test_deleting_more_jobs_than_a_statement_can_hold(sqlite_store, make_job):
    jobs = [make_job(job_id=str(i)) for i in range(1200)]
    run(sqlite_store.add_jobs(jobs))

    assert run(sqlite_store.delete_jobs([job.uid for job in jobs])) == 1200
    assert run(sqlite_store.list_job_uids()) == set()


# ---------------------------------------------------------------------
# Identifiers: no restriction, ids are values, not file names
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "job_id", ["a:b", "café", "a b", "..", "a/b", "x.score", "x'; DROP TABLE jobs;--"]
)
def test_any_job_id_makes_a_round_trip(sqlite_store, make_job, job_id):
    job = make_job(job_id=job_id)

    run(sqlite_store.add_jobs([job]))
    run(sqlite_store.put_score(job.uid, {}, value=5.0))

    assert run(sqlite_store.get_job(job.uid)) == job
    assert [s.job for s in run(sqlite_store.top_scored())] == [job]
    assert run(sqlite_store.delete_jobs([job.uid])) == 1


# ---------------------------------------------------------------------
# Corrupted rows
# ---------------------------------------------------------------------


def corrupt(db_path, sql: str, *params) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(sql, params)
    conn.commit()
    conn.close()


def test_corrupted_job_raises_a_store_error_when_asked_by_uid(
    sqlite_store, db_path, make_job
):
    job = make_job()
    run(sqlite_store.add_jobs([job]))
    corrupt(db_path, "UPDATE jobs SET data = '{not json'")

    with pytest.raises(StoreError):
        run(sqlite_store.get_job(job.uid))
    with pytest.raises(StoreError):
        run(sqlite_store.list_jobs_with_scores(job.uid))


def test_corrupted_entries_are_skipped_and_logged_in_listings(
    sqlite_store, db_path, make_job, caplog
):
    bad_job, bad_score, good = (make_job(job_id=i) for i in ("1", "2", "3"))
    run(sqlite_store.add_jobs([bad_job, bad_score, good]))
    for job in (bad_score, good):
        run(sqlite_store.put_score(job.uid, {}, value=10.0))
    corrupt(db_path, "UPDATE jobs SET data = '[]' WHERE uid = ?", bad_job.uid)
    corrupt(db_path, "UPDATE scores SET payload = '{nope' WHERE uid = ?", bad_score.uid)

    listed = run(sqlite_store.list_jobs_with_scores())
    ranked = run(sqlite_store.top_scored())

    assert [s.job.uid for s in listed] == [good.uid]
    assert [s.job.uid for s in ranked] == [good.uid]
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert all("skipping corrupted entry" in r.getMessage() for r in warnings)
    assert all(r.exc_info is None for r in warnings)  # the cause, not a traceback
    assert "TypeError" in caplog.text  # bad_job: its data is a list
    assert "JSONDecodeError" in caplog.text  # bad_score: its payload is not JSON


# ---------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------


def test_build_store_returns_a_sqlite_store(config_file, user_files):
    config = load_config(user_files)

    assert isinstance(build_store(config.storage, user_files.db_path), SqliteStore)


def test_the_sqlite_store_is_built_in_the_user_data_directory(
    config_file, user_data_dir, user_files
):
    store = build_store(load_config(user_files).storage, user_files.db_path)

    assert store._path == user_data_dir / "jobfinder.db"


def test_building_a_sqlite_store_does_not_touch_the_disk(
    config_file, user_data_dir, user_files
):
    build_store(load_config(user_files).storage, user_files.db_path)

    assert not user_data_dir.exists()


def test_a_database_of_the_first_version_gets_the_application_and_like_tables(db_path):
    db_path.parent.mkdir(parents=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(
        "CREATE TABLE jobs (uid TEXT PRIMARY KEY, data TEXT NOT NULL);"
        "CREATE TABLE scores (uid TEXT PRIMARY KEY REFERENCES jobs (uid) "
        "ON DELETE CASCADE, value REAL, payload TEXT NOT NULL);"
        "PRAGMA user_version = 1;"
    )
    conn.close()

    async def reopen():
        async with SqliteStore(db_path) as store:
            return await store.list_jobs_with_scores()

    assert run(reopen()) == []
    assert query(db_path, "PRAGMA user_version") == [(5,)]
    assert query(db_path, "SELECT count(*) FROM applications") == [(0,)]
    assert query(db_path, "SELECT count(*) FROM likes") == [(0,)]
    assert query(db_path, "SELECT count(*) FROM expirations") == [(0,)]
    assert query(db_path, "SELECT count(*) FROM discoveries") == [(0,)]


def test_the_jobs_stored_before_version_5_have_no_found_date(db_path, make_job):
    async def store_then_downgrade():
        async with SqliteStore(db_path) as store:
            await store.add_jobs([make_job(job_id="old")])
        # what a version 4 database looks like: no discovery date
        conn = sqlite3.connect(db_path)
        conn.executescript("DROP TABLE discoveries; PRAGMA user_version = 4;")
        conn.close()

    async def reopen_and_add():
        async with SqliteStore(db_path) as store:
            await store.add_jobs([make_job(job_id="new")])
            return {e.job.job_id: e for e in await store.list_jobs_with_scores()}

    run(store_then_downgrade())
    entries = run(reopen_and_add())

    assert entries["old"].found_at is None
    assert entries["new"].found_at is not None
    assert query(db_path, "PRAGMA user_version") == [(5,)]


def test_deleting_a_job_deletes_its_discovery_row(sqlite_store, db_path, make_job):
    run(sqlite_store.add_jobs([make_job()]))

    run(sqlite_store.delete_jobs(["greenhouse:acme:1"]))

    assert query(db_path, "SELECT count(*) FROM discoveries") == [(0,)]


# ---------------------------------------------------------------------
# set_expired
# ---------------------------------------------------------------------

EXPIRED = datetime(2026, 9, 1, 10, 30, tzinfo=UTC)


@pytest.fixture
def stored_job(sqlite_store, make_job):
    job = make_job()
    run(sqlite_store.add_jobs([job]))
    return job


def expired_of(store, uid: str) -> datetime | None:
    return run(store.list_jobs_with_scores(uid))[0].expired_at


def test_a_job_is_not_expired_by_default(sqlite_store, stored_job):
    assert expired_of(sqlite_store, stored_job.uid) is None


def test_set_expired_is_returned_with_the_job(sqlite_store, stored_job):
    run(sqlite_store.set_expired(stored_job.uid, EXPIRED))

    assert expired_of(sqlite_store, stored_job.uid) == EXPIRED
    assert run(sqlite_store.list_jobs_with_scores())[0].expired_at == EXPIRED


def test_set_expired_keeps_the_instant_whatever_the_timezone(sqlite_store, stored_job):
    paris = datetime(2026, 9, 1, 12, 30, tzinfo=timezone(timedelta(hours=2)))

    run(sqlite_store.set_expired(stored_job.uid, paris))

    assert expired_of(sqlite_store, stored_job.uid) == paris


def test_set_expired_replaces_the_previous_date(sqlite_store, stored_job):
    later = EXPIRED + timedelta(days=1)
    run(sqlite_store.set_expired(stored_job.uid, EXPIRED))

    run(sqlite_store.set_expired(stored_job.uid, later))

    assert expired_of(sqlite_store, stored_job.uid) == later


def test_set_expired_none_clears_the_mark(sqlite_store, stored_job):
    run(sqlite_store.set_expired(stored_job.uid, EXPIRED))

    run(sqlite_store.set_expired(stored_job.uid, None))
    run(sqlite_store.set_expired(stored_job.uid, None))

    assert expired_of(sqlite_store, stored_job.uid) is None


def test_set_expired_unknown_job_raises_key_error(sqlite_store):
    with pytest.raises(KeyError):
        run(sqlite_store.set_expired("greenhouse:acme:404", EXPIRED))


def test_set_expired_needs_a_timezone(sqlite_store, stored_job):
    with pytest.raises(ValueError, match="timezone"):
        run(sqlite_store.set_expired(stored_job.uid, datetime(2026, 9, 1, 10, 30)))
    assert expired_of(sqlite_store, stored_job.uid) is None


def test_deleting_a_job_deletes_its_expiration(sqlite_store, stored_job, db_path):
    run(sqlite_store.set_expired(stored_job.uid, EXPIRED))

    run(sqlite_store.delete_jobs([stored_job.uid]))

    assert query(db_path, "SELECT count(*) FROM expirations") == [(0,)]

import argparse
import asyncio
import sqlite3
from datetime import UTC, datetime

import pytest

from jobfinder import cli, load_companies_config, load_config
from jobfinder.commands import delete_jobs
from jobfinder.commands.context import Context
from jobfinder.errors import JobfinderError
from jobfinder.storage.providers import SqliteStore
from jobfinder.user_files import UserFiles


@pytest.fixture
def store(tmp_path):
    """An opened SQLite store, closed at teardown."""
    opened = SqliteStore(tmp_path / "jobfinder.db")
    asyncio.run(opened.__aenter__())
    yield opened
    asyncio.run(opened.__aexit__(None, None, None))


@pytest.fixture
def filled(store, make_job):
    jobs = [make_job(job_id="1"), make_job(job_id="2", company_slug="globex")]
    asyncio.run(store.add_jobs(jobs))
    asyncio.run(store.put_score(jobs[0].uid, {"criteria": {}}, value=50.0))
    return jobs


def delete(store, *, yes: bool, all: bool = False) -> None:
    user_files = UserFiles.locate()  # the test directories, see conftest
    config, companies_config = (
        load_config(user_files),
        load_companies_config(user_files),
    )
    args = argparse.Namespace(yes=yes, all=all)
    ctx = Context(args, config, companies_config, store, user_files)
    asyncio.run(delete_jobs.run(ctx))


def stored(store) -> set[str]:
    return asyncio.run(store.list_job_uids())


def test_parser_defaults_and_yes():
    parser = cli.build_parser()

    args = parser.parse_args(["delete-jobs"])
    assert (args.yes, args.all) == (False, False)
    args = parser.parse_args(["delete-jobs", "--yes", "--all"])
    assert (args.yes, args.all) == (True, True)


def test_yes_deletes_every_unmarked_job_and_score(store, filled):
    delete(store, yes=True)

    assert stored(store) == set()
    assert asyncio.run(store.list_jobs_with_scores()) == []


def test_confirmation_accepted(store, filled, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "y")

    delete(store, yes=False)

    assert stored(store) == set()


@pytest.mark.parametrize("answer", ["", "n", "no", "anything"])
def test_confirmation_refused_keeps_the_jobs(store, filled, monkeypatch, answer):
    monkeypatch.setattr("builtins.input", lambda _: answer)

    delete(store, yes=False)

    assert stored(store) == {job.uid for job in filled}


def test_without_a_terminal_it_asks_for_yes_instead_of_crashing(
    store, filled, monkeypatch
):
    def no_terminal(_):
        raise EOFError

    monkeypatch.setattr("builtins.input", no_terminal)

    with pytest.raises(JobfinderError, match="--yes"):
        delete(store, yes=False)

    assert stored(store) == {job.uid for job in filled}


def test_empty_store_does_not_ask(store, monkeypatch):
    def fail(_):
        raise AssertionError("must not prompt")

    monkeypatch.setattr("builtins.input", fail)

    delete(store, yes=False)


@pytest.fixture
def marked(store, filled):
    """The two jobs of `filled`: the first liked, the second applied to."""
    now = datetime.now(UTC)
    asyncio.run(store.set_liked(filled[0].uid, now))
    asyncio.run(store.set_applied(filled[1].uid, now))
    return filled


def test_liked_and_applied_jobs_are_kept(store, marked, make_job):
    plain = make_job(job_id="3")
    asyncio.run(store.add_jobs([plain]))

    delete(store, yes=True)

    assert stored(store) == {job.uid for job in marked}
    kept = {s.job.uid: s for s in asyncio.run(store.list_jobs_with_scores())}
    assert kept[marked[0].uid].liked_at and kept[marked[0].uid].score
    assert kept[marked[1].uid].applied_at


def test_all_deletes_marked_jobs_too(store, marked):
    delete(store, yes=True, all=True)

    assert stored(store) == set()


def test_only_marked_jobs_does_not_ask(store, marked, monkeypatch):
    def fail(_):
        raise AssertionError("must not prompt")

    monkeypatch.setattr("builtins.input", fail)

    delete(store, yes=False)

    assert stored(store) == {job.uid for job in marked}


def test_an_unreadable_job_is_deleted_even_without_all(store, filled, tmp_path):
    conn = sqlite3.connect(tmp_path / "jobfinder.db")
    conn.execute("UPDATE jobs SET data = '{not json' WHERE uid = ?", (filled[1].uid,))
    conn.commit()
    conn.close()

    delete(store, yes=True)

    assert stored(store) == set()

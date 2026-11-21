"""Contract tests of the StoreClient interface, run on every backend.

A new backend must pass them: add it to the `backend` fixture params.
"""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from jobfinder import load_config
from jobfinder.models import Job
from jobfinder.storage import build_store
from jobfinder.storage.providers import SqliteStore
from jobfinder.storage.providers.base import StoredJob


@pytest.fixture
def backend():
    """Builds a closed store of one backend, under the given directory."""

    def make(directory: Path):
        return SqliteStore(directory / "jobfinder.db")

    return make


@pytest.fixture
def client(backend, tmp_path):
    """An opened store of each backend, closed at teardown."""
    store = backend(tmp_path / "data")
    run(store.__aenter__())
    yield store
    run(store.__aexit__(None, None, None))


@pytest.fixture
def job(make_job) -> Job:
    return make_job(published_at=datetime(2026, 8, 14, 15, 17, 23, tzinfo=UTC))


_loop = asyncio.new_event_loop()


def run(coro):
    return _loop.run_until_complete(coro)


def add(client, *jobs: Job) -> list[Job]:
    return run(client.add_jobs(list(jobs)))


def undated(entries):
    """The entries (or the entry) without their found_at, the instant they were
    added, which the tests comparing whole entries cannot know."""
    if isinstance(entries, StoredJob):
        return replace(entries, found_at=None)
    return [replace(entry, found_at=None) for entry in entries]


def score_of(client, uid: str) -> dict | None:
    [stored] = run(client.list_jobs_with_scores(uid))
    return stored.score


def score_payload(**extra) -> dict:
    """What callers pass to put_score: no 'value'."""
    return {"criteria": {"role_fit": {"score": 2}}, **extra}


def stored_score(value: float | None = 50.0, **extra) -> dict:
    """What the store keeps on disk and returns: the payload plus its value."""
    return {**score_payload(**extra), "value": value}


# ---------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------


def test_aenter_returns_the_store(backend, tmp_path):
    store = backend(tmp_path / "data")

    assert run(store.__aenter__()) is store
    run(store.__aexit__(None, None, None))


def test_store_can_be_used_as_an_async_context_manager(backend, tmp_path, make_job):
    async def scenario() -> list[Job]:
        async with backend(tmp_path / "data") as store:
            return await store.add_jobs([make_job()])

    assert [j.uid for j in run(scenario())] == ["greenhouse:acme:1"]


def test_missing_directories_are_created_when_opening(backend, tmp_path):
    root = tmp_path / "does" / "not" / "exist"

    async def scenario() -> set[str]:
        async with backend(root) as store:
            return await store.list_job_uids()

    assert run(scenario()) == set()


def test_data_survives_closing_and_reopening(backend, tmp_path, job):
    async def write() -> None:
        async with backend(tmp_path / "data") as store:
            await store.add_jobs([job])
            await store.put_score(job.uid, score_payload(), value=70.0)

    async def read() -> list[StoredJob]:
        async with backend(tmp_path / "data") as store:
            return await store.list_jobs_with_scores()

    run(write())

    assert undated(run(read())) == [StoredJob(job=job, score=stored_score(70.0))]


# ---------------------------------------------------------------------
# add_jobs
# ---------------------------------------------------------------------


def test_add_jobs_returns_the_new_jobs_in_the_order_received(client, make_job):
    jobs = [make_job(job_id=i) for i in ("3", "1", "2")]

    assert add(client, *jobs) == jobs


def test_add_jobs_accepts_an_empty_batch(client):
    assert add(client) == []


def test_add_jobs_skips_jobs_that_are_already_stored(client, make_job):
    add(client, make_job(job_id="1"))

    new = add(client, make_job(job_id="1"), make_job(job_id="2"))

    assert [j.job_id for j in new] == ["2"]


def test_add_jobs_does_not_modify_a_job_that_is_already_stored(client, make_job):
    add(client, make_job(title="Original"))

    new = add(client, make_job(title="Changed"))

    assert new == []
    assert run(client.get_job("greenhouse:acme:1")).title == "Original"


def test_add_jobs_stores_a_job_present_twice_in_the_batch_once(client, make_job):
    new = add(client, make_job(), make_job())

    assert [j.uid for j in new] == ["greenhouse:acme:1"]
    assert run(client.list_job_uids()) == {"greenhouse:acme:1"}


def test_add_jobs_does_not_score_the_jobs(client, job):
    add(client, job)

    assert score_of(client, job.uid) is None


def found_at(client, uid: str) -> datetime | None:
    [stored] = run(client.list_jobs_with_scores(uid))
    return stored.found_at


def test_add_jobs_records_when_a_new_job_was_found(client, job):
    before = datetime.now(UTC)
    add(client, job)
    after = datetime.now(UTC)

    found = found_at(client, job.uid)
    assert found is not None and found.tzinfo is not None
    assert before <= found <= after


def test_the_jobs_of_one_batch_are_found_at_the_same_instant(client, make_job):
    add(client, make_job(job_id="1"), make_job(job_id="2"))

    assert found_at(client, "greenhouse:acme:1") == found_at(
        client, "greenhouse:acme:2"
    )


def test_a_job_already_stored_keeps_when_it_was_found(client, make_job):
    add(client, make_job(job_id="1"))
    first = found_at(client, "greenhouse:acme:1")

    add(client, make_job(job_id="1"), make_job(job_id="2"))

    assert found_at(client, "greenhouse:acme:1") == first
    assert found_at(client, "greenhouse:acme:2") >= first


def test_a_job_added_again_after_its_deletion_is_found_again(client, job):
    add(client, job)
    first = found_at(client, job.uid)
    run(client.delete_jobs([job.uid]))

    add(client, job)

    assert found_at(client, job.uid) >= first


def test_the_found_date_is_listed_with_every_entry(client, make_job):
    add(client, make_job(job_id="1"), make_job(job_id="2"))

    entries = run(client.list_jobs_with_scores())

    assert all(entry.found_at is not None for entry in entries)


def test_same_job_id_for_two_companies_gives_two_jobs(client, make_job):
    add(
        client,
        make_job(company_slug="acme"),
        make_job(company_slug="globex"),
        make_job(ats="lever"),
    )

    assert run(client.list_job_uids()) == {
        "greenhouse:acme:1",
        "greenhouse:globex:1",
        "lever:acme:1",
    }


# ---------------------------------------------------------------------
# get_job
# ---------------------------------------------------------------------


def test_get_job_unknown_uid_returns_none(client):
    assert run(client.get_job("greenhouse:acme:404")) is None


def test_get_job_returns_an_equal_job(client, job):
    add(client, job)

    assert run(client.get_job(job.uid)) == job


def test_job_with_every_field_makes_a_round_trip(client, make_job):
    job = make_job(
        published_at=datetime(2026, 8, 14, 15, 17, 23, tzinfo=UTC),
        updated_at=datetime(2026, 9, 2, 9, 38, 47, tzinfo=UTC),
        salary={"min": 50000, "currency": "EUR", "tags": ["a", "b"]},
        title="Ingénieur logiciel — Zürich 日本語",
        description_md="Line one\nLine two\n\n\"quoted\" 'single'",
    )
    add(client, job)

    assert run(client.get_job(job.uid)) == job


def test_job_without_optional_fields_makes_a_round_trip(client, make_job):
    job = make_job(published_at=None, updated_at=None, salary=None)
    add(client, job)

    stored = run(client.get_job(job.uid))

    assert stored == job
    assert stored.published_at is None
    assert stored.updated_at is None
    assert stored.salary is None


def test_job_with_fields_missing_from_the_ats_makes_a_round_trip(client, make_job):
    # parsers produce None for the fields an ATS does not provide
    job = make_job(title=None, location=None, url=None, description_md=None)
    add(client, job)

    assert run(client.get_job(job.uid)) == job
    assert undated(run(client.list_jobs_with_scores())) == [
        StoredJob(job=job, score=None)
    ]


def test_dates_keep_their_timezone(client, make_job):
    published = datetime(2026, 8, 14, 15, 17, 23, tzinfo=UTC)
    add(client, make_job(published_at=published))

    stored = run(client.get_job("greenhouse:acme:1"))

    assert stored.published_at == published
    assert stored.published_at.utcoffset() is not None


# ---------------------------------------------------------------------
# list_job_uids
# ---------------------------------------------------------------------


def test_list_job_uids_on_an_empty_store_returns_an_empty_set(client):
    assert run(client.list_job_uids()) == set()


def test_list_job_uids_returns_a_set_of_every_uid(client, make_job):
    add(client, make_job(job_id="1"), make_job(job_id="2"), make_job(ats="lever"))

    uids = run(client.list_job_uids())

    assert isinstance(uids, set)
    assert uids == {"greenhouse:acme:1", "greenhouse:acme:2", "lever:acme:1"}


# ---------------------------------------------------------------------
# delete_jobs
# ---------------------------------------------------------------------


@pytest.mark.parametrize("container", [list, set, tuple, frozenset])
def test_delete_jobs_accepts_any_collection(client, make_job, container):
    add(client, make_job(job_id="1"), make_job(job_id="2"))

    deleted = run(client.delete_jobs(container(["greenhouse:acme:1"])))

    assert deleted == 1
    assert run(client.list_job_uids()) == {"greenhouse:acme:2"}


def test_delete_jobs_returns_the_number_of_jobs_deleted(client, make_job):
    add(client, *(make_job(job_id=str(i)) for i in range(4)))

    deleted = run(client.delete_jobs({"greenhouse:acme:0", "greenhouse:acme:3"}))

    assert deleted == 2
    assert run(client.list_job_uids()) == {"greenhouse:acme:1", "greenhouse:acme:2"}


def test_delete_jobs_ignores_unknown_uids(client, make_job):
    add(client, make_job())

    deleted = run(client.delete_jobs(["greenhouse:acme:404", "greenhouse:acme:1"]))

    assert deleted == 1
    assert run(client.list_job_uids()) == set()


def test_delete_jobs_with_no_uid_deletes_nothing(client, make_job):
    add(client, make_job())

    assert run(client.delete_jobs([])) == 0
    assert run(client.list_job_uids()) == {"greenhouse:acme:1"}


def test_delete_jobs_on_an_empty_store_deletes_nothing(client):
    assert run(client.delete_jobs(["greenhouse:acme:1"])) == 0


def test_delete_jobs_also_deletes_their_scores(client, job):
    add(client, job)
    run(client.put_score(job.uid, score_payload(), value=50.0))

    run(client.delete_jobs([job.uid]))

    assert run(client.list_jobs_with_scores()) == []
    assert run(client.top_scored(min_value=0)) == []
    # the score does not come back with the job
    add(client, job)
    assert score_of(client, job.uid) is None


def test_delete_jobs_keeps_the_other_jobs_and_their_scores(client, make_job):
    first, second = make_job(job_id="1"), make_job(job_id="2")
    add(client, first, second)
    run(client.put_score(first.uid, score_payload(), value=10.0))
    run(client.put_score(second.uid, score_payload(), value=20.0))

    run(client.delete_jobs([first.uid]))

    assert undated(run(client.list_jobs_with_scores())) == [
        StoredJob(job=second, score=stored_score(20.0))
    ]


def test_deleted_job_can_be_added_again(client, make_job):
    add(client, make_job(title="Before"))
    run(client.delete_jobs(["greenhouse:acme:1"]))

    new = add(client, make_job(title="After"))

    assert [j.title for j in new] == ["After"]
    assert run(client.get_job("greenhouse:acme:1")).title == "After"


# ---------------------------------------------------------------------
# put_score
# ---------------------------------------------------------------------


def test_put_score_unknown_job_raises_key_error(client):
    with pytest.raises(KeyError):
        run(client.put_score("greenhouse:acme:404", score_payload(), value=1.0))


def test_put_score_unknown_job_stores_nothing(client, job):
    add(client, job)

    with pytest.raises(KeyError):
        run(client.put_score("greenhouse:acme:404", score_payload(), value=1.0))

    assert undated(run(client.list_jobs_with_scores())) == [
        StoredJob(job=job, score=None)
    ]


def test_put_score_payload_is_returned_unchanged(client, job):
    add(client, job)
    score = {
        "value": 66.5,
        "criteria": {"role_fit": {"justification": "Ingénieur – “quoted”", "score": 2}},
        "knockouts": {"deal_breaker": {"justification": "", "triggered": False}},
        "meta": {"config": {"prompt_version": 1}, "model_used": None},
        "list": [1, 2.5, None, True],
    }

    run(client.put_score(job.uid, score, value=66.5))

    assert score_of(client, job.uid) == score


def test_put_score_replaces_the_previous_score(client, job):
    add(client, job)
    run(client.put_score(job.uid, score_payload(version=1), value=10.0))

    run(client.put_score(job.uid, score_payload(version=2), value=90.0))

    assert score_of(client, job.uid) == stored_score(90.0, version=2)
    assert [s.job.uid for s in run(client.top_scored(min_value=50))] == [job.uid]


def test_put_score_with_a_null_value_is_stored(client, job):
    add(client, job)

    run(client.put_score(job.uid, score_payload(), value=None))

    assert score_of(client, job.uid) == stored_score(None)


def test_put_score_does_not_modify_the_job(client, job):
    add(client, job)

    run(client.put_score(job.uid, score_payload(), value=50.0))

    assert run(client.get_job(job.uid)) == job


def test_concurrent_put_scores_are_all_stored(client, make_job):
    jobs = [make_job(job_id=str(i)) for i in range(20)]
    add(client, *jobs)

    async def scenario() -> None:
        await asyncio.gather(
            *(
                client.put_score(j.uid, score_payload(), value=float(i))
                for i, j in enumerate(jobs)
            )
        )

    run(scenario())

    scores = {s.job.uid: s.score for s in run(client.list_jobs_with_scores())}
    assert scores == {j.uid: stored_score(float(i)) for i, j in enumerate(jobs)}


# ---------------------------------------------------------------------
# set_applied
# ---------------------------------------------------------------------

APPLIED = datetime(2026, 9, 1, 10, 30, tzinfo=UTC)


def applied_of(client, uid: str) -> datetime | None:
    [stored] = run(client.list_jobs_with_scores(uid))
    return stored.applied_at


def test_a_job_has_not_been_applied_to_by_default(client, job):
    add(client, job)

    assert applied_of(client, job.uid) is None


def test_set_applied_is_returned_with_the_job(client, job):
    add(client, job)

    run(client.set_applied(job.uid, APPLIED))

    assert applied_of(client, job.uid) == APPLIED
    assert run(client.list_jobs_with_scores())[0].applied_at == APPLIED


def test_set_applied_keeps_the_instant_whatever_the_timezone(client, job):
    add(client, job)
    paris = datetime(2026, 9, 1, 12, 30, tzinfo=timezone(timedelta(hours=2)))

    run(client.set_applied(job.uid, paris))

    assert applied_of(client, job.uid) == paris


def test_set_applied_replaces_the_previous_date(client, job):
    add(client, job)
    run(client.set_applied(job.uid, APPLIED))
    later = APPLIED + timedelta(days=3)

    run(client.set_applied(job.uid, later))

    assert applied_of(client, job.uid) == later


def test_set_applied_none_clears_the_mark(client, job):
    add(client, job)
    run(client.set_applied(job.uid, APPLIED))

    run(client.set_applied(job.uid, None))

    assert applied_of(client, job.uid) is None


def test_clearing_a_mark_that_does_not_exist_is_fine(client, job):
    add(client, job)

    run(client.set_applied(job.uid, None))

    assert applied_of(client, job.uid) is None


def test_set_applied_unknown_job_raises_key_error(client):
    with pytest.raises(KeyError):
        run(client.set_applied("greenhouse:acme:404", APPLIED))
    assert run(client.list_job_uids()) == set()


def test_set_applied_needs_a_timezone(client, job):
    add(client, job)

    with pytest.raises(ValueError, match="timezone"):
        run(client.set_applied(job.uid, datetime(2026, 9, 1, 10, 30)))
    assert applied_of(client, job.uid) is None


def test_set_applied_leaves_the_job_and_its_score_unchanged(client, job):
    add(client, job)
    run(client.put_score(job.uid, score_payload(), value=40.0))

    run(client.set_applied(job.uid, APPLIED))

    assert run(client.get_job(job.uid)) == job
    assert score_of(client, job.uid) == stored_score(40.0)


def test_put_score_leaves_the_application_mark(client, job):
    add(client, job)
    run(client.set_applied(job.uid, APPLIED))

    run(client.put_score(job.uid, score_payload(), value=40.0))

    assert applied_of(client, job.uid) == APPLIED


def test_top_scored_returns_the_application_mark(client, job):
    add(client, job)
    run(client.put_score(job.uid, score_payload(), value=40.0))
    run(client.set_applied(job.uid, APPLIED))

    [best] = run(client.top_scored())

    assert best.applied_at == APPLIED


def test_delete_jobs_also_deletes_the_application_mark(client, job):
    add(client, job)
    run(client.set_applied(job.uid, APPLIED))

    run(client.delete_jobs([job.uid]))
    add(client, job)

    assert applied_of(client, job.uid) is None


def test_an_application_mark_is_not_listed_as_a_job(client, job):
    add(client, job)
    run(client.set_applied(job.uid, APPLIED))

    assert run(client.list_job_uids()) == {job.uid}
    assert len(run(client.list_jobs_with_scores())) == 1


# ---------------------------------------------------------------------
# set_liked
# ---------------------------------------------------------------------

LIKED = datetime(2026, 9, 1, 10, 30, tzinfo=UTC)


def liked_of(client, uid: str) -> datetime | None:
    [stored] = run(client.list_jobs_with_scores(uid))
    return stored.liked_at


def test_a_job_has_not_been_liked_by_default(client, job):
    add(client, job)

    assert liked_of(client, job.uid) is None


def test_set_liked_is_returned_with_the_job(client, job):
    add(client, job)

    run(client.set_liked(job.uid, LIKED))

    assert liked_of(client, job.uid) == LIKED
    assert run(client.list_jobs_with_scores())[0].liked_at == LIKED


def test_set_liked_keeps_the_instant_whatever_the_timezone(client, job):
    add(client, job)
    paris = datetime(2026, 9, 1, 12, 30, tzinfo=timezone(timedelta(hours=2)))

    run(client.set_liked(job.uid, paris))

    assert liked_of(client, job.uid) == paris


def test_set_liked_replaces_the_previous_date(client, job):
    add(client, job)
    run(client.set_liked(job.uid, LIKED))
    later = LIKED + timedelta(days=3)

    run(client.set_liked(job.uid, later))

    assert liked_of(client, job.uid) == later


def test_set_liked_none_clears_the_mark(client, job):
    add(client, job)
    run(client.set_liked(job.uid, LIKED))

    run(client.set_liked(job.uid, None))

    assert liked_of(client, job.uid) is None


def test_clearing_a_like_that_does_not_exist_is_fine(client, job):
    add(client, job)

    run(client.set_liked(job.uid, None))

    assert liked_of(client, job.uid) is None


def test_set_liked_unknown_job_raises_key_error(client):
    with pytest.raises(KeyError):
        run(client.set_liked("greenhouse:acme:404", LIKED))
    assert run(client.list_job_uids()) == set()


def test_set_liked_needs_a_timezone(client, job):
    add(client, job)

    with pytest.raises(ValueError, match="timezone"):
        run(client.set_liked(job.uid, datetime(2026, 9, 1, 10, 30)))
    assert liked_of(client, job.uid) is None


def test_set_liked_leaves_the_job_and_its_score_unchanged(client, job):
    add(client, job)
    run(client.put_score(job.uid, score_payload(), value=40.0))

    run(client.set_liked(job.uid, LIKED))

    assert run(client.get_job(job.uid)) == job
    assert score_of(client, job.uid) == stored_score(40.0)


def test_put_score_leaves_the_like(client, job):
    add(client, job)
    run(client.set_liked(job.uid, LIKED))

    run(client.put_score(job.uid, score_payload(), value=40.0))

    assert liked_of(client, job.uid) == LIKED


def test_top_scored_returns_the_like(client, job):
    add(client, job)
    run(client.put_score(job.uid, score_payload(), value=40.0))
    run(client.set_liked(job.uid, LIKED))

    [best] = run(client.top_scored())

    assert best.liked_at == LIKED


def test_delete_jobs_also_deletes_the_like(client, job):
    add(client, job)
    run(client.set_liked(job.uid, LIKED))

    run(client.delete_jobs([job.uid]))
    add(client, job)

    assert liked_of(client, job.uid) is None


def test_a_like_is_not_listed_as_a_job(client, job):
    add(client, job)
    run(client.set_liked(job.uid, LIKED))

    assert run(client.list_job_uids()) == {job.uid}
    assert len(run(client.list_jobs_with_scores())) == 1


def test_liking_and_applying_are_independent(client, job):
    add(client, job)
    run(client.set_applied(job.uid, APPLIED))

    run(client.set_liked(job.uid, LIKED))
    run(client.set_applied(job.uid, None))

    [stored] = run(client.list_jobs_with_scores(job.uid))
    assert (stored.liked_at, stored.applied_at) == (LIKED, None)


# ---------------------------------------------------------------------
# list_jobs_with_scores
# ---------------------------------------------------------------------


def test_list_jobs_with_scores_on_an_empty_store_returns_an_empty_list(client):
    assert run(client.list_jobs_with_scores()) == []


def test_list_jobs_with_scores_returns_scored_and_unscored_jobs(client, make_job):
    scored, unscored = make_job(job_id="1"), make_job(job_id="2")
    add(client, scored, unscored)
    run(client.put_score(scored.uid, score_payload(), value=40.0))

    stored = sorted(
        undated(run(client.list_jobs_with_scores())), key=lambda s: s.job.job_id
    )

    assert stored == [
        StoredJob(job=scored, score=stored_score(40.0)),
        StoredJob(job=unscored, score=None),
    ]


def test_list_jobs_with_scores_for_a_uid_returns_only_that_job(client, make_job):
    first, second = make_job(job_id="1"), make_job(job_id="2")
    add(client, first, second)
    run(client.put_score(second.uid, score_payload(), value=40.0))

    assert undated(run(client.list_jobs_with_scores(second.uid))) == [
        StoredJob(job=second, score=stored_score(40.0))
    ]
    assert undated(run(client.list_jobs_with_scores(first.uid))) == [
        StoredJob(job=first, score=None)
    ]


def test_list_jobs_with_scores_for_an_unknown_uid_returns_an_empty_list(client, job):
    add(client, job)

    assert run(client.list_jobs_with_scores("greenhouse:acme:404")) == []


def test_stored_job_is_immutable():
    stored = StoredJob(job=None, score=None)

    with pytest.raises(AttributeError):
        stored.score = {}


# ---------------------------------------------------------------------
# top_scored
# ---------------------------------------------------------------------


@pytest.fixture
def ranked(client, make_job) -> dict[str, Job]:
    """Jobs scored 90, 50, 0 and None, and an unscored job."""
    values = {"a": 90.0, "b": 50.0, "c": 0.0, "d": None}
    jobs = {name: make_job(job_id=name) for name in [*values, "e"]}
    add(client, *jobs.values())
    for name, value in values.items():
        run(client.put_score(jobs[name].uid, score_payload(), value=value))
    return jobs


def ranked_ids(client, **kwargs) -> list[str]:
    return [s.job.job_id for s in run(client.top_scored(**kwargs))]


def test_top_scored_sorts_by_decreasing_value(client, ranked):
    assert ranked_ids(client) == ["a", "b", "c"]


def test_top_scored_excludes_unscored_jobs_and_null_values(client, ranked):
    assert {"d", "e"}.isdisjoint(ranked_ids(client, min_value=0))


def test_top_scored_min_value_is_inclusive(client, ranked):
    assert ranked_ids(client, min_value=50) == ["a", "b"]
    assert ranked_ids(client, min_value=50.1) == ["a"]


def test_top_scored_default_min_value_keeps_a_score_of_zero(client, ranked):
    assert "c" in ranked_ids(client)


def test_top_scored_limit(client, ranked):
    assert ranked_ids(client, limit=2) == ["a", "b"]
    assert ranked_ids(client, limit=1) == ["a"]


def test_top_scored_limit_larger_than_the_result(client, ranked):
    assert ranked_ids(client, limit=10) == ["a", "b", "c"]


def test_top_scored_returns_the_job_and_the_score(client, ranked):
    [best] = run(client.top_scored(min_value=90))

    assert undated(best) == StoredJob(job=ranked["a"], score=stored_score(90.0))


def test_top_scored_nothing_above_min_value(client, ranked):
    assert run(client.top_scored(min_value=100)) == []


def test_top_scored_on_an_empty_store(client):
    assert run(client.top_scored()) == []


def test_top_scored_min_value_and_limit_together(client, ranked):
    assert ranked_ids(client, min_value=50, limit=1) == ["a"]


# ---------------------------------------------------------------------
# Identifiers
# ---------------------------------------------------------------------


VALID_AWKWARD_IDS = ["a_b", "1_scored", "1.json", "UPPER"]


@pytest.mark.parametrize("job_id", VALID_AWKWARD_IDS)
def test_awkward_job_ids_make_a_round_trip(client, make_job, job_id):
    job = make_job(job_id=job_id)
    add(client, job)
    run(client.put_score(job.uid, score_payload(), value=30.0))

    assert run(client.get_job(job.uid)) == job
    assert job.uid in run(client.list_job_uids())
    assert undated(run(client.list_jobs_with_scores())) == [
        StoredJob(job=job, score=stored_score(30.0))
    ]
    assert [s.job.uid for s in run(client.top_scored())] == [job.uid]
    assert run(client.delete_jobs([job.uid])) == 1
    assert run(client.list_job_uids()) == set()


def test_deleting_a_job_does_not_delete_a_job_whose_id_starts_the_same(
    client, make_job
):
    short, long = make_job(job_id="1"), make_job(job_id="1_2")
    add(client, short, long)
    run(client.put_score(short.uid, score_payload(), value=10.0))
    run(client.put_score(long.uid, score_payload(), value=20.0))

    assert run(client.delete_jobs([short.uid])) == 1

    assert undated(run(client.list_jobs_with_scores())) == [
        StoredJob(job=long, score=stored_score(20.0))
    ]


def test_job_ids_that_look_like_a_score_are_listed_as_jobs(client, make_job):
    plain, lookalike = make_job(job_id="1"), make_job(job_id="1_scored")
    add(client, plain, lookalike)
    run(client.put_score(plain.uid, score_payload(), value=10.0))

    stored = sorted(
        undated(run(client.list_jobs_with_scores())), key=lambda s: s.job.job_id
    )

    assert stored == [
        StoredJob(job=plain, score=stored_score(10.0)),
        StoredJob(job=lookalike, score=None),
    ]
    assert run(client.list_job_uids()) == {plain.uid, lookalike.uid}


# ---------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------


def test_build_store_rejects_unsupported_type(config_file, user_files):
    storage = load_config(user_files).storage.model_copy(
        update={"storage_type": "postgresql"}
    )

    with pytest.raises(ValueError, match="Unsupported storage type"):
        build_store(storage, user_files.db_path)

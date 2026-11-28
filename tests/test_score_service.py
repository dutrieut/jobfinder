import asyncio
from datetime import UTC, datetime

import pytest
import yaml
from fakes import CRITERIA, KNOCKOUTS, FakeClient, answer_text

from jobfinder import LLMServiceConfig
from jobfinder.scoring import ScoreReport, ScoreService
from jobfinder.scoring.llm_answer import load_answer
from jobfinder.scoring.recorder import AGENT_MODEL, ScoreRecorder
from jobfinder.scoring.rubric import load_rubric
from jobfinder.storage.providers import SqliteStore


@pytest.fixture
def client():
    return FakeClient()


@pytest.fixture
def stored_job(store, make_job):
    job = make_job(published_at=datetime(2026, 8, 14, tzinfo=UTC))
    asyncio.run(store.add_jobs([job]))
    return job


@pytest.fixture
def build_service(store, user_files, rubric_path, profile_path, client):
    """A scoring service reading the user's rubric and profile at each build."""

    def _build(**overrides) -> ScoreService:
        kwargs = {
            "config": LLMServiceConfig(max_async_requests=2),
            "client": client,
            "store": store,
            "rubric": load_rubric(user_files),
            "user_profile": user_files.read_profile(),
        }
        return ScoreService(**{**kwargs, **overrides})

    return _build


def score(service: ScoreService, uid: str | None = None) -> ScoreReport:
    return asyncio.run(service.score(uid))


def scored(store, uid: str) -> dict | None:
    """Payload of the score of a stored job, None if it is not scored."""
    [stored] = asyncio.run(store.list_jobs_with_scores(uid))
    return stored.score


# ---------------------------------------------------------------------
# Score computation
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("scores", "expected"),
    [
        pytest.param({}, 100, id="all-top-scores"),
        pytest.param(dict.fromkeys(CRITERIA, 0), 0, id="all-zero"),
        pytest.param(
            {
                "role_fit": 3,
                "skills_match": 0,
                "seniority_fit": 3,
                "work_conditions": 0,
                "compensation": 3,
            },
            100 * (9 + 0 + 6 + 0 + 3) / (3 * 11),
            id="weighted",
        ),
        pytest.param(
            {"seniority_fit": None, "work_conditions": None, "compensation": None},
            100,
            id="null-criteria-are-ignored",
        ),
        pytest.param(
            {
                "role_fit": 2,
                "skills_match": 3,
                "seniority_fit": None,
                "work_conditions": None,
                "compensation": None,
            },
            100 * (2 * 3 + 3 * 3) / (3 * 6),
            id="null-criteria-do-not-count-in-the-weights",
        ),
        pytest.param(dict.fromkeys(CRITERIA), None, id="all-null"),
    ],
)
def test_score_value_is_computed_from_the_weights(
    store, client, build_service, stored_job, scores, expected
):
    client.text = answer_text(scores)

    score(build_service())

    assert scored(store, stored_job.uid)["value"] == pytest.approx(expected)


@pytest.mark.parametrize("triggered", KNOCKOUTS)
def test_triggered_knockout_gives_a_null_score(
    store, client, build_service, stored_job, triggered
):
    client.text = answer_text(triggered=[triggered])

    score(build_service())

    assert scored(store, stored_job.uid)["value"] is None


# ---------------------------------------------------------------------
# Stored payload
# ---------------------------------------------------------------------


def test_scored_payload_keeps_the_answer_and_the_metadata(
    store, client, build_service, stored_job
):
    score(build_service())

    payload = scored(store, stored_job.uid)
    assert payload["criteria"]["role_fit"] == {"justification": "because", "score": 3}
    assert payload["knockouts"]["deal_breaker"]["triggered"] is False
    assert payload["meta"]["config"]["model_requested"] == "fake/model"
    assert payload["meta"]["config"]["prompt_version"] == 1
    assert payload["meta"]["config"]["offer_hash"] == stored_job.content_hash()
    assert payload["meta"]["model_used"] == "fake/model"


def test_model_used_is_the_one_reported_by_the_provider(
    store, client, build_service, stored_job
):
    client.used_model = "router/picked-model"

    score(build_service())

    meta = scored(store, stored_job.uid)["meta"]
    assert meta["model_used"] == "router/picked-model"
    assert meta["config"]["model_requested"] == "fake/model"


def test_the_message_sent_to_the_llm_describes_the_job_and_the_profile(
    client, build_service, stored_job
):
    score(build_service())

    [message] = client.messages
    assert "- Python, Go" in message.system
    assert stored_job.title in message.user


def test_score_all_jobs_when_no_uid_is_given(store, client, build_service, make_job):
    jobs = [
        make_job(job_id=str(i), published_at=datetime(2026, 8, 14, tzinfo=UTC))
        for i in range(3)
    ]
    asyncio.run(store.add_jobs(jobs))

    score(build_service())

    assert len(client.messages) == 3
    assert all(scored(store, job.uid) is not None for job in jobs)


def test_score_only_the_given_uid(store, client, build_service, make_job):
    jobs = [
        make_job(job_id=str(i), published_at=datetime(2026, 8, 14, tzinfo=UTC))
        for i in range(2)
    ]
    asyncio.run(store.add_jobs(jobs))

    score(build_service(), jobs[0].uid)

    assert scored(store, jobs[0].uid) is not None
    assert scored(store, jobs[1].uid) is None


def test_score_unknown_uid_raises_value_error(build_service):
    with pytest.raises(ValueError, match="greenhouse:acme:404"):
        score(build_service(), "greenhouse:acme:404")


def test_score_empty_storage_does_not_call_the_llm(client, build_service):
    score(build_service())

    assert client.messages == []


# ---------------------------------------------------------------------
# Failures
# ---------------------------------------------------------------------


def test_llm_failure_is_skipped_and_nothing_is_stored(
    store, client, build_service, stored_job
):
    client.error = RuntimeError("provider down")

    score(build_service())

    assert scored(store, stored_job.uid) is None


def test_invalid_llm_answer_is_logged_and_not_stored(
    store, client, build_service, stored_job, caplog
):
    client.text = "I cannot answer that"

    score(build_service(store=store))  # the run goes on: no exception

    [entry] = asyncio.run(store.list_jobs_with_scores(stored_job.uid))
    assert entry.score is None
    assert "unusable LLM answer" in caplog.text


# ---------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------


def test_the_report_counts_the_jobs_scored(store, build_service, make_job):
    jobs = [
        make_job(job_id=str(i), published_at=datetime(2026, 8, 14, tzinfo=UTC))
        for i in range(2)
    ]
    asyncio.run(store.add_jobs(jobs))

    report = score(build_service())

    assert report == ScoreReport(to_score=2, up_to_date=0, scored=2)
    assert report.not_scored == 0


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param({"error": RuntimeError("401 Unauthorized")}, id="llm-failure"),
        pytest.param({"text": "I cannot answer that"}, id="unusable-answer"),
    ],
)
def test_the_report_counts_the_jobs_not_scored(
    client, build_service, stored_job, failure
):
    for name, value in failure.items():
        setattr(client, name, value)

    report = score(build_service())

    assert report == ScoreReport(to_score=1, up_to_date=0, scored=0)
    assert report.not_scored == 1
    assert report.summary() == "0 scored, 1 not scored, 0 already up to date"


def test_the_report_counts_the_jobs_already_up_to_date(build_service, stored_job):
    score(build_service())

    report = score(build_service())

    assert report == ScoreReport(to_score=0, up_to_date=1, scored=0)


def test_the_summary_is_logged(build_service, stored_job, caplog):
    caplog.set_level("INFO")

    score(build_service())

    assert "Summary: 1 scored, 0 not scored, 0 already up to date" in caplog.text


# ---------------------------------------------------------------------
# Caching
# ---------------------------------------------------------------------


def test_unchanged_job_is_not_scored_twice(client, build_service, stored_job):
    score(build_service())
    score(build_service())

    assert len(client.messages) == 1


def test_score_computed_on_another_version_of_the_job_is_scored_again(
    store, client, build_service, stored_job
):
    score(build_service())
    # A stored job is never updated: simulate a score computed on older content
    stale = scored(store, stored_job.uid)
    stale["meta"]["config"]["offer_hash"] = "hash-of-an-older-version"
    asyncio.run(store.put_score(stored_job.uid, stale, value=stale["value"]))

    score(build_service())

    assert len(client.messages) == 2
    assert (
        scored(store, stored_job.uid)["meta"]["config"]["offer_hash"]
        == stored_job.content_hash()
    )


def record_agent_score(store, user_files, job) -> None:
    """Store a score the way an agent gives one through the MCP server."""
    recorder = ScoreRecorder(store, load_rubric(user_files), user_files.read_profile())
    meta = recorder.new_meta(job, AGENT_MODEL)
    asyncio.run(recorder.record(job, load_answer(answer_text()), meta))


def test_a_score_of_the_agent_is_kept_whatever_the_model(
    store, client, build_service, user_files, stored_job
):
    record_agent_score(store, user_files, stored_job)

    score(build_service())

    assert client.messages == []
    assert scored(store, stored_job.uid)["meta"]["config"]["model_requested"] == (
        AGENT_MODEL
    )


def test_a_score_of_the_agent_on_another_profile_is_scored_again(
    store, client, build_service, user_files, profile_path, stored_job
):
    record_agent_score(store, user_files, stored_job)
    profile_path.write_text("# Someone else", encoding="utf-8")

    score(build_service())

    assert len(client.messages) == 1


def test_changed_model_is_scored_again(client, build_service, stored_job):
    score(build_service())
    other = FakeClient(model="other/model")

    score(build_service(client=other))

    assert len(client.messages) == 1
    assert len(other.messages) == 1


def test_changed_profile_is_scored_again(
    client, build_service, stored_job, profile_path
):
    score(build_service())
    profile_path.write_text("# Another candidate", encoding="utf-8")

    score(build_service())

    assert len(client.messages) == 2


def test_changed_rubric_version_is_scored_again(
    client, build_service, stored_job, rubric_path
):
    score(build_service())
    data = yaml.safe_load(rubric_path.read_text(encoding="utf-8"))
    data["version"] += 1
    rubric_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    score(build_service())

    assert len(client.messages) == 2


# ---------------------------------------------------------------------
# Use of the store
# ---------------------------------------------------------------------


def test_jobs_and_scores_are_read_with_a_single_query(
    store, recording_store, build_service, make_job
):
    jobs = [
        make_job(job_id=str(i), published_at=datetime(2026, 8, 14, tzinfo=UTC))
        for i in range(3)
    ]
    asyncio.run(store.add_jobs(jobs))

    score(build_service(store=recording_store))

    assert len(recording_store.calls_to("list_jobs_with_scores")) == 1
    assert "get_job" not in recording_store.names()


def test_each_score_is_put_with_its_value(
    store, recording_store, client, build_service, stored_job
):
    client.text = answer_text({"role_fit": 1})

    score(build_service(store=recording_store))

    [(args, kwargs)] = recording_store.calls_to("put_score")
    uid = args[0] if args else kwargs["uid"]
    payload = args[1] if len(args) > 1 else kwargs["payload"]
    assert uid == stored_job.uid
    assert isinstance(payload, dict)
    assert "value" not in payload  # passed separately, never inside the payload
    assert isinstance(kwargs["value"], float) and 0 <= kwargs["value"] <= 100


def test_nothing_is_put_when_the_score_is_up_to_date(
    recording_store, build_service, stored_job
):
    score(build_service(store=recording_store))
    score(build_service(store=recording_store))

    assert len(recording_store.calls_to("put_score")) == 1


def test_nothing_is_put_when_the_llm_fails(
    recording_store, client, build_service, stored_job
):
    client.error = RuntimeError("provider down")

    score(build_service(store=recording_store))

    assert "put_score" not in recording_store.names()


def test_expired_jobs_are_not_scored_unless_asked_for(
    tmp_path, client, user_files, profile_path, make_job
):
    sqlite = SqliteStore(tmp_path / "jobfinder.db")
    asyncio.run(sqlite.__aenter__())
    try:
        jobs = [make_job(job_id=str(i)) for i in range(2)]
        asyncio.run(sqlite.add_jobs(jobs))
        asyncio.run(sqlite.set_expired(jobs[1].uid, datetime(2026, 9, 1, tzinfo=UTC)))
        service = ScoreService(
            config=LLMServiceConfig(max_async_requests=2),
            client=client,
            store=sqlite,
            rubric=load_rubric(user_files),
            user_profile=user_files.read_profile(),
        )

        score(service)
        assert scored(sqlite, jobs[0].uid) is not None
        assert scored(sqlite, jobs[1].uid) is None

        score(service, jobs[1].uid)
        assert scored(sqlite, jobs[1].uid) is not None
    finally:
        asyncio.run(sqlite.__aexit__(None, None, None))


def test_progress_is_reported_from_zero_to_the_number_of_jobs(
    store, build_service, make_job
):
    jobs = [
        make_job(job_id=str(i), published_at=datetime(2026, 8, 14, tzinfo=UTC))
        for i in range(3)
    ]
    asyncio.run(store.add_jobs(jobs))
    seen = []

    asyncio.run(build_service().score(on_progress=lambda *args: seen.append(args)))

    assert seen == [(0, 3), (1, 3), (2, 3), (3, 3)]


def test_a_job_the_llm_failed_on_still_counts_as_handled(
    store, client, build_service, stored_job
):
    client.error = RuntimeError("boom")
    seen = []

    asyncio.run(build_service().score(on_progress=lambda *args: seen.append(args)))

    assert seen[-1] == (1, 1)
    assert scored(store, stored_job.uid) is None

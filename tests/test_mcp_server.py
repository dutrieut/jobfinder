import asyncio
import re
from datetime import UTC, datetime
from importlib.resources import files

import pytest
from fakes import CRITERIA, FakeClient, answer, cv_document, cv_source
from mcp import Client
from mcp.client import advertise
from mcp.server.apps import APP_MIME_TYPE, EXTENSION_ID
from pypdf import PdfReader

from jobfinder import LLMServiceConfig
from jobfinder.cli import build_parser
from jobfinder.commands import mcp as mcp_command
from jobfinder.config import build_companies_config, build_config
from jobfinder.cv.pdf import BrowserError
from jobfinder.cv.source import build_cv_source
from jobfinder.mcp import build_server
from jobfinder.scoring import ScoreService
from jobfinder.scoring.message_builder import rubric_text
from jobfinder.scoring.rubric import load_rubric
from jobfinder.storage import StoreError
from jobfinder.storage.providers import SqliteStore

chromium = pytest.mark.chromium

LIKED_AT = datetime(2026, 9, 3, tzinfo=UTC)
# the page of the jobs view: the tests never read the one shipped in the package
JOBS_VIEW = "<!doctype html><title>Jobs</title><p>a jobs view</p>"
SCORE = {
    "criteria": {"role_fit": {"justification": "backend role", "score": 4}},
    "knockouts": {},
    # scored through a router, which picked the model that answered
    "meta": {
        "config": {"model_requested": "openrouter/auto"},
        "model_used": "test/model",
    },
}


@pytest.fixture
def mcp_store(tmp_path, make_job):
    """Three jobs: a Python one at A-TEK scored 80 and liked, a Go one at Adyen
    scored 40, an unscored Rust one at Adyen. All found at the same instant."""
    store = SqliteStore(tmp_path / "jobfinder.db")
    asyncio.run(store.__aenter__())
    jobs = [
        make_job(
            job_id="1",
            company="A-TEK",
            company_slug="atek",
            title="Python Developer",
            description_md="Build our **Django** backend. Remote friendly.",
            extra={"workplaceType": "remote"},
        ),
        make_job(
            job_id="2",
            company="Adyen",
            company_slug="adyen",
            title="Go Engineer",
            location="Amsterdam",
            description_md="Payments in Go, some Python tooling.",
        ),
        make_job(
            job_id="3",
            company="Adyen",
            company_slug="adyen",
            title="Rust Engineer",
            description_md="Systems work.",
        ),
    ]
    asyncio.run(store.add_jobs(jobs))
    asyncio.run(store.put_score(jobs[0].uid, SCORE, value=80.0))
    asyncio.run(store.put_score(jobs[1].uid, SCORE, value=40.0))
    asyncio.run(store.set_liked(jobs[0].uid, LIKED_AT))
    yield store
    asyncio.run(store.__aexit__(None, None, None))


def server_on(store, user_files, cv_config=None):
    """The server on `store`; the CV format of the built-in config by default."""
    cv_config = cv_config or build_config().cv
    return build_server(
        store, build_companies_config(), user_files, cv_config, JOBS_VIEW
    )


def call(store, user_files, tool, arguments=None, cv_config=None, extensions=None):
    """Call a tool of a server on `store`, through an in-memory client (which
    advertises the given extensions)."""

    async def main():
        server = server_on(store, user_files, cv_config)
        async with Client(server, extensions=extensions) as client:
            return await client.call_tool(tool, arguments or {})

    return asyncio.run(main())


def result(store, user_files, tool, arguments=None, cv_config=None, extensions=None):
    """The structured result of a call that must succeed."""
    answer = call(store, user_files, tool, arguments, cv_config, extensions)
    assert not answer.is_error, answer.content
    return answer.structured_content


def error(store, user_files, tool, arguments=None, cv_config=None) -> str:
    """The message of a call that must fail."""
    answer = call(store, user_files, tool, arguments, cv_config)
    assert answer.is_error
    return answer.content[0].text


def uids(page) -> list[str]:
    return [job["uid"] for job in page["jobs"]]


PYTHON = "greenhouse:atek:1"
GO = "greenhouse:adyen:2"
RUST = "greenhouse:adyen:3"


# ---------------------------------------------------------------------
# the tools
# ---------------------------------------------------------------------
READING = {
    "list_jobs",
    "show_jobs",
    "get_job",
    "get_profile",
    "get_rubric",
    "get_cv",
    "list_companies",
}
MARKING = {"set_liked", "set_applied"}


def listed_tools(store, user_files):
    async def main():
        server = server_on(store, user_files)
        async with Client(server) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}

    return asyncio.run(main())


def test_the_tools(mcp_store, user_files):
    assert set(listed_tools(mcp_store, user_files)) == READING | MARKING | {
        "score_job",
        "write_cv",
    }


def test_writing_a_cv_replaces_the_previous_one(mcp_store, user_files):
    annotations = listed_tools(mcp_store, user_files)["write_cv"].annotations

    assert annotations.read_only_hint is False
    assert annotations.destructive_hint is True
    assert annotations.idempotent_hint is True


def test_scoring_replaces_the_previous_score(mcp_store, user_files):
    annotations = listed_tools(mcp_store, user_files)["score_job"].annotations

    assert annotations.read_only_hint is False
    assert annotations.destructive_hint is True
    assert annotations.idempotent_hint is True


def test_the_reading_tools_are_read_only(mcp_store, user_files):
    tools = listed_tools(mcp_store, user_files)

    for name in READING:
        annotations = tools[name].annotations
        assert annotations.read_only_hint is True
        assert annotations.destructive_hint is False
        assert annotations.idempotent_hint is True


def test_every_tool_sets_the_four_hints(mcp_store, user_files):
    for tool in listed_tools(mcp_store, user_files).values():
        annotations = tool.annotations
        assert isinstance(annotations.read_only_hint, bool), tool.name
        assert isinstance(annotations.destructive_hint, bool), tool.name
        assert isinstance(annotations.idempotent_hint, bool), tool.name
        assert isinstance(annotations.open_world_hint, bool), tool.name


def test_the_marking_tools_write_but_destroy_nothing(mcp_store, user_files):
    tools = listed_tools(mcp_store, user_files)

    for name in MARKING:
        annotations = tools[name].annotations
        assert annotations.read_only_hint is False
        assert annotations.destructive_hint is False
        assert annotations.idempotent_hint is True


class FailingStore:
    """A store whose every call fails the way a broken database does."""

    def __getattr__(self, name):
        async def fail(*args, **kwargs):
            raise StoreError("database is locked")

        return fail


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("list_jobs", {}),
        ("get_job", {"uid": PYTHON}),
        ("set_liked", {"uid": PYTHON, "liked": True}),
        ("set_applied", {"uid": PYTHON, "applied": True}),
        ("score_job", {"uid": PYTHON, "answer": answer()}),
    ],
)
def test_a_storage_error_comes_back_as_its_report(user_files, tool, arguments):
    # the SDK puts "Error executing tool <name>: " before it
    assert error(FailingStore(), user_files, tool, arguments).endswith(
        ": Storage error: database is locked"
    )


# ---------------------------------------------------------------------
# list_jobs
# ---------------------------------------------------------------------
def test_list_jobs_gives_every_job_best_score_first(mcp_store, user_files):
    page = result(mcp_store, user_files, "list_jobs")

    assert uids(page) == [PYTHON, GO, RUST]
    assert page["total"] == 3
    assert page["offset"] == 0


def test_a_listed_job_is_short_with_its_marks_and_score(mcp_store, user_files):
    first, _, unscored = result(mcp_store, user_files, "list_jobs")["jobs"]

    assert first["title"] == "Python Developer"
    assert first["company"] == "A-TEK"
    assert first["score"] == 80.0
    assert first["scored"] is True
    assert first["liked"] is True
    assert first["applied"] is False
    assert first["expired"] is False
    assert first["found_at"] is not None
    assert "description_md" not in first
    assert "extra" not in first
    assert unscored["scored"] is False
    assert unscored["score"] is None


def test_list_jobs_gives_one_page_and_the_total(mcp_store, user_files):
    page = result(mcp_store, user_files, "list_jobs", {"limit": 1, "offset": 1})

    assert uids(page) == [GO]
    assert page["total"] == 3
    assert page["offset"] == 1


def test_a_page_after_the_last_job_is_empty(mcp_store, user_files):
    page = result(mcp_store, user_files, "list_jobs", {"offset": 10})

    assert page["jobs"] == []
    assert page["total"] == 3


def test_the_words_are_searched_in_the_description(mcp_store, user_files):
    page = result(mcp_store, user_files, "list_jobs", {"text": ["python"]})

    assert uids(page) == [PYTHON, GO]
    assert page["total"] == 2


def test_with_all_every_word_must_appear(mcp_store, user_files):
    page = result(
        mcp_store,
        user_files,
        "list_jobs",
        {"text": ["python", "payments"], "text_mode": "all"},
    )

    assert uids(page) == [GO]


def test_the_excerpt_shows_the_word_in_the_description(mcp_store, user_files):
    jobs = result(mcp_store, user_files, "list_jobs", {"text": ["django"]})["jobs"]

    assert jobs[0]["excerpt"] == "Build our **Django** backend. Remote friendly."


def test_no_excerpt_without_words(mcp_store, user_files):
    jobs = result(mcp_store, user_files, "list_jobs")["jobs"]

    assert all(job["excerpt"] is None for job in jobs)


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"liked": True}, [PYTHON]),
        ({"scored": False}, [RUST]),
        ({"min_score": 50}, [PYTHON]),
        ({"company": "adyen"}, [GO, RUST]),
        ({"tags": ["fintech"]}, [GO, RUST]),
        ({"ats": "lever"}, []),
        ({"company": "adyen", "scored": True}, [GO]),
    ],
)
def test_list_jobs_filters(mcp_store, user_files, arguments, expected):
    assert uids(result(mcp_store, user_files, "list_jobs", arguments)) == expected


def test_sort_by_publication_date(mcp_store, make_job, user_files):
    asyncio.run(
        mcp_store.add_jobs(
            [make_job(job_id="4", published_at=datetime(2026, 9, 1, tzinfo=UTC))]
        )
    )

    page = result(mcp_store, user_files, "list_jobs", {"sort": "published"})

    assert uids(page)[0] == "greenhouse:acme:4"


def test_found_since_keeps_the_jobs_found_from_that_date(mcp_store, user_files):
    found_at = result(mcp_store, user_files, "list_jobs")["jobs"][0]["found_at"]

    assert (
        result(mcp_store, user_files, "list_jobs", {"found_since": found_at})["total"]
        == 3
    )
    assert (
        result(
            mcp_store, user_files, "list_jobs", {"found_since": "2999-01-01T00:00:00Z"}
        )["jobs"]
        == []
    )


def test_found_since_without_a_timezone_is_utc(mcp_store, user_files):
    # a date alone, the way an agent writes it: no error comparing it
    page = result(mcp_store, user_files, "list_jobs", {"found_since": "2000-01-01"})

    assert page["total"] == 3


@pytest.mark.parametrize(
    "arguments",
    [
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
        {"sort": "title"},
        {"min_score": 101},
    ],
)
def test_invalid_arguments_are_refused(mcp_store, user_files, arguments):
    assert error(mcp_store, user_files, "list_jobs", arguments)


# ---------------------------------------------------------------------
# get_job
# ---------------------------------------------------------------------
def test_get_job_gives_the_description_the_marks_and_the_score(mcp_store, user_files):
    job = result(mcp_store, user_files, "get_job", {"uid": PYTHON})

    assert job["uid"] == PYTHON
    assert job["description_md"] == "Build our **Django** backend. Remote friendly."
    assert job["extra"] == {"workplaceType": "remote"}
    assert job["url"] == "https://example.com/jobs/1"
    assert job["liked_at"] == "2026-09-03T00:00:00Z"
    assert job["applied_at"] is None
    assert job["score"] == 80.0
    assert job["score_details"] == {
        "criteria": SCORE["criteria"],
        "knockouts": SCORE["knockouts"],
    }


def test_get_job_gives_the_model_asked_and_the_one_that_answered(mcp_store, user_files):
    job = result(mcp_store, user_files, "get_job", {"uid": PYTHON})

    assert job["scored_by"] == "openrouter/auto"
    assert job["model_used"] == "test/model"


def test_get_job_of_an_unscored_job_has_no_score_details(mcp_store, user_files):
    job = result(mcp_store, user_files, "get_job", {"uid": RUST})

    assert job["score"] is None
    assert job["score_details"] is None
    assert job["model_used"] is None


def test_get_job_of_an_unknown_uid_is_an_error(mcp_store, user_files):
    assert "greenhouse:acme:404" in error(
        mcp_store, user_files, "get_job", {"uid": "greenhouse:acme:404"}
    )


# ---------------------------------------------------------------------
# set_liked, set_applied
# ---------------------------------------------------------------------
# (tool, its argument, the flag of list_jobs, the date of get_job)
MARKS = [
    ("set_liked", "liked", "liked", "liked_at"),
    ("set_applied", "applied", "applied", "applied_at"),
]


@pytest.mark.parametrize(("tool", "argument", "flag", "date"), MARKS)
def test_a_mark_is_stored_and_returned(
    mcp_store, user_files, tool, argument, flag, date
):
    before = datetime.now(UTC)

    entry = result(mcp_store, user_files, tool, {"uid": RUST, argument: True})

    assert entry["uid"] == RUST
    assert entry[flag] is True
    marked_at = result(mcp_store, user_files, "get_job", {"uid": RUST})[date]
    assert datetime.fromisoformat(marked_at) >= before.replace(microsecond=0)
    listed = result(mcp_store, user_files, "list_jobs", {flag: True})
    assert RUST in uids(listed)


@pytest.mark.parametrize(("tool", "argument", "flag", "date"), MARKS)
def test_a_mark_is_removed_with_false(
    mcp_store, user_files, tool, argument, flag, date
):
    result(mcp_store, user_files, tool, {"uid": RUST, argument: True})

    entry = result(mcp_store, user_files, tool, {"uid": RUST, argument: False})

    assert entry[flag] is False
    assert result(mcp_store, user_files, "get_job", {"uid": RUST})[date] is None


@pytest.mark.parametrize(("tool", "argument", "flag", "date"), MARKS)
def test_marking_again_keeps_the_first_date(
    mcp_store, user_files, tool, argument, flag, date
):
    result(mcp_store, user_files, tool, {"uid": RUST, argument: True})
    first = result(mcp_store, user_files, "get_job", {"uid": RUST})[date]

    result(mcp_store, user_files, tool, {"uid": RUST, argument: True})

    assert result(mcp_store, user_files, "get_job", {"uid": RUST})[date] == first


def test_a_like_already_there_keeps_its_date(mcp_store, user_files):
    result(mcp_store, user_files, "set_liked", {"uid": PYTHON, "liked": True})

    job = result(mcp_store, user_files, "get_job", {"uid": PYTHON})
    assert job["liked_at"] == "2026-09-03T00:00:00Z"


def test_removing_a_mark_that_is_not_there_changes_nothing(mcp_store, user_files):
    entry = result(mcp_store, user_files, "set_applied", {"uid": GO, "applied": False})

    assert entry["applied"] is False


def test_the_two_marks_are_independent(mcp_store, user_files):
    entry = result(
        mcp_store, user_files, "set_applied", {"uid": PYTHON, "applied": True}
    )

    assert entry["applied"] is True
    assert entry["liked"] is True


@pytest.mark.parametrize(("tool", "argument", "flag", "date"), MARKS)
def test_marking_an_unknown_uid_is_an_error(
    mcp_store, user_files, tool, argument, flag, date
):
    message = error(
        mcp_store, user_files, tool, {"uid": "greenhouse:acme:404", argument: True}
    )

    assert "greenhouse:acme:404" in message


# ---------------------------------------------------------------------
# score_job
# ---------------------------------------------------------------------
def score_job(store, user_files, uid, grid):
    return result(store, user_files, "score_job", {"uid": uid, "answer": grid})


def test_score_job_stores_the_score_computed_from_the_weights(
    mcp_store, user_files, profile_path
):
    # the weights of the tests' rubric: 3, 3, 2, 2, 1
    grid = answer({"role_fit": 3, "skills_match": 0, "seniority_fit": 3})

    entry = score_job(mcp_store, user_files, RUST, grid)

    expected = 100 * (3 * 3 + 0 + 2 * 3 + 2 * 3 + 1 * 3) / (3 * 11)
    assert entry["scored"] is True
    assert entry["score"] == pytest.approx(expected)
    job = result(mcp_store, user_files, "get_job", {"uid": RUST})
    assert job["score"] == pytest.approx(expected)
    assert job["score_details"] == grid
    assert job["scored_by"] == "agent"
    assert job["model_used"] == "agent"


def test_a_triggered_knockout_rejects_the_job(mcp_store, user_files, profile_path):
    entry = score_job(mcp_store, user_files, RUST, answer(triggered=["deal_breaker"]))

    assert entry["scored"] is True
    assert entry["score"] is None


def test_score_job_replaces_the_previous_score(mcp_store, user_files, profile_path):
    entry = score_job(mcp_store, user_files, PYTHON, answer(dict.fromkeys(CRITERIA, 0)))

    assert entry["score"] == 0
    listed = result(mcp_store, user_files, "list_jobs", {"min_score": 50})
    assert PYTHON not in uids(listed)


@pytest.mark.parametrize(
    "grid",
    [
        pytest.param(answer({"role_fit": 4}), id="level-above-the-scale"),
        pytest.param(answer({"role_fit": "2"}), id="level-as-text"),
        pytest.param({**answer(), "summary": "great"}, id="unknown-key"),
        pytest.param(
            {"criteria": answer()["criteria"], "knockouts": {}}, id="missing-knockouts"
        ),
    ],
)
def test_an_invalid_grid_is_refused_and_nothing_is_stored(
    mcp_store, user_files, profile_path, grid
):
    assert error(mcp_store, user_files, "score_job", {"uid": RUST, "answer": grid})
    assert result(mcp_store, user_files, "get_job", {"uid": RUST})["score"] is None
    assert result(mcp_store, user_files, "get_job", {"uid": RUST})["scored_by"] is None


def test_scoring_an_unknown_uid_is_an_error(mcp_store, user_files, profile_path):
    message = error(
        mcp_store,
        user_files,
        "score_job",
        {"uid": "greenhouse:acme:404", "answer": answer()},
    )

    assert "greenhouse:acme:404" in message


def test_scoring_without_a_profile_says_how_to_fix_it(mcp_store, user_files):
    message = error(
        mcp_store, user_files, "score_job", {"uid": RUST, "answer": answer()}
    )

    assert "jobfinder init" in message
    assert result(mcp_store, user_files, "get_job", {"uid": RUST})["score"] is None


def test_the_score_command_keeps_the_score_of_the_agent(
    mcp_store, user_files, profile_path
):
    score_job(mcp_store, user_files, RUST, answer())
    client = FakeClient()
    service = ScoreService(
        config=LLMServiceConfig(max_async_requests=1),
        client=client,
        store=mcp_store,
        rubric=load_rubric(user_files),
        user_profile=user_files.read_profile(),
    )

    asyncio.run(service.score(RUST))

    assert client.messages == []


# ---------------------------------------------------------------------
# the user's files
# ---------------------------------------------------------------------
def test_get_profile_gives_the_profile(mcp_store, user_files, profile_path):
    assert result(mcp_store, user_files, "get_profile") == {
        "result": "# Candidate\n\n- Python, Go"
    }


def test_get_profile_reads_the_file_at_each_call(mcp_store, user_files, profile_path):
    profile_path.write_text("# Changed", encoding="utf-8")

    assert result(mcp_store, user_files, "get_profile") == {"result": "# Changed"}


def test_a_missing_profile_is_an_error_saying_how_to_fix_it(mcp_store, user_files):
    assert "jobfinder init" in error(mcp_store, user_files, "get_profile")


def test_get_rubric_gives_the_rubric_as_the_scoring_reads_it(
    mcp_store, user_files, rubric_path
):
    expected = rubric_text(load_rubric(user_files).for_prompt())

    assert result(mcp_store, user_files, "get_rubric") == {"result": expected}


def test_an_invalid_rubric_is_an_error_naming_the_file(
    mcp_store, user_files, rubric_path
):
    rubric_path.write_text("version: [", encoding="utf-8")

    assert str(rubric_path) in error(mcp_store, user_files, "get_rubric")


def test_get_cv_gives_the_cv_and_the_format_to_write(mcp_store, user_files, cv_file):
    cv_config = build_config({"cv": {"language": "fr"}}).cv

    assert result(mcp_store, user_files, "get_cv", cv_config=cv_config) == {
        "cv": build_cv_source(cv_source()).model_dump(mode="json"),
        "allowed_sections": cv_config.sections,
        "max_pages": 1,
        "language": "fr",
    }


def test_get_cv_gives_the_ids_to_pick_the_entries_by(mcp_store, user_files, cv_file):
    cv = result(mcp_store, user_files, "get_cv")["cv"]

    assert [job["id"] for job in cv["experience"]] == ["tailspin", "northwind"]
    assert [e["id"] for e in cv["education"]] == ["prep", "engineer"]


def test_get_cv_reads_the_file_at_each_call(
    mcp_store, user_files, cv_file, write_user_file
):
    write_user_file("cv.yaml", cv_source() | {"title": "Changed"})

    assert result(mcp_store, user_files, "get_cv")["cv"]["title"] == "Changed"


def test_a_missing_cv_is_an_error_saying_how_to_fix_it(mcp_store, user_files):
    message = error(mcp_store, user_files, "get_cv")

    assert "CV not found" in message
    assert "jobfinder init" in message


def test_an_invalid_cv_is_an_error_naming_the_file(
    mcp_store, user_files, write_user_file
):
    path = write_user_file("cv.yaml", cv_source() | {"photo": "me.jpg"})

    assert str(path) in error(mcp_store, user_files, "get_cv")


def test_list_companies_gives_the_slugs_and_the_sectors(mcp_store, user_files):
    companies = result(mcp_store, user_files, "list_companies")["result"]

    assert {
        "ats": "greenhouse",
        "name": "Adyen",
        "slug": "adyen",
        "tags": [
            "fintech",
            "payments",
        ],
    } in companies
    assert len(companies) == 12


# ---------------------------------------------------------------------
# write_cv
# ---------------------------------------------------------------------
ALL_SECTIONS = [
    "summary",
    "experience",
    "projects",
    "skills",
    "education",
    "certifications",
    "languages",
    "interests",
]


def cv_format(**changes):
    """The CV format of the built-in config, with every section by default."""
    return build_config({"cv": {"sections": ALL_SECTIONS, **changes}}).cv


def write_cv(store, user_files, cv_config, cv=None, uid=PYTHON):
    arguments = {"uid": uid, "cv": cv or cv_document()}
    return call(store, user_files, "write_cv", arguments, cv_config)


def pdf_text(path) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(path).pages)


@chromium
def test_write_cv_writes_the_pdf_in_the_downloads(
    mcp_store, user_files, cv_file, downloads_dir
):
    answer = write_cv(mcp_store, user_files, cv_format())

    assert not answer.is_error, answer.content
    path = downloads_dir / "cv-atek-1.pdf"
    pages = len(PdfReader(path).pages)
    content = answer.structured_content
    assert (content["path"], content["pages"]) == (str(path), pages)
    assert "Alex Martin" in PdfReader(path).pages[0].extract_text()


@chromium
def test_write_cv_says_how_full_the_page_is_and_what_it_left_out(
    mcp_store, user_files, cv_file
):
    answer = write_cv(mcp_store, user_files, cv_format())

    content = answer.structured_content
    assert 0 < content["page_fill"] <= 100
    assert content["left_out"] == {"interests": ["Cycling"]}


@chromium
def test_write_cv_advises_on_a_page_with_room_and_more_to_tell(
    mcp_store, user_files, cv_file
):
    cv = {"title": "Backend engineer", "experience": [{"id": "tailspin"}]}

    content = write_cv(mcp_store, user_files, cv_format(), cv).structured_content

    assert content["page_fill"] < 85
    assert "the page is only" in content["advice"]
    assert "education, the languages and the interests" in content["advice"]
    assert "education" in content["left_out"]


@chromium
def test_write_cv_has_no_advice_for_a_cv_that_tells_all_it_can(
    mcp_store, user_files, write_user_file
):
    source = cv_source()
    source["interests"] = ["Climbing"]
    write_user_file("cv.yaml", source)

    content = write_cv(mcp_store, user_files, cv_format()).structured_content

    assert content["left_out"] == {}
    assert content["advice"] is None


@chromium
def test_write_cv_ignores_what_is_left_out_of_sections_out_of_the_format(
    mcp_store, user_files, cv_file
):
    sections = ["summary", "experience", "skills"]
    cv = cv_document() | {"projects": [], "education": []}
    cv = {k: v for k, v in cv.items() if k in (*sections, "title")}

    content = write_cv(
        mcp_store, user_files, cv_format(sections=sections), cv
    ).structured_content

    assert set(content["left_out"]) <= set(sections)


@chromium
def test_write_cv_takes_the_facts_from_the_users_cv(
    mcp_store, user_files, cv_file, downloads_dir
):
    document = cv_document()
    document["experience"][0]["bullets"] = ["Wrote the stock service."]

    write_cv(mcp_store, user_files, cv_format(), document)

    text = pdf_text(downloads_dir / "cv-atek-1.pdf")
    assert "Tailspin Toys, Lyon" in text
    assert "April 2020 - September 2020" in text


@chromium
def test_write_cv_writes_in_the_configured_directory(
    mcp_store, user_files, cv_file, tmp_path
):
    output = tmp_path / "my" / "cvs"

    answer = write_cv(mcp_store, user_files, cv_format(output_dir=str(output)))

    assert answer.structured_content["path"] == str(output / "cv-atek-1.pdf")
    assert (output / "cv-atek-1.pdf").is_file()


@chromium
def test_writing_the_cv_of_a_job_again_replaces_its_pdf(
    mcp_store, user_files, cv_file, downloads_dir
):
    write_cv(mcp_store, user_files, cv_format())
    cv = cv_document()
    cv["title"] = "Platform engineer"

    write_cv(mcp_store, user_files, cv_format(), cv)

    assert [p.name for p in downloads_dir.iterdir()] == ["cv-atek-1.pdf"]
    assert "Platform engineer" in pdf_text(downloads_dir / "cv-atek-1.pdf")


@chromium
def test_a_cv_longer_than_the_format_is_refused(
    mcp_store, user_files, write_user_file, downloads_dir
):
    source = cv_source()
    job = source["experience"][0]
    job["bullets"] = ["Did one more thing, described at length."] * 5
    source["experience"] = [
        dict(job, id=f"job{n}", start=f"20{n:02}-01", end=f"20{n:02}-06")
        for n in range(10, 20)
    ]
    write_user_file("cv.yaml", source)
    cv = cv_document() | {
        "experience": [
            {"id": f"job{n}", "bullets": job["bullets"]} for n in range(10, 20)
        ]
    }

    message = error(
        mcp_store,
        user_files,
        "write_cv",
        {"uid": PYTHON, "cv": cv},
        cv_format(),
    )

    assert re.search(
        r"the CV takes \d+% of the page even at the tightest layout \(\d+ pages, "
        r"for 1 at most\): cut about \d+% of it",
        message,
    )
    assert "keep the education, the languages and the interests" in message
    assert not downloads_dir.exists()


@chromium
def test_a_section_the_cv_has_nothing_for_is_left_out(
    mcp_store, user_files, cv_file, downloads_dir
):
    cv = cv_document() | {"projects": []}  # the user's CV tells no project

    answer = write_cv(mcp_store, user_files, cv_format(), cv)

    assert not answer.is_error, answer.content
    assert "PERSONAL PROJECTS" not in pdf_text(downloads_dir / "cv-atek-1.pdf").upper()


def test_a_section_out_of_the_format_is_refused(
    mcp_store, user_files, cv_file, downloads_dir
):
    sections = ["summary", "experience", "skills", "languages"]

    message = error(
        mcp_store,
        user_files,
        "write_cv",
        {"uid": PYTHON, "cv": cv_document()},
        cv_format(sections=sections),
    )

    assert message.endswith(
        "sections not in the format, leave them out: certifications, education, "
        "interests, projects"
    )
    assert not downloads_dir.exists()


def test_an_invalid_cv_is_refused(mcp_store, user_files, cv_file, downloads_dir):
    cv = cv_document()
    cv["experience"][0]["bullets"] = ["word " * 70]

    assert write_cv(mcp_store, user_files, cv_format(), cv).is_error
    assert not downloads_dir.exists()


def test_a_fact_the_agent_gives_is_refused(
    mcp_store, user_files, cv_file, downloads_dir
):
    cv = cv_document()
    cv["experience"][0]["start"] = "2001-01"

    assert write_cv(mcp_store, user_files, cv_format(), cv).is_error
    assert not downloads_dir.exists()


def test_an_entry_the_users_cv_does_not_have_is_refused(
    mcp_store, user_files, cv_file, downloads_dir
):
    cv = cv_document()
    cv["experience"].append({"id": "initech"})

    message = error(
        mcp_store, user_files, "write_cv", {"uid": PYTHON, "cv": cv}, cv_format()
    )

    assert "experience 'initech' is not in the user's CV" in message
    assert not downloads_dir.exists()


def test_write_cv_without_a_cv_yaml_says_how_to_fix_it(mcp_store, user_files):
    message = error(
        mcp_store,
        user_files,
        "write_cv",
        {"uid": PYTHON, "cv": cv_document()},
        cv_format(),
    )

    assert "CV not found" in message


def test_an_unknown_layout_is_an_error(mcp_store, user_files, cv_file, downloads_dir):
    message = error(
        mcp_store,
        user_files,
        "write_cv",
        {"uid": PYTHON, "cv": cv_document()},
        cv_format(layout="fancy"),
    )

    assert "cv.layout 'fancy' does not exist" in message
    assert not downloads_dir.exists()


def test_a_missing_chromium_is_an_error_saying_how_to_install_it(
    mcp_store, user_files, cv_file, downloads_dir, monkeypatch
):
    async def no_chromium(html, max_pages):
        raise BrowserError("Chromium is not installed: run `playwright install`")

    monkeypatch.setattr("jobfinder.cv.pdf.render_pdf", no_chromium)

    message = error(
        mcp_store,
        user_files,
        "write_cv",
        {"uid": PYTHON, "cv": cv_document()},
        cv_format(),
    )

    assert "Chromium is not installed" in message
    assert not downloads_dir.exists()


@chromium
def test_a_character_beyond_western_europe_is_written(
    mcp_store, user_files, write_user_file, downloads_dir
):
    source = cv_source()
    source["header"]["name"] = "Łukasz Nowak"
    write_user_file("cv.yaml", source)

    answer = write_cv(mcp_store, user_files, cv_format())

    assert not answer.is_error, answer.content
    assert "Łukasz Nowak" in pdf_text(downloads_dir / "cv-atek-1.pdf")


def test_writing_the_cv_of_an_unknown_uid_is_an_error(mcp_store, user_files, cv_file):
    answer = write_cv(mcp_store, user_files, cv_format(), uid="greenhouse:atek:404")

    assert answer.is_error
    assert "greenhouse:atek:404" in answer.content[0].text


@chromium
def test_write_cv_for_a_posting_that_is_not_stored(
    mcp_store, user_files, cv_file, downloads_dir
):
    arguments = {"cv": cv_document(), "company": "ClickHouse", "title": "Support Eng"}

    answer = call(mcp_store, user_files, "write_cv", arguments, cv_format())

    assert not answer.is_error, answer.content
    assert (downloads_dir / "cv-ClickHouse-Support-Eng.pdf").is_file()


def test_write_cv_needs_a_uid_or_a_company_and_a_title(
    mcp_store, user_files, cv_file, downloads_dir
):
    for extra in ({}, {"company": "Acme"}, {"uid": PYTHON, "company": "Acme"}):
        arguments = {"cv": cv_document(), **extra}
        answer = call(mcp_store, user_files, "write_cv", arguments, cv_format())
        assert answer.is_error
        assert "uid of a stored job, or a company and title" in answer.content[0].text
    assert not downloads_dir.exists()


@chromium
def test_a_directory_that_cannot_be_written_is_an_error(
    mcp_store, user_files, cv_file, tmp_path
):
    not_a_directory = tmp_path / "file"
    not_a_directory.write_text("", encoding="utf-8")

    answer = write_cv(mcp_store, user_files, cv_format(output_dir=str(not_a_directory)))

    assert answer.is_error
    assert "cannot write" in answer.content[0].text


# ---------------------------------------------------------------------
# the command
# ---------------------------------------------------------------------
def test_the_mcp_command_is_registered():
    assert build_parser().parse_args(["mcp"]).handler is mcp_command.run


# ---------------------------------------------------------------------
# the jobs view (MCP Apps)
# ---------------------------------------------------------------------
JOBS_UI = "ui://jobfinder/index.html"


def test_show_jobs_is_bound_to_the_jobs_view(mcp_store, user_files):
    tool = listed_tools(mcp_store, user_files)["show_jobs"]

    assert tool.meta == {"ui": {"resourceUri": JOBS_UI}}


def test_the_jobs_view_is_served_as_an_app(mcp_store, user_files):
    async def main():
        async with Client(server_on(mcp_store, user_files)) as client:
            listed = (await client.list_resources()).resources
            read = await client.read_resource(JOBS_UI)
            return listed, read.contents[0]

    listed, content = asyncio.run(main())

    assert [resource.uri for resource in listed] == [JOBS_UI]
    assert content.mime_type == "text/html;profile=mcp-app"
    assert content.text == JOBS_VIEW


# The contract with the page of the jobs view (the jobfinder-ui project, which tests
# the page itself): the tools it calls and the arguments it sends them.
VIEW_CALLS = {
    "list_jobs": {"limit", "offset", "sort", "q", "uids", "liked", "applied", "scored"},
    "get_job": {"uid"},
    "set_liked": {"uid", "liked"},
    "set_applied": {"uid", "applied"},
}


def test_the_tools_called_by_the_jobs_view_take_what_it_sends(mcp_store, user_files):
    tools = listed_tools(mcp_store, user_files)

    for name, sent in VIEW_CALLS.items():
        schema = tools[name].input_schema
        assert sent <= set(schema["properties"]), name
        assert set(schema.get("required", [])) <= sent, name  # nothing it cannot give


@pytest.mark.real_defaults
def test_the_shipped_jobs_view_calls_the_tools_it_needs():
    page = files("jobfinder.mcp").joinpath("ui", "index.html")
    if not page.is_file():
        pytest.skip("the jobs view is not in the package yet")

    text = page.read_text("utf-8")

    for name in VIEW_CALLS:
        assert name in text


# a client that displays the jobs view, as Claude Desktop does
APPS_CLIENT = [advertise(EXTENSION_ID, {"mimeTypes": [APP_MIME_TYPE]})]


def test_show_jobs_gives_the_first_page_like_list_jobs(mcp_store, user_files):
    shown = result(mcp_store, user_files, "show_jobs", extensions=APPS_CLIENT)

    assert shown.pop("notice") is None
    assert shown == result(mcp_store, user_files, "list_jobs")


def test_show_jobs_says_when_the_client_cannot_display_the_view(mcp_store, user_files):
    no_mime_type = [advertise(EXTENSION_ID, {"mimeTypes": ["text/html"]})]

    for extensions in (None, no_mime_type):
        shown = result(mcp_store, user_files, "show_jobs", extensions=extensions)

        assert "cannot display the jobs view" in shown["notice"]
        assert uids(shown) == uids(result(mcp_store, user_files, "list_jobs"))


def test_list_jobs_has_no_notice(mcp_store, user_files):
    assert "notice" not in result(mcp_store, user_files, "list_jobs")


def test_show_jobs_filters(mcp_store, user_files):
    shown = result(mcp_store, user_files, "show_jobs", {"liked": True})

    assert uids(shown) == [PYTHON]
    assert shown["total"] == 1


def test_list_and_show_jobs_search_the_title_and_the_company(mcp_store, user_files):
    for tool in ("list_jobs", "show_jobs"):
        found = result(mcp_store, user_files, tool, {"q": "adyen"})

        assert sorted(uids(found)) == sorted([GO, RUST])


def test_list_and_show_jobs_keep_only_the_given_uids(mcp_store, user_files):
    for tool in ("list_jobs", "show_jobs"):
        found = result(mcp_store, user_files, tool, {"uids": [GO, RUST]})

        assert sorted(uids(found)) == sorted([GO, RUST])
        assert found["total"] == 2


def test_show_jobs_limits_the_page(mcp_store, user_files):
    shown = result(mcp_store, user_files, "show_jobs", {"limit": 1})

    assert uids(shown) == [PYTHON]
    assert shown["total"] == 3

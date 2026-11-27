import asyncio
import sys
from datetime import UTC, datetime

import pytest
from mcp import Client

from jobfinder.cli import build_parser
from jobfinder.commands import mcp as mcp_command
from jobfinder.config import build_companies_config
from jobfinder.errors import JobfinderError
from jobfinder.mcp import build_server
from jobfinder.scoring.message_builder import rubric_text
from jobfinder.scoring.rubric import load_rubric
from jobfinder.storage.providers import SqliteStore

LIKED_AT = datetime(2026, 9, 3, tzinfo=UTC)
SCORE = {
    "criteria": {"role_fit": {"justification": "backend role", "score": 4}},
    "knockouts": {},
    "meta": {"model_used": "test/model"},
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


def call(store, user_files, tool, arguments=None):
    """Call a tool of a server on `store`, through an in-memory client."""

    async def main():
        server = build_server(store, build_companies_config(), user_files)
        async with Client(server) as client:
            return await client.call_tool(tool, arguments or {})

    return asyncio.run(main())


def result(store, user_files, tool, arguments=None):
    """The structured result of a call that must succeed."""
    answer = call(store, user_files, tool, arguments)
    assert not answer.is_error, answer.content
    return answer.structured_content


def error(store, user_files, tool, arguments=None) -> str:
    """The message of a call that must fail."""
    answer = call(store, user_files, tool, arguments)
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
def test_every_tool_is_read_only(mcp_store, user_files):
    async def main():
        server = build_server(mcp_store, build_companies_config(), user_files)
        async with Client(server) as client:
            return (await client.list_tools()).tools

    tools = asyncio.run(main())

    assert {tool.name for tool in tools} == {
        "list_jobs",
        "get_job",
        "get_profile",
        "get_rubric",
        "list_companies",
    }
    assert all(tool.annotations.read_only_hint for tool in tools)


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
    assert job["url"] == "https://example.com/jobs/1"
    assert job["liked_at"] == "2026-09-03T00:00:00Z"
    assert job["applied_at"] is None
    assert job["score"] == 80.0
    assert job["score_details"] == {
        "criteria": SCORE["criteria"],
        "knockouts": SCORE["knockouts"],
    }


def test_get_job_of_an_unscored_job_has_no_score_details(mcp_store, user_files):
    job = result(mcp_store, user_files, "get_job", {"uid": RUST})

    assert job["score"] is None
    assert job["score_details"] is None


def test_get_job_of_an_unknown_uid_is_an_error(mcp_store, user_files):
    assert "greenhouse:acme:404" in error(
        mcp_store, user_files, "get_job", {"uid": "greenhouse:acme:404"}
    )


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
    assert len(companies) == 5


# ---------------------------------------------------------------------
# the command
# ---------------------------------------------------------------------
def test_the_mcp_command_is_registered():
    assert build_parser().parse_args(["mcp"]).handler is mcp_command.run


def test_without_the_extra_the_command_says_what_to_install(monkeypatch):
    for name in [n for n in sys.modules if n == "mcp" or n.startswith("mcp.")]:
        monkeypatch.setitem(sys.modules, name, None)
    for name in ["jobfinder.mcp", "jobfinder.mcp.server", "jobfinder.mcp.models"]:
        monkeypatch.delitem(sys.modules, name, raising=False)

    with pytest.raises(JobfinderError, match=r"jobfinder\[mcp\]"):
        asyncio.run(mcp_command.run(None))

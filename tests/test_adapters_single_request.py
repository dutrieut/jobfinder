"""The adapters that read the whole board in one request: Workable, Teamtailor,
WelcomeKit (Welcome to the Jungle) and Homerun."""

import httpx
import pytest
from fakes import FakeAts

from jobfinder.adapters.homerun import HomerunAdapter
from jobfinder.adapters.teamtailor import TeamtailorAdapter
from jobfinder.adapters.welcomekit import WelcomekitAdapter
from jobfinder.adapters.workable import WorkableAdapter
from jobfinder.models import Target
from jobfinder.utils import parse_date

WORKABLE = Target(
    ats="workable",
    name="Acme",
    slug="acme",
    endpoint="https://apply.workable.com/api/v1/widget/accounts/{slug}",
)
TEAMTAILOR = Target(
    ats="teamtailor",
    name="Acme",
    slug="acme",
    endpoint="https://{slug}.teamtailor.com/jobs.json",
)
WELCOMEKIT = Target(
    ats="welcomekit",
    name="Acme",
    slug="ACME_AbC123",
    endpoint="https://www.welcomekit.co/api/v1/embed?organization_reference={slug}",
)
HOMERUN = Target(
    ats="homerun",
    name="Initech",
    slug="initech",
    endpoint="https://feed.homerun.co/{slug}",
)


def only_london(job):
    return "London" in (job.location or "")


# ---------------------------------------------------------------------
# Workable
# ---------------------------------------------------------------------


def test_workable_reads_the_jobs_with_their_details(load_fixture):
    ats = FakeAts(lambda request: load_fixture("workable/account.json"))

    jobs = ats.fetch(WorkableAdapter(), WORKABLE)

    assert [job.uid for job in jobs] == ["workable:acme:ABC123", "workable:acme:DEF456"]
    [backend, support] = jobs
    assert backend.title == "Backend Engineer"
    assert backend.location == "Paris, Île-de-France, France"
    assert backend.url == "https://apply.workable.com/j/ABC123"
    assert backend.published_at == parse_date("2026-01-02")
    # the description is given with its HTML escaped
    assert backend.description_md == "Build **APIs**"
    assert backend.extra == {
        "employment_type": "Full-time",
        "telecommuting": False,
        "department": "Engineering",
        "education": "Master's Degree",
    }
    assert support.location == "Spain"  # an empty city and a null state are skipped


def test_workable_asks_for_the_details_in_one_request(load_fixture):
    ats = FakeAts(lambda request: load_fixture("workable/account.json"))

    ats.fetch(WorkableAdapter(), WORKABLE)

    [request] = ats.requests
    assert request.method == "GET"
    assert request.url.path == "/api/v1/widget/accounts/acme"
    assert request.url.params["details"] == "true"


def test_workable_board_without_jobs_gives_no_job():
    ats = FakeAts(lambda request: {"name": "Acme", "jobs": []})

    assert ats.fetch(WorkableAdapter(), WORKABLE) == []


def test_workable_job_without_a_place_has_no_location(load_fixture):
    payload = {"jobs": [{"shortcode": "X1", "title": "Dev", "city": "", "state": None}]}
    ats = FakeAts(lambda request: payload)

    [job] = ats.fetch(WorkableAdapter(), WORKABLE)

    assert job.location is None


# ---------------------------------------------------------------------
# Teamtailor
# ---------------------------------------------------------------------


def test_teamtailor_reads_the_jobs_of_the_feed(load_fixture):
    payload = load_fixture("teamtailor/jobs.json")
    ats = FakeAts(lambda request: payload)

    jobs = ats.fetch(TeamtailorAdapter(), TEAMTAILOR)

    [backend, designer] = jobs
    assert backend.uid == "teamtailor:acme:5001"
    assert backend.title == "Backend Engineer"
    assert backend.url == "https://acme.teamtailor.com/jobs/5001-backend-engineer"
    # 10:00 at +01:00
    assert backend.published_at == parse_date("2026-03-01T09:00:00+00:00")
    # the description is given with its HTML escaped
    assert backend.description_md == "Build **APIs**"
    assert designer.location is None  # no _jobposting at all
    assert designer.description_md == "Design"


def test_teamtailor_location_lists_each_place_once(load_fixture):
    payload = load_fixture("teamtailor/jobs.json")
    ats = FakeAts(lambda request: payload)

    [backend, _] = ats.fetch(TeamtailorAdapter(), TEAMTAILOR)

    # Paris is listed twice, Lyon has no region; the places are told apart by ';'
    assert backend.location == "Paris, Île-de-France, FR; Lyon, FR"


def test_teamtailor_location_accepts_a_single_place_given_as_a_mapping():
    place = {"address": {"addressLocality": " Paris ", "addressCountry": "FR"}}
    payload = {"items": [{"id": "1", "_jobposting": {"jobLocation": place}}]}
    ats = FakeAts(lambda request: payload)

    [job] = ats.fetch(TeamtailorAdapter(), TEAMTAILOR)

    assert job.location == "Paris, FR"


def test_teamtailor_keeps_in_extra_what_it_does_not_read(load_fixture):
    payload = load_fixture("teamtailor/jobs.json")
    places = payload["items"][0]["_jobposting"]["jobLocation"]
    ats = FakeAts(lambda request: payload)

    [backend, _] = ats.fetch(TeamtailorAdapter(), TEAMTAILOR)

    # what the feed repeats of the job (title, description, identifier...) is
    # dropped, the rest of `_jobposting` stays
    assert backend.extra == {
        "_jobposting": {"employmentType": "FULL_TIME", "jobLocation": places}
    }


def test_teamtailor_feed_without_items_gives_no_job():
    ats = FakeAts(lambda request: {"version": "https://jsonfeed.org/version/1"})

    assert ats.fetch(TeamtailorAdapter(), TEAMTAILOR) == []


def test_teamtailor_asks_for_the_feed_of_the_company(load_fixture):
    ats = FakeAts(lambda request: load_fixture("teamtailor/jobs.json"))

    ats.fetch(TeamtailorAdapter(), TEAMTAILOR)

    assert ats.urls() == ["https://acme.teamtailor.com/jobs.json"]


# ---------------------------------------------------------------------
# WelcomeKit
# ---------------------------------------------------------------------


def test_welcomekit_reads_the_jobs_of_the_board(load_fixture):
    payload = load_fixture("welcomekit/embed.json")
    ats = FakeAts(lambda request: payload)

    jobs = ats.fetch(WelcomekitAdapter(), WELCOMEKIT)

    [backend, designer] = jobs
    assert backend.uid == "welcomekit:ACME_AbC123:wk-1"
    assert backend.title == "Backend Engineer"
    assert backend.published_at == parse_date("2026-01-02T03:04:05.000Z")
    assert backend.extra == {
        "offices": payload["jobs"][0]["offices"],
        "contract_type": {"en": "Full-Time"},
        "remote": "partial",
    }
    assert designer.published_at is None


def test_welcomekit_description_gathers_the_parts_under_their_titles(load_fixture):
    ats = FakeAts(lambda request: load_fixture("welcomekit/embed.json"))

    [backend, designer] = ats.fetch(WelcomekitAdapter(), WELCOMEKIT)

    # the recruitment process is empty: no title for it
    assert (
        backend.description_md
        == "## About the job\n\nBuild **APIs**\n\n## Profile\n\nPython"
    )
    assert designer.description_md == ""


def test_welcomekit_location_lists_each_office_once(load_fixture):
    ats = FakeAts(lambda request: load_fixture("welcomekit/embed.json"))

    [backend, designer] = ats.fetch(WelcomekitAdapter(), WELCOMEKIT)

    # Paris is listed twice; the country is the english name, else the french one
    assert backend.location == "Paris, France; Berlin, Allemagne"
    # a job with a single `office` and no `offices`
    assert designer.location == "Lille, France"


def test_welcomekit_url_is_the_one_of_welcome_to_the_jungle_when_there_is_one(
    load_fixture,
):
    ats = FakeAts(lambda request: load_fixture("welcomekit/embed.json"))

    [backend, designer] = ats.fetch(WelcomekitAdapter(), WELCOMEKIT)

    assert backend.url == (
        "https://www.welcometothejungle.com/fr/companies/acme/jobs/backend-engineer"
    )
    assert designer.url is None


def test_welcomekit_url_falls_back_on_the_first_website():
    job = {
        "id": "1",
        "websites_urls": [
            {"website_reference": "careers", "url": ""},
            {"website_reference": "careers", "url": "https://acme.example/jobs/1"},
        ],
    }
    ats = FakeAts(lambda request: {"jobs": [job]})

    [parsed] = ats.fetch(WelcomekitAdapter(), WELCOMEKIT)

    assert parsed.url == "https://acme.example/jobs/1"


def test_welcomekit_board_without_jobs_gives_no_job():
    for payload in ({"jobs": []}, {"jobs": None}):
        ats = FakeAts(lambda request, payload=payload: payload)

        assert ats.fetch(WelcomekitAdapter(), WELCOMEKIT) == []


def test_welcomekit_asks_for_the_board_of_the_organization(load_fixture):
    ats = FakeAts(lambda request: load_fixture("welcomekit/embed.json"))

    ats.fetch(WelcomekitAdapter(), WELCOMEKIT)

    assert ats.urls() == [
        "https://www.welcomekit.co/api/v1/embed?organization_reference=ACME_AbC123"
    ]


# ---------------------------------------------------------------------
# Homerun
# ---------------------------------------------------------------------


def feed(load_fixture_text):
    text = load_fixture_text("homerun/feed.xml")
    return lambda request: httpx.Response(200, text=text)


def test_homerun_reads_the_entries_of_the_feed(load_fixture_text):
    ats = FakeAts(feed(load_fixture_text))

    [backend, designer] = ats.fetch(HomerunAdapter(), HOMERUN)

    assert backend.uid == "homerun:initech:hr-1"
    assert backend.title == "Backend Engineer"
    assert backend.location == "Paris, France"
    # the alternate link, not the one of the feed entry itself
    assert backend.url == "https://jobs.homerun.co/initech/hr-1"
    assert backend.published_at is not None
    assert backend.published_at.isoformat() == "2026-01-02T10:00:00+00:00"
    assert backend.description_md == "Build **APIs**"
    assert designer.uid == "homerun:initech:hr-2"
    assert designer.location == ""  # the entry has no location


def test_homerun_keeps_in_extra_what_it_does_not_read(load_fixture_text):
    ats = FakeAts(feed(load_fixture_text))

    [backend, designer] = ats.fetch(HomerunAdapter(), HOMERUN)

    # `<department><name>Engineering</name></department>` is read as "Engineering";
    # the summary repeats the description
    assert backend.extra == {"department": "Engineering"}
    assert designer.extra == {}


def test_homerun_feed_without_entries_gives_no_job():
    xml = '<feed xmlns="http://www.w3.org/2005/Atom"><title>Jobs</title></feed>'
    ats = FakeAts(lambda request: httpx.Response(200, text=xml))

    assert ats.fetch(HomerunAdapter(), HOMERUN) == []


def test_homerun_answer_that_is_not_xml_is_a_value_error():
    ats = FakeAts(lambda request: httpx.Response(200, text="<html><body>oops"))

    with pytest.raises(ValueError, match="invalid XML"):
        ats.fetch(HomerunAdapter(), HOMERUN)


# ---------------------------------------------------------------------
# What they all do
# ---------------------------------------------------------------------

ADAPTERS = [
    pytest.param(
        WorkableAdapter(),
        WORKABLE,
        lambda load_fixture, load_fixture_text: load_fixture("workable/account.json"),
        "ABC123",
        id="workable",
    ),
    pytest.param(
        TeamtailorAdapter(),
        TEAMTAILOR,
        lambda load_fixture, load_fixture_text: load_fixture("teamtailor/jobs.json"),
        "5001",
        id="teamtailor",
    ),
    pytest.param(
        WelcomekitAdapter(),
        WELCOMEKIT,
        lambda load_fixture, load_fixture_text: load_fixture("welcomekit/embed.json"),
        "wk-1",
        id="welcomekit",
    ),
    pytest.param(
        HomerunAdapter(),
        HOMERUN,
        lambda load_fixture, load_fixture_text: httpx.Response(
            200, text=load_fixture_text("homerun/feed.xml")
        ),
        "hr-1",
        id="homerun",
    ),
]


@pytest.mark.parametrize(("adapter", "target", "answer", "job_id"), ADAPTERS)
def test_a_job_the_filter_refuses_is_not_returned(
    adapter, target, answer, job_id, load_fixture, load_fixture_text
):
    ats = FakeAts(lambda request: answer(load_fixture, load_fixture_text))

    jobs = ats.fetch(adapter, target, keep=lambda job: job.job_id != job_id)

    assert job_id not in [job.job_id for job in jobs]
    assert len(jobs) == 1


@pytest.mark.parametrize(("adapter", "target", "answer", "job_id"), ADAPTERS)
def test_the_filter_reads_the_job_before_its_description(
    adapter, target, answer, job_id, load_fixture, load_fixture_text
):
    seen = []

    def keep(job):
        seen.append(job)
        return True

    ats = FakeAts(lambda request: answer(load_fixture, load_fixture_text))

    ats.fetch(adapter, target, keep=keep)

    assert seen
    assert all(job.description_md is None for job in seen)


@pytest.mark.parametrize(("adapter", "target", "answer", "job_id"), ADAPTERS)
def test_a_job_already_stored_is_returned_without_its_description(
    adapter, target, answer, job_id, load_fixture, load_fixture_text
):
    uid = f"{target.ats}:{target.slug}:{job_id}"
    ats = FakeAts(lambda request: answer(load_fixture, load_fixture_text))

    jobs = ats.fetch(adapter, target, known={uid})

    known = next(job for job in jobs if job.uid == uid)
    new = next(job for job in jobs if job.uid != uid)
    assert known.description_md is None
    assert new.description_md is not None  # "" for a job that has none


@pytest.mark.parametrize(("adapter", "target", "answer", "job_id"), ADAPTERS)
def test_a_failing_request_is_an_error_not_an_empty_board(
    adapter, target, answer, job_id
):
    ats = FakeAts(lambda request: httpx.Response(500))

    with pytest.raises(httpx.HTTPStatusError):
        ats.fetch(adapter, target)

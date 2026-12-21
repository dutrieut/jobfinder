"""The adapters that list the jobs page by page and ask the detail of each new one:
Eightfold, SmartRecruiters and Workday."""

import json
import logging
from datetime import UTC, datetime

import httpx
import pytest
from fakes import FakeAts

from jobfinder.adapters.eightfold import EightfoldAdapter
from jobfinder.adapters.smartrecruiters import SmartRecruitersAdapter
from jobfinder.adapters.workday import WorkdayAdapter
from jobfinder.models import Target
from jobfinder.search.filter import SearchFilter
from jobfinder.utils import parse_date

EIGHTFOLD = Target(
    ats="eightfold",
    name="Acme",
    slug="acme",
    endpoint="https://{slug}.eightfold.ai/api/pcsx/search?domain={domain}",
    detail_endpoint=(
        "https://{slug}.eightfold.ai/api/pcsx/position_details"
        "?position_id={job_id}&domain={domain}"
    ),
    domain="acme.com",
)
SMARTRECRUITERS = Target(
    ats="smartrecruiters",
    name="Acme",
    slug="Acme",
    endpoint="https://api.smartrecruiters.com/v1/companies/{slug}/postings",
    detail_endpoint="https://api.smartrecruiters.com/v1/companies/{slug}/postings/{job_id}",
)
WORKDAY = Target(
    ats="workday",
    name="Acme",
    slug="acme",
    endpoint="https://{slug}.{dc}.myworkdayjobs.com/wday/cxs/{slug}/{site}/jobs",
    detail_endpoint=(
        "https://{slug}.{dc}.myworkdayjobs.com/wday/cxs/{slug}/{site}{job_id}"
    ),
    dc="wd3",
    site="Careers",
)


def paris_only(job):
    return "Paris" in (job.location or "")


def refuse_all(job):
    return False


# ---------------------------------------------------------------------
# Eightfold
# ---------------------------------------------------------------------


def eightfold_position(job_id: int, **overrides) -> dict:
    return {
        "id": job_id,
        "name": f"Job {job_id}",
        "locations": ["Paris, France"],
        "postedTs": 1767268800,
        "positionUrl": f"/careers/job/{job_id}",
        **overrides,
    }


class EightfoldServer:
    """Lists `positions` `size` by `size`; the detail of a position is its
    description and its public URL."""

    def __init__(self, positions: list[dict], size: int = 2):
        self.positions = positions
        self.size = size
        self.detail_overrides: dict[str, dict] = {}

    def __call__(self, request: httpx.Request):
        params = request.url.params
        if request.url.path.endswith("/search"):
            start = int(params["start"])
            page = self.positions[start : start + self.size]
            return {"data": {"count": len(self.positions), "positions": page}}
        job_id = params["position_id"]
        return {
            "data": {
                "jobDescription": f"<p>About {job_id}</p>",
                "publicUrl": f"https://acme.eightfold.ai/careers/job/{job_id}",
                **self.detail_overrides.get(job_id, {}),
            }
        }


def eightfold_details(ats: FakeAts) -> list[str]:
    return sorted(
        r.url.params["position_id"]
        for r in ats.requests
        if r.url.path.endswith("/position_details")
    )


def test_eightfold_reads_the_jobs_of_a_listing(load_fixture):
    ats = FakeAts(lambda request: load_fixture("eightfold/search_page.json"))
    known = {"eightfold:acme:100000000001", "eightfold:acme:100000000002"}

    [backend, analyst] = ats.fetch(EightfoldAdapter(), EIGHTFOLD, known=known)

    assert backend.uid == "eightfold:acme:100000000001"
    assert backend.title == "Backend Engineer"
    assert backend.location == "Paris, France, Remote - France"
    # the listing has no public URL: the relative one is joined to the endpoint
    assert backend.url == "https://acme.eightfold.ai/careers/job/100000000001"
    assert backend.description_md is None
    assert backend.extra == {
        "department": "Engineering",
        "workLocationOption": "hybrid",
        "locationFlexibility": None,
    }
    assert analyst.location == "Lyon, France"


def test_eightfold_reads_the_detail_of_a_position(load_fixture):
    detail = load_fixture("eightfold/position_details.json")
    server = EightfoldServer([eightfold_position(100000000003, name="Listing title")])
    server.detail_overrides["100000000003"] = detail["data"]

    [job] = FakeAts(server).fetch(EightfoldAdapter(), EIGHTFOLD)

    assert job.title == "Platform Engineer"
    assert job.location == "Berlin, Germany"
    assert job.url == "https://acme.eightfold.ai/careers/job/100000000003"
    assert job.description_md == (
        "Build and run the platform of Acme.\n\nYou will write **Python** services."
    )
    assert job.extra["positionExtraDetails"] == detail["data"]["positionExtraDetails"]
    assert job.extra["workLocationOption"] == "remote"
    # the description is read, not kept: neither it nor the keys that repeat the
    # job (the applying action, the highlights) are in extra
    assert not {"jobDescription", "positionUserActions", "jdHighlight"} & set(job.extra)


def test_eightfold_dates_are_in_seconds(load_fixture):
    ats = FakeAts(lambda request: load_fixture("eightfold/search_page.json"))
    known = {"eightfold:acme:100000000001", "eightfold:acme:100000000002"}

    [backend, _] = ats.fetch(EightfoldAdapter(), EIGHTFOLD, known=known)

    assert backend.published_at == datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def test_eightfold_job_posted_at_zero_falls_back_on_its_creation_date():
    position = eightfold_position(1, postedTs=0.0, creationTs=1784246400)
    ats = FakeAts(EightfoldServer([position]))

    [job] = ats.fetch(EightfoldAdapter(), EIGHTFOLD)

    assert job.published_at == datetime.fromtimestamp(1784246400, UTC)


def test_eightfold_job_without_any_date_has_none():
    position = eightfold_position(1, postedTs=0.0)
    del position["postedTs"]
    ats = FakeAts(EightfoldServer([position]))

    [job] = ats.fetch(EightfoldAdapter(), EIGHTFOLD)

    assert job.published_at is None


def test_eightfold_reads_every_page_and_asks_each_detail_once():
    positions = [eightfold_position(n) for n in range(1, 6)]
    ats = FakeAts(EightfoldServer(positions, size=2))

    jobs = ats.fetch(EightfoldAdapter(), EIGHTFOLD)

    assert sorted(job.job_id for job in jobs) == ["1", "2", "3", "4", "5"]
    starts = sorted(
        r.url.params["start"] for r in ats.requests if r.url.path.endswith("/search")
    )
    assert starts == ["0", "2", "4"]
    assert eightfold_details(ats) == ["1", "2", "3", "4", "5"]
    # the domain of the company goes with every request
    assert {r.url.params["domain"] for r in ats.requests} == {"acme.com"}


def test_eightfold_job_listed_on_two_pages_is_asked_once():
    # the listing moved while it was read: job 2 is the last of a page and the first
    # of the next one
    server = EightfoldServer([eightfold_position(n) for n in (1, 2, 2, 3)], size=2)
    ats = FakeAts(server)

    jobs = ats.fetch(EightfoldAdapter(), EIGHTFOLD)

    assert sorted(job.job_id for job in jobs) == ["1", "2", "3"]
    assert eightfold_details(ats) == ["1", "2", "3"]


def test_eightfold_asks_no_detail_for_a_job_the_filter_refuses():
    ats = FakeAts(EightfoldServer([eightfold_position(1), eightfold_position(2)]))

    jobs = ats.fetch(EightfoldAdapter(), EIGHTFOLD, keep=refuse_all)

    assert jobs == []
    assert eightfold_details(ats) == []


def test_eightfold_asks_no_detail_for_a_job_already_stored():
    ats = FakeAts(EightfoldServer([eightfold_position(1), eightfold_position(2)]))

    jobs = ats.fetch(EightfoldAdapter(), EIGHTFOLD, known={"eightfold:acme:1"})

    # it is returned all the same: a job that is not returned is deleted as gone
    stored = next(job for job in jobs if job.job_id == "1")
    assert stored.description_md is None
    assert stored.url == "https://acme.eightfold.ai/careers/job/1"
    assert eightfold_details(ats) == ["2"]


def test_eightfold_detail_wins_over_the_listing():
    server = EightfoldServer([eightfold_position(1, name="Old title")])
    server.detail_overrides["1"] = {"name": "New title", "locations": ["Lyon, France"]}
    ats = FakeAts(server)

    [job] = ats.fetch(EightfoldAdapter(), EIGHTFOLD)

    assert (job.title, job.location) == ("New title", "Lyon, France")


def test_eightfold_listing_without_jobs_gives_no_job():
    ats = FakeAts(EightfoldServer([]))

    assert ats.fetch(EightfoldAdapter(), EIGHTFOLD) == []
    assert len(ats.requests) == 1


def test_eightfold_failing_detail_is_an_error_not_a_missing_job():
    server = EightfoldServer([eightfold_position(1)])

    def handler(request):
        if request.url.path.endswith("/position_details"):
            return httpx.Response(500)
        return server(request)

    with pytest.raises(httpx.HTTPStatusError):
        FakeAts(handler).fetch(EightfoldAdapter(), EIGHTFOLD)


# ---------------------------------------------------------------------
# SmartRecruiters
# ---------------------------------------------------------------------


def smartrecruiters_posting(job_id: str, **overrides) -> dict:
    return {
        "id": job_id,
        "name": f"Job {job_id}",
        "releasedDate": "2026-01-02T03:04:05.000Z",
        "location": {"fullLocation": "Paris, France"},
        **overrides,
    }


class SmartRecruitersServer:
    """Lists `postings` as the `limit` and `offset` of the request ask; the detail of
    a posting is its URL and its description."""

    def __init__(self, postings: list[dict]):
        self.postings = postings
        self.sections: dict = {"jobDescription": {"title": "Job", "text": "<p>Do</p>"}}

    def __call__(self, request: httpx.Request):
        params = request.url.params
        if request.url.path.endswith("/postings"):
            offset, limit = int(params["offset"]), int(params["limit"])
            return {
                "totalFound": len(self.postings),
                "content": self.postings[offset : offset + limit],
            }
        job_id = request.url.path.rsplit("/", 1)[-1]
        return {
            "id": job_id,
            "postingUrl": f"https://jobs.smartrecruiters.com/Acme/{job_id}-job",
            "jobAd": {"sections": self.sections},
        }


def smartrecruiters_details(ats: FakeAts) -> list[str]:
    return sorted(
        r.url.path.rsplit("/", 1)[-1]
        for r in ats.requests
        if not r.url.path.endswith("/postings")
    )


def test_smartrecruiters_reads_a_job_from_its_listing_and_its_detail(load_fixture):
    postings = load_fixture("smartrecruiters/postings.json")
    posting = load_fixture("smartrecruiters/posting.json")

    def handler(request):
        if request.url.path.endswith("/postings"):
            return postings
        return posting if request.url.path.endswith("743999") else {"jobAd": {}}

    [backend, analyst] = FakeAts(handler).fetch(
        SmartRecruitersAdapter(), SMARTRECRUITERS
    )

    assert backend.uid == "smartrecruiters:Acme:743999"
    assert backend.title == "Backend Engineer"
    assert backend.location == "Paris, France"
    assert backend.url == (
        "https://jobs.smartrecruiters.com/Acme/743999-backend-engineer"
    )
    assert backend.published_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    # each section under its title, the empty one left out
    assert backend.description_md == (
        "## Company Description\n\nAbout Acme\n\n"
        "## Job Description\n\nBuild **APIs**\n\n"
        "## Qualifications\n\n- Python"
    )
    # `location` is read in part (the city, the country...): it stays whole
    assert backend.extra == {
        "location": postings["content"][0]["location"],
        "department": {"label": "Engineering"},
        "typeOfEmployment": {"label": "Full-time"},
    }
    assert analyst.description_md == ""


def test_smartrecruiters_asks_the_biggest_pages_it_can():
    ats = FakeAts(SmartRecruitersServer([smartrecruiters_posting("1")]))

    ats.fetch(SmartRecruitersAdapter(), SMARTRECRUITERS)

    [listing, _detail] = ats.requests
    assert listing.url.params["limit"] == "100"
    assert listing.url.params["offset"] == "0"


def test_smartrecruiters_reads_every_page_and_asks_each_detail_once(monkeypatch):
    monkeypatch.setattr(SmartRecruitersAdapter, "page_size", 2)
    postings = [smartrecruiters_posting(str(n)) for n in range(1, 6)]
    ats = FakeAts(SmartRecruitersServer(postings))

    jobs = ats.fetch(SmartRecruitersAdapter(), SMARTRECRUITERS)

    assert sorted(job.job_id for job in jobs) == ["1", "2", "3", "4", "5"]
    offsets = sorted(
        r.url.params["offset"] for r in ats.requests if r.url.path.endswith("/postings")
    )
    assert offsets == ["0", "2", "4"]
    assert smartrecruiters_details(ats) == ["1", "2", "3", "4", "5"]


def test_smartrecruiters_job_listed_on_two_pages_is_asked_once(monkeypatch):
    monkeypatch.setattr(SmartRecruitersAdapter, "page_size", 2)
    postings = [smartrecruiters_posting(n) for n in ("1", "2", "2", "3")]
    ats = FakeAts(SmartRecruitersServer(postings))

    jobs = ats.fetch(SmartRecruitersAdapter(), SMARTRECRUITERS)

    assert sorted(job.job_id for job in jobs) == ["1", "2", "3"]
    assert smartrecruiters_details(ats) == ["1", "2", "3"]


def test_smartrecruiters_asks_no_detail_for_a_job_the_filter_refuses():
    ats = FakeAts(SmartRecruitersServer([smartrecruiters_posting("1")]))

    assert ats.fetch(SmartRecruitersAdapter(), SMARTRECRUITERS, keep=refuse_all) == []
    assert smartrecruiters_details(ats) == []


def test_smartrecruiters_asks_no_detail_for_a_job_already_stored():
    postings = [smartrecruiters_posting("1"), smartrecruiters_posting("2")]
    ats = FakeAts(SmartRecruitersServer(postings))

    jobs = ats.fetch(
        SmartRecruitersAdapter(), SMARTRECRUITERS, known={"smartrecruiters:Acme:1"}
    )

    stored = next(job for job in jobs if job.job_id == "1")
    assert stored.description_md is None
    # the listing has no posting URL: the public page of the job is built
    assert stored.url == "https://jobs.smartrecruiters.com/Acme/1"
    assert smartrecruiters_details(ats) == ["2"]


def test_smartrecruiters_description_skips_the_sections_that_are_missing():
    server = SmartRecruitersServer([smartrecruiters_posting("1")])
    server.sections = {
        "jobDescription": {"text": "<p>No title</p>"},
        "qualifications": None,
        "additionalInformation": {"title": "More", "text": "<p>Perks</p>"},
    }

    [job] = FakeAts(server).fetch(SmartRecruitersAdapter(), SMARTRECRUITERS)

    assert job.description_md == "No title\n\n## More\n\nPerks"


def test_smartrecruiters_listing_without_jobs_gives_no_job():
    ats = FakeAts(SmartRecruitersServer([]))

    assert ats.fetch(SmartRecruitersAdapter(), SMARTRECRUITERS) == []
    assert len(ats.requests) == 1


def test_smartrecruiters_failing_detail_is_an_error_not_a_missing_job():
    server = SmartRecruitersServer([smartrecruiters_posting("1")])

    def handler(request):
        return (
            server(request)
            if request.url.path.endswith("/postings")
            else httpx.Response(404)
        )

    with pytest.raises(httpx.HTTPStatusError):
        FakeAts(handler).fetch(SmartRecruitersAdapter(), SMARTRECRUITERS)


# ---------------------------------------------------------------------
# Workday
# ---------------------------------------------------------------------


def workday_posting(n: int, location: str | None = "Paris, France") -> dict:
    posting = {
        "title": f"Job {n}",
        "externalPath": f"/job/Paris/Job-{n}_R{n}-1",
        "postedOn": "Posted Today",
        "bulletFields": [f"R{n}"],
    }
    if location is not None:
        posting["locationsText"] = location
    return posting


class WorkdayServer:
    """Lists `postings` as the `offset` and `limit` of the POST ask, with `total`
    on the first page only, as Workday does; the detail of a job is the same
    description whatever the job, with the location of `detail_location`."""

    def __init__(self, postings: list[dict], detail_location: str = "Paris, France"):
        self.postings = postings
        self.detail_location = detail_location

    def __call__(self, request: httpx.Request):
        if request.method == "POST":
            query = json.loads(request.read())
            offset, limit = query["offset"], query["limit"]
            return {
                "total": len(self.postings) if offset == 0 else 0,
                "jobPostings": self.postings[offset : offset + limit],
            }
        return {
            "jobPostingInfo": {
                "id": "a-hash",
                "title": "From the detail",
                "jobDescription": "<p>About the job</p>",
                "location": self.detail_location,
            }
        }


def workday_details(ats: FakeAts) -> list[str]:
    return sorted(r.url.path for r in ats.requests if r.method == "GET")


def test_workday_reads_a_job_from_its_listing_and_its_detail(load_fixture):
    listing = load_fixture("workday/jobs.json")
    detail = load_fixture("workday/job.json")

    def handler(request):
        return listing if request.method == "POST" else detail

    [backend, *_] = FakeAts(handler).fetch(WorkdayAdapter(), WORKDAY)

    # the id is the end of the path: the listing has no other one
    assert backend.uid == "workday:acme:R100-1"
    assert backend.title == "Backend Engineer"
    assert backend.location == "Paris, France, Lyon, France"
    assert backend.url == (
        "https://acme.wd3.myworkdayjobs.com/en-US/Careers/job/Paris/"
        "Backend-Engineer_R100-1"
    )
    assert backend.published_at == parse_date("2026-02-03")
    assert backend.description_md == "Build **APIs**"
    # the id of the detail and the requisition repeat what the path already says
    assert backend.extra == {
        "timeType": "Full time",
        "remoteType": "Hybrid",
    }


def test_workday_asks_the_detail_at_the_path_of_the_job(load_fixture):
    listing = load_fixture("workday/jobs.json")
    detail = load_fixture("workday/job.json")
    ats = FakeAts(lambda request: listing if request.method == "POST" else detail)

    ats.fetch(WorkdayAdapter(), WORKDAY)

    assert workday_details(ats) == sorted(
        f"/wday/cxs/acme/Careers{p['externalPath']}" for p in listing["jobPostings"]
    )


def test_workday_lists_by_posting_requests_of_twenty_jobs():
    ats = FakeAts(WorkdayServer([workday_posting(n) for n in range(45)]))
    known = {f"workday:acme:R{n}-1" for n in range(45)}

    jobs = ats.fetch(WorkdayAdapter(), WORKDAY, known=known)

    assert len(jobs) == 45
    queries = sorted(
        (json.loads(r.read()) for r in ats.requests if r.method == "POST"),
        key=lambda query: query["offset"],
    )
    assert [q["offset"] for q in queries] == [0, 20, 40]
    assert {q["limit"] for q in queries} == {20}
    assert {q["searchText"] for q in queries} == {""}
    assert [q["appliedFacets"] for q in queries] == [{}, {}, {}]
    assert ats.requests[0].url.path == "/wday/cxs/acme/Careers/jobs"


def test_workday_job_listed_on_two_pages_is_asked_once():
    postings = [workday_posting(n) for n in (1, 2, 2, 3)]
    ats = FakeAts(WorkdayServer(postings))

    assert len(ats.fetch(WorkdayAdapter(), WORKDAY)) == 3
    assert len(workday_details(ats)) == 3


def test_workday_asks_no_detail_for_a_job_the_listing_location_refuses():
    ats = FakeAts(WorkdayServer([workday_posting(1, "London, United Kingdom")]))

    assert ats.fetch(WorkdayAdapter(), WORKDAY, keep=paris_only) == []
    assert workday_details(ats) == []


def test_workday_asks_the_detail_when_the_listing_says_nothing_of_the_place():
    # "2 Locations" does not say where, and some tenants give no location at all
    postings = [workday_posting(1, "2 Locations"), workday_posting(2, None)]
    ats = FakeAts(WorkdayServer(postings, detail_location="Paris, France"))

    jobs = ats.fetch(WorkdayAdapter(), WORKDAY, keep=paris_only)

    assert sorted(job.job_id for job in jobs) == ["R1-1", "R2-1"]
    assert len(workday_details(ats)) == 2


def test_workday_filters_again_on_the_location_of_the_detail():
    postings = [workday_posting(1, "2 Locations")]
    ats = FakeAts(WorkdayServer(postings, detail_location="London, United Kingdom"))

    assert ats.fetch(WorkdayAdapter(), WORKDAY, keep=paris_only) == []
    assert len(workday_details(ats)) == 1


def test_workday_asks_no_detail_for_a_title_the_search_refuses_whatever_the_place():
    # the title is in the listing: it settles the job even if the place is unknown
    search = SearchFilter(exclude_keywords=["intern"])
    postings = [
        {**workday_posting(1, "2 Locations"), "title": "Software Intern"},
        {**workday_posting(2, None), "title": "Intern, Data"},
        {**workday_posting(3, "Paris, France"), "title": "Intern"},
    ]
    ats = FakeAts(WorkdayServer(postings))

    assert ats.fetch(WorkdayAdapter(), WORKDAY, search=search) == []
    assert workday_details(ats) == []


def test_workday_asks_no_detail_for_a_title_without_the_keywords():
    search = SearchFilter(title_keywords=["engineer"])
    postings = [{**workday_posting(1, "2 Locations"), "title": "Consultant"}]
    ats = FakeAts(WorkdayServer(postings))

    assert ats.fetch(WorkdayAdapter(), WORKDAY, search=search) == []
    assert workday_details(ats) == []


def test_workday_asks_the_detail_of_an_accepted_title_when_the_place_is_unknown():
    search = SearchFilter(title_keywords=["engineer"], exclude_keywords=["intern"])
    postings = [{**workday_posting(1, "2 Locations"), "title": "Data Engineer"}]
    ats = FakeAts(WorkdayServer(postings))

    jobs = ats.fetch(WorkdayAdapter(), WORKDAY, keep=paris_only, search=search)

    assert [job.job_id for job in jobs] == ["R1-1"]
    assert len(workday_details(ats)) == 1


def test_workday_does_not_return_a_stored_job_whose_title_is_now_refused():
    # not returned means gone: the store deletes it
    search = SearchFilter(exclude_keywords=["intern"])
    postings = [{**workday_posting(1, "2 Locations"), "title": "Intern"}]
    ats = FakeAts(WorkdayServer(postings))

    jobs = ats.fetch(
        WorkdayAdapter(), WORKDAY, known={"workday:acme:R1-1"}, search=search
    )

    assert jobs == []


def test_workday_asks_no_detail_for_a_job_already_stored():
    postings = [workday_posting(1), workday_posting(2)]
    ats = FakeAts(WorkdayServer(postings))

    jobs = ats.fetch(WorkdayAdapter(), WORKDAY, known={"workday:acme:R1-1"})

    stored = next(job for job in jobs if job.job_id == "R1-1")
    assert stored.description_md is None
    assert stored.location == "Paris, France"
    # the listing has no external URL: the public page is built from the path
    assert (
        stored.url == "https://acme.wd3.myworkdayjobs.com/Careers/job/Paris/Job-1_R1-1"
    )
    assert len(workday_details(ats)) == 1


def test_workday_job_without_a_title_has_none():
    # the search drops such a job before the parse: the parse alone must not fail
    posting = workday_posting(1)
    del posting["title"]

    job = WorkdayAdapter.parse(
        posting, WORKDAY, lambda job: True, known={"workday:acme:R1-1"}
    )

    assert job is not None
    assert job.title is None


def test_workday_listing_without_jobs_gives_no_job():
    ats = FakeAts(WorkdayServer([]))

    assert ats.fetch(WorkdayAdapter(), WORKDAY) == []
    assert len(ats.requests) == 1


def test_workday_says_when_the_listing_is_capped(caplog):
    caplog.set_level(logging.WARNING, logger="jobfinder.adapters.workday")
    ats = FakeAts(WorkdayServer([workday_posting(n) for n in range(2000)]))

    ats.fetch(WorkdayAdapter(), WORKDAY, keep=refuse_all)

    assert "workday/acme : listing capped at 2000 jobs" in caplog.text
    assert len([r for r in ats.requests if r.method == "POST"]) == 100


def test_workday_does_not_say_it_when_the_listing_is_not_capped(caplog):
    caplog.set_level(logging.INFO, logger="jobfinder.adapters.workday")
    ats = FakeAts(WorkdayServer([workday_posting(n) for n in range(30)]))

    ats.fetch(WorkdayAdapter(), WORKDAY, keep=refuse_all)

    assert "capped" not in caplog.text


def test_workday_failing_detail_is_an_error_not_a_missing_job():
    server = WorkdayServer([workday_posting(1)])

    def handler(request):
        return server(request) if request.method == "POST" else httpx.Response(500)

    with pytest.raises(httpx.HTTPStatusError):
        FakeAts(handler).fetch(WorkdayAdapter(), WORKDAY)

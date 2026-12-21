"""The filter by country, asked to the ATS that can do it (checked on the real ones):
SmartRecruiters (`country=fr`), Eightfold (`location=France`) and Workday (the id of
a value of the country facet). One request, paginated, for each country; no country
in the config is one pass without filter, as before.

The servers are those of `test_adapters_detail`, made to answer by country."""

import json
import logging

import httpx
import pytest
from fakes import FakeAts
from test_adapters_detail import (
    EIGHTFOLD,
    SMARTRECRUITERS,
    WORKDAY,
    EightfoldServer,
    SmartRecruitersServer,
    WorkdayServer,
    eightfold_position,
    smartrecruiters_posting,
    workday_posting,
)

from jobfinder.adapters.eightfold import EightfoldAdapter
from jobfinder.adapters.smartrecruiters import SmartRecruitersAdapter
from jobfinder.adapters.workday import (
    WorkdayAdapter,
    _country_facet,
    _facet_value_id,
)
from jobfinder.countries import Country

FRANCE = Country("FR", "France", frozenset({"france", "french republic"}))
BELGIUM = Country("BE", "Belgium", frozenset({"belgium"}))
USA = Country(
    "US", "United States", frozenset({"united states", "united states of america"})
)
TURKEY = Country("TR", "Türkiye", frozenset({"turkey", "turkiye"}))


def ids(jobs) -> list[str]:
    return sorted(job.job_id for job in jobs)


# ---------------------------------------------------------------------
# SmartRecruiters: `country=<alpha-2 in lower case>`
# ---------------------------------------------------------------------


class SmartRecruitersByCountry(SmartRecruitersServer):
    """`by_country` maps a lower-case alpha-2 code to the postings of the country;
    a listing without `country` has them all."""

    def __init__(self, by_country: dict[str, list[dict]]):
        everything = {p["id"]: p for ps in by_country.values() for p in ps}
        super().__init__(list(everything.values()))
        self.by_country = by_country

    def __call__(self, request: httpx.Request):
        params = request.url.params
        if request.url.path.endswith("/postings") and "country" in params:
            postings = self.by_country.get(params["country"], [])
            offset, limit = int(params["offset"]), int(params["limit"])
            return {
                "totalFound": len(postings),
                "content": postings[offset : offset + limit],
            }
        return super().__call__(request)


def listings(ats: FakeAts) -> list[httpx.Request]:
    return [r for r in ats.requests if r.url.path.endswith("/postings")]


def test_smartrecruiters_without_countries_asks_for_no_country():
    server = SmartRecruitersByCountry({"fr": [smartrecruiters_posting("1")]})
    ats = FakeAts(server)

    jobs = ats.fetch(SmartRecruitersAdapter(), SMARTRECRUITERS)

    assert ids(jobs) == ["1"]
    assert all("country" not in r.url.params for r in listings(ats))
    assert len(listings(ats)) == 1


def test_smartrecruiters_asks_each_country_by_its_alpha_2_code_in_lower_case():
    server = SmartRecruitersByCountry(
        {"fr": [smartrecruiters_posting("1")], "be": [smartrecruiters_posting("2")]}
    )
    ats = FakeAts(server)

    jobs = ats.fetch(
        SmartRecruitersAdapter(), SMARTRECRUITERS, countries=(FRANCE, BELGIUM)
    )

    assert ids(jobs) == ["1", "2"]
    assert sorted(r.url.params["country"] for r in listings(ats)) == ["be", "fr"]


def test_smartrecruiters_reads_every_page_of_each_country(monkeypatch):
    monkeypatch.setattr(SmartRecruitersAdapter, "page_size", 2)
    server = SmartRecruitersByCountry(
        {
            "fr": [smartrecruiters_posting(str(n)) for n in (1, 2, 3)],
            "be": [smartrecruiters_posting("4")],
        }
    )
    ats = FakeAts(server)

    jobs = ats.fetch(
        SmartRecruitersAdapter(), SMARTRECRUITERS, countries=(FRANCE, BELGIUM)
    )

    assert ids(jobs) == ["1", "2", "3", "4"]
    asked = sorted(
        (r.url.params["country"], r.url.params["offset"]) for r in listings(ats)
    )
    assert asked == [("be", "0"), ("fr", "0"), ("fr", "2")]


def test_smartrecruiters_job_listed_for_two_countries_is_returned_and_asked_once():
    shared = smartrecruiters_posting("1")
    server = SmartRecruitersByCountry({"fr": [shared], "be": [shared]})
    ats = FakeAts(server)

    jobs = ats.fetch(
        SmartRecruitersAdapter(), SMARTRECRUITERS, countries=(FRANCE, BELGIUM)
    )

    assert ids(jobs) == ["1"]
    details = [r for r in ats.requests if not r.url.path.endswith("/postings")]
    assert len(details) == 1


def test_smartrecruiters_country_without_job_gives_none():
    server = SmartRecruitersByCountry({"fr": [smartrecruiters_posting("1")]})

    jobs = FakeAts(server).fetch(
        SmartRecruitersAdapter(), SMARTRECRUITERS, countries=(BELGIUM,)
    )

    assert jobs == []


def test_smartrecruiters_failing_country_is_an_error_not_a_missing_country():
    server = SmartRecruitersByCountry({"fr": [smartrecruiters_posting("1")]})

    def handler(request):
        if request.url.params.get("country") == "be":
            return httpx.Response(500)
        return server(request)

    with pytest.raises(httpx.HTTPStatusError):
        FakeAts(handler).fetch(
            SmartRecruitersAdapter(), SMARTRECRUITERS, countries=(FRANCE, BELGIUM)
        )


# ---------------------------------------------------------------------
# Eightfold: `location=<English name>`
# ---------------------------------------------------------------------


class EightfoldByLocation(EightfoldServer):
    """`by_location` maps the name of a country to its positions; a listing without
    `location` has them all."""

    def __init__(self, by_location: dict[str, list[dict]], size: int = 2):
        everything = {p["id"]: p for ps in by_location.values() for p in ps}
        super().__init__(list(everything.values()), size)
        self.by_location = by_location

    def __call__(self, request: httpx.Request):
        params = request.url.params
        if request.url.path.endswith("/search") and "location" in params:
            positions = self.by_location.get(params["location"], [])
            start = int(params["start"])
            page = positions[start : start + self.size]
            return {"data": {"count": len(positions), "positions": page}}
        return super().__call__(request)


def searches(ats: FakeAts) -> list[httpx.Request]:
    return [r for r in ats.requests if r.url.path.endswith("/search")]


def test_eightfold_without_countries_asks_for_no_location():
    server = EightfoldByLocation({"France": [eightfold_position(1)]})
    ats = FakeAts(server)

    jobs = ats.fetch(EightfoldAdapter(), EIGHTFOLD)

    assert ids(jobs) == ["1"]
    assert all("location" not in r.url.params for r in searches(ats))
    assert len(searches(ats)) == 1


def test_eightfold_asks_each_country_by_its_english_name():
    server = EightfoldByLocation(
        {"France": [eightfold_position(1)], "United States": [eightfold_position(2)]}
    )
    ats = FakeAts(server)

    jobs = ats.fetch(EightfoldAdapter(), EIGHTFOLD, countries=(FRANCE, USA))

    assert ids(jobs) == ["1", "2"]
    assert sorted(r.url.params["location"] for r in searches(ats)) == [
        "France",
        "United States",
    ]
    # the domain of the company goes with every request, the country too
    assert {r.url.params["domain"] for r in ats.requests} == {"acme.com"}


def test_eightfold_reads_every_page_of_each_country():
    server = EightfoldByLocation(
        {
            "France": [eightfold_position(n) for n in (1, 2, 3)],
            "Belgium": [eightfold_position(4)],
        },
        size=2,
    )
    ats = FakeAts(server)

    jobs = ats.fetch(EightfoldAdapter(), EIGHTFOLD, countries=(FRANCE, BELGIUM))

    assert ids(jobs) == ["1", "2", "3", "4"]
    asked = sorted(
        (r.url.params["location"], r.url.params["start"]) for r in searches(ats)
    )
    assert asked == [("Belgium", "0"), ("France", "0"), ("France", "2")]


def test_eightfold_job_listed_for_two_countries_is_returned_and_asked_once():
    shared = eightfold_position(1)
    server = EightfoldByLocation({"France": [shared], "Belgium": [shared]})
    ats = FakeAts(server)

    jobs = ats.fetch(EightfoldAdapter(), EIGHTFOLD, countries=(FRANCE, BELGIUM))

    assert ids(jobs) == ["1"]
    details = [r for r in ats.requests if r.url.path.endswith("/position_details")]
    assert len(details) == 1


def test_eightfold_failing_country_is_an_error_not_a_missing_country():
    server = EightfoldByLocation({"France": [eightfold_position(1)]})

    def handler(request):
        if request.url.params.get("location") == "Belgium":
            return httpx.Response(500)
        return server(request)

    with pytest.raises(httpx.HTTPStatusError):
        FakeAts(handler).fetch(
            EightfoldAdapter(), EIGHTFOLD, countries=(FRANCE, BELGIUM)
        )


# ---------------------------------------------------------------------
# Workday: the id of a value of the country facet, whose parameter differs by tenant
# ---------------------------------------------------------------------


def facets_of(load_fixture, fixture: str) -> list[dict]:
    return load_fixture(f"workday/{fixture}")["facets"]


NESTED = "jobs_country_facet_nested.json"  # locationMainGroup / locationCountry
TOP_LEVEL = "jobs_country_facet_top_level.json"  # Country
ODD_PARAMETER = "jobs_country_facet_odd_parameter.json"  # a
NO_COUNTRY = "jobs_no_country_facet.json"  # sites only

WITH_COUNTRY_FACET = [
    (NESTED, "locationCountry"),
    (TOP_LEVEL, "Country"),
    (ODD_PARAMETER, "a"),
]


def test_workday_finds_the_country_facet_whatever_its_parameter_and_place(
    load_fixture,
):
    found = {
        fixture: _country_facet(facets_of(load_fixture, fixture))["facetParameter"]
        for fixture, _ in WITH_COUNTRY_FACET
    }

    assert found == dict(WITH_COUNTRY_FACET)


def test_workday_tenant_without_a_country_facet_has_none(load_fixture):
    assert _country_facet(facets_of(load_fixture, NO_COUNTRY)) is None


def test_workday_does_not_take_the_places_for_the_countries(load_fixture):
    # `Locations` and `Region/State/Province` are facets of places, not of countries
    facets = facets_of(load_fixture, ODD_PARAMETER)

    assert _country_facet(facets)["descriptor"] == "Country"


@pytest.mark.parametrize(
    ("country", "value_id"),
    [
        (FRANCE, "id-fr"),
        (USA, "id-us"),  # the tenant says "United States of America"
        (TURKEY, "id-tr"),  # the tenant says "Türkiye": the accent is ignored
    ],
)
def test_workday_finds_the_value_of_a_country_by_any_of_its_spellings(
    load_fixture, country, value_id
):
    facet = _country_facet(facets_of(load_fixture, NESTED))

    assert _facet_value_id(facet, country) == value_id


def test_workday_country_the_tenant_has_no_job_in_has_no_value(load_fixture):
    facet = _country_facet(facets_of(load_fixture, NESTED))
    japan = Country("JP", "Japan", frozenset({"japan"}))

    assert _facet_value_id(facet, japan) is None


class WorkdayByCountry(WorkdayServer):
    """A tenant with a country facet: the first page of a listing says the `facets`;
    `by_value` maps the id of a value to its postings, a listing that applies none
    has them all."""

    def __init__(self, facets: list[dict], param: str, by_value: dict[str, list[dict]]):
        everything = {p["externalPath"]: p for ps in by_value.values() for p in ps}
        super().__init__(list(everything.values()))
        self.facets = facets
        self.param = param
        self.by_value = by_value

    def __call__(self, request: httpx.Request):
        if request.method != "POST":
            return super().__call__(request)
        query = json.loads(request.read())
        applied = query["appliedFacets"]
        if applied:
            assert list(applied) == [self.param]
            (value_id,) = applied[self.param]
            postings = self.by_value.get(value_id, [])
        else:
            postings = self.postings
        offset, limit = query["offset"], query["limit"]
        answer = {
            "total": len(postings) if offset == 0 else 0,
            "jobPostings": postings[offset : offset + limit],
        }
        if offset == 0:
            answer["facets"] = self.facets
        return answer


def queries(ats: FakeAts) -> list[dict]:
    return [json.loads(r.read()) for r in ats.requests if r.method == "POST"]


def applied(ats: FakeAts) -> list[dict]:
    return sorted(
        (q["appliedFacets"] for q in queries(ats) if q["appliedFacets"]),
        key=lambda facets: json.dumps(facets),
    )


@pytest.mark.parametrize(("fixture", "param"), WITH_COUNTRY_FACET)
def test_workday_asks_the_value_of_each_country_in_the_facet_of_the_tenant(
    load_fixture, fixture, param
):
    server = WorkdayByCountry(
        facets_of(load_fixture, fixture),
        param,
        {"id-fr": [workday_posting(1)], "id-be": [workday_posting(2)]},
    )
    ats = FakeAts(server)

    jobs = ats.fetch(WorkdayAdapter(), WORKDAY, countries=(FRANCE, BELGIUM))

    assert ids(jobs) == ["R1-1", "R2-1"]
    assert applied(ats) == [{param: ["id-be"]}, {param: ["id-fr"]}]


def test_workday_reads_the_facets_in_the_first_page_of_the_unfiltered_listing(
    load_fixture,
):
    server = WorkdayByCountry(
        facets_of(load_fixture, NESTED),
        "locationCountry",
        {"id-fr": [workday_posting(1)]},
    )
    ats = FakeAts(server)

    ats.fetch(WorkdayAdapter(), WORKDAY, countries=(FRANCE,))

    first = queries(ats)[0]
    assert (first["appliedFacets"], first["offset"]) == ({}, 0)


def test_workday_reads_every_page_of_each_country(load_fixture):
    server = WorkdayByCountry(
        facets_of(load_fixture, NESTED),
        "locationCountry",
        {
            "id-fr": [workday_posting(n) for n in range(25)],  # 2 pages
            "id-be": [workday_posting(n) for n in range(100, 103)],  # 1 page
        },
    )
    ats = FakeAts(server)

    jobs = ats.fetch(
        WorkdayAdapter(), WORKDAY, keep=lambda job: True, countries=(FRANCE, BELGIUM)
    )

    assert len(jobs) == 28
    france = [
        q for q in queries(ats) if q["appliedFacets"] == {"locationCountry": ["id-fr"]}
    ]
    assert sorted(q["offset"] for q in france) == [0, 20]


def test_workday_job_listed_for_two_countries_is_returned_and_asked_once(load_fixture):
    shared = workday_posting(1)
    server = WorkdayByCountry(
        facets_of(load_fixture, NESTED),
        "locationCountry",
        {"id-fr": [shared], "id-be": [shared]},
    )
    ats = FakeAts(server)

    jobs = ats.fetch(WorkdayAdapter(), WORKDAY, countries=(FRANCE, BELGIUM))

    assert len(jobs) == 1
    assert len([r for r in ats.requests if r.method == "GET"]) == 1


def test_workday_country_the_tenant_has_no_job_in_is_not_asked(load_fixture):
    server = WorkdayByCountry(
        facets_of(load_fixture, NESTED),
        "locationCountry",
        {"id-fr": [workday_posting(1)]},
    )
    ats = FakeAts(server)
    japan = Country("JP", "Japan", frozenset({"japan"}))

    jobs = ats.fetch(WorkdayAdapter(), WORKDAY, countries=(FRANCE, japan))

    assert len(jobs) == 1
    assert applied(ats) == [{"locationCountry": ["id-fr"]}]


def test_workday_tenant_without_a_country_facet_is_read_whole_with_a_warning(
    load_fixture, caplog
):
    caplog.set_level(logging.WARNING, logger="jobfinder.adapters.workday")
    server = WorkdayByCountry(
        facets_of(load_fixture, NO_COUNTRY),
        "none",
        {"id-fr": [workday_posting(1)], "id-be": [workday_posting(2)]},
    )
    ats = FakeAts(server)

    jobs = ats.fetch(WorkdayAdapter(), WORKDAY, countries=(FRANCE,))

    assert len(jobs) == 2  # the client filter does the work, as without countries
    assert applied(ats) == []
    assert "workday/acme" in caplog.text
    assert "country" in caplog.text


def test_workday_without_countries_reads_the_listing_as_before(load_fixture):
    server = WorkdayByCountry(
        facets_of(load_fixture, NESTED),
        "locationCountry",
        {"id-fr": [workday_posting(1)]},
    )
    ats = FakeAts(server)

    jobs = ats.fetch(WorkdayAdapter(), WORKDAY)

    assert len(jobs) == 1
    assert applied(ats) == []
    assert len(queries(ats)) == 1


def test_workday_failing_country_is_an_error_not_a_missing_country(load_fixture):
    server = WorkdayByCountry(
        facets_of(load_fixture, NESTED),
        "locationCountry",
        {"id-fr": [workday_posting(1)]},
    )

    def handler(request):
        if request.method == "POST" and json.loads(request.read())["appliedFacets"]:
            return httpx.Response(500)
        return server(request)

    with pytest.raises(httpx.HTTPStatusError):
        FakeAts(handler).fetch(WorkdayAdapter(), WORKDAY, countries=(FRANCE,))

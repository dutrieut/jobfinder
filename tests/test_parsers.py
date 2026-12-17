from datetime import UTC, datetime

import pytest

from jobfinder.adapters.ashbyhq import AshbyAdapter
from jobfinder.adapters.greenhouse import GreenhouseAdapter
from jobfinder.adapters.lever import LeverAdapter
from jobfinder.models import Job, Target

ASHBY_TARGET = Target(
    ats="ashbyhq",
    name="Acme",
    slug="acme",
    endpoint="https://api.ashbyhq.com/posting-api/job-board/{slug}",
)

GREENHOUSE_TARGET = Target(
    ats="greenhouse",
    name="Acme",
    slug="acme",
    endpoint="https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
)

LEVER_TARGET = Target(
    ats="lever",
    name="Acme",
    slug="acme",
    endpoint="https://api.lever.co/v0/postings/{slug}",
)


KEEP_ALL = lambda job: True  # noqa: E731
NONE_KNOWN: frozenset[str] = frozenset()


parse_ashbyhq = AshbyAdapter().parse
parse_greenhouse = GreenhouseAdapter().parse
parse_lever = LeverAdapter().parse


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def ashby_job(**overrides) -> Job:
    defaults = {
        "ats": "ashbyhq",
        "company": "Acme",
        "company_slug": "acme",
        "job_id": "a1",
        "title": "Dev",
        "location": "Paris",
        "url": "https://example.com/a1",
        "published_at": None,
        "updated_at": None,
        "description_md": None,
    }
    return Job(**{**defaults, **overrides})


def greenhouse_job(**overrides) -> Job:
    defaults = {
        "ats": "greenhouse",
        "company": "Acme",
        "company_slug": "acme",
        "job_id": "123",
        "title": "Python Developer",
        "location": "Paris",
        "url": "https://example.com/jobs/123",
        "published_at": None,
        "updated_at": None,
        "description_md": None,
    }
    return Job(**{**defaults, **overrides})


def lever_job(**overrides) -> Job:
    defaults = {
        "ats": "lever",
        "company": "Acme",
        "company_slug": "acme",
        "job_id": "l1",
        "title": "Dev",
        "location": "Paris",
        "url": "https://example.com/l1",
        "published_at": utc(2026, 9, 23, 9, 13, 8, 619000),
        "updated_at": None,
        "description_md": "",
    }
    return Job(**{**defaults, **overrides})


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        pytest.param(
            "ashbyhq/single_job.json",
            [
                ashby_job(
                    published_at=utc(2026, 8, 14, 15, 17, 23, 480000),
                    description_md="From **html**",
                )
            ],
            id="html-description-is-converted-to-markdown",
        ),
        pytest.param(
            "ashbyhq/secondary_locations.json",
            [
                ashby_job(
                    location="Paris,London,Berlin",
                    description_md="",
                )
            ],
            id="secondary-locations-are-appended",
        ),
        pytest.param(
            "ashbyhq/html_description_fallback.json",
            [
                ashby_job(
                    description_md="Hello **world**",
                )
            ],
            id="html-description-fallback",
        ),
        pytest.param(
            "ashbyhq/minimal_job.json",
            [ashby_job(description_md="", published_at=None)],
            id="missing-optional-fields-become-none",
        ),
        pytest.param(
            "ashbyhq/empty_board.json",
            [],
            id="empty-board",
        ),
        pytest.param(
            "ashbyhq/mixed_locations.json",
            [
                ashby_job(
                    title="Paris job",
                    description_md="",
                ),
                ashby_job(
                    job_id="a2",
                    title="London job",
                    location="London",
                    url="https://example.com/a2",
                    description_md="",
                ),
            ],
            id="parser-does-not-filter-locations",
        ),
    ],
)
def test_parse_ashbyhq(load_fixture, fixture, expected):
    payload = load_fixture(fixture)

    assert list(parse_ashbyhq(payload, ASHBY_TARGET, KEEP_ALL, NONE_KNOWN)) == expected


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        pytest.param(
            "greenhouse/single_job.json",
            [
                greenhouse_job(
                    published_at=utc(2026, 8, 14, 15, 17, 23),
                    updated_at=utc(2026, 9, 2, 9, 38, 47),
                    description_md="Hello **world**",
                )
            ],
            id="html-description-and-dates",
        ),
        pytest.param(
            "greenhouse/minimal_job.json",
            [greenhouse_job(location=None, url=None, description_md="")],
            id="missing-optional-fields",
        ),
        pytest.param(
            "greenhouse/empty_board.json",
            [],
            id="empty-board",
        ),
        pytest.param(
            "greenhouse/mixed_locations.json",
            [
                greenhouse_job(
                    title="Paris job",
                    url="https://example.com/jobs/123",
                    description_md="One",
                ),
                greenhouse_job(
                    job_id="456",
                    title="London job",
                    location="London",
                    url="https://example.com/jobs/456",
                    description_md="Two",
                ),
            ],
            id="parser-does-not-filter-locations",
        ),
    ],
)
def test_parse_greenhouse(load_fixture, fixture, expected):
    payload = load_fixture(fixture)

    assert (
        list(parse_greenhouse(payload, GREENHOUSE_TARGET, KEEP_ALL, NONE_KNOWN))
        == expected
    )


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        pytest.param(
            "lever/plain_fields.json",
            [
                lever_job(
                    location="Paris,Lyon",
                    description_md="### Perks\n\n- Gym",
                    extra={"categories": {"allLocations": ["Paris", "Lyon"]}},
                )
            ],
            id="plain-fields-are-ignored-and-lists-are-kept",
        ),
        pytest.param(
            "lever/html_fallback.json",
            [
                lever_job(
                    description_md="Intro\n\nBody\n\nFooter",
                    extra={"categories": {"allLocations": ["Paris"]}},
                )
            ],
            id="html-fields-fallback",
        ),
        pytest.param(
            "lever/minimal_posting.json",
            [
                lever_job(
                    location="",
                    url=None,
                    published_at=None,
                    description_md="",
                )
            ],
            id="missing-optional-fields",
        ),
        pytest.param(
            "lever/empty_list.json",
            [],
            id="empty-list",
        ),
        pytest.param(
            "lever/mixed_locations.json",
            [
                lever_job(
                    title="Paris job",
                    published_at=None,
                    description_md="",
                    extra={"categories": {"allLocations": ["Paris"]}},
                ),
                lever_job(
                    job_id="l2",
                    title="London job",
                    location="London",
                    url="https://example.com/l2",
                    published_at=None,
                    description_md="",
                    extra={"categories": {"allLocations": ["London"]}},
                ),
            ],
            id="parser-does-not-filter-locations",
        ),
    ],
)
def test_parse_lever(load_fixture, fixture, expected):
    payload = load_fixture(fixture)

    assert list(parse_lever(payload, LEVER_TARGET, KEEP_ALL, NONE_KNOWN)) == expected


# ---------------------------------------------------------------------
# Postings with missing or null fields
# ---------------------------------------------------------------------


def test_greenhouse_posting_with_a_null_location():
    payload = {"jobs": [{"id": 1, "title": "Dev", "location": None}]}

    [job] = parse_greenhouse(payload, GREENHOUSE_TARGET, KEEP_ALL, NONE_KNOWN)

    assert job.location is None


def test_ashby_posting_without_a_location():
    payload = {"jobs": [{"id": "a1", "title": "Dev"}]}

    [job] = parse_ashbyhq(payload, ASHBY_TARGET, KEEP_ALL, NONE_KNOWN)

    assert job.location is None


def test_ashby_posting_with_only_secondary_locations():
    payload = {
        "jobs": [
            {
                "id": "a1",
                "secondaryLocations": [{"location": "Paris"}, {"location": "Lyon"}],
            }
        ]
    }

    [job] = parse_ashbyhq(payload, ASHBY_TARGET, KEEP_ALL, NONE_KNOWN)

    assert job.location == "Paris,Lyon"


def test_ashby_bad_posting_does_not_break_the_others():
    payload = {
        "jobs": [
            {"id": "a1", "location": "Paris", "secondaryLocations": None},
            {"id": "a2", "location": "Lyon", "secondaryLocations": [{}]},
        ]
    }

    jobs = list(parse_ashbyhq(payload, ASHBY_TARGET, KEEP_ALL, NONE_KNOWN))

    assert [job.location for job in jobs] == ["Paris", "Lyon"]


def test_lever_posting_falls_back_on_the_main_location():
    payload = [{"id": "l1", "categories": {"location": "Paris", "allLocations": []}}]

    [job] = parse_lever(payload, LEVER_TARGET, KEEP_ALL, NONE_KNOWN)

    assert job.location == "Paris"


def test_lever_posting_with_null_categories():
    payload = [{"id": "l1", "categories": None}]

    [job] = parse_lever(payload, LEVER_TARGET, KEEP_ALL, NONE_KNOWN)

    assert job.location == ""


# ---------------------------------------------------------------------
# Filter and known jobs: the description is only built for the jobs kept and new
# ---------------------------------------------------------------------

PARSERS = [
    pytest.param(
        parse_greenhouse,
        GREENHOUSE_TARGET,
        lambda title, content, id_: {
            "jobs": [{"id": id_, "title": title, "content": content}]
        },
        id="greenhouse",
    ),
    pytest.param(
        parse_ashbyhq,
        ASHBY_TARGET,
        lambda title, content, id_: {
            "jobs": [{"id": id_, "title": title, "descriptionHtml": content}]
        },
        id="ashbyhq",
    ),
    pytest.param(
        parse_lever,
        LEVER_TARGET,
        lambda title, content, id_: [
            {"id": id_, "text": title, "description": content}
        ],
        id="lever",
    ),
]


@pytest.mark.parametrize(("parse", "target", "payload"), PARSERS)
def test_a_job_the_filter_refuses_is_not_returned(parse, target, payload):
    jobs = parse(
        payload("Sales", "<p>Hi</p>", "1"),
        target,
        lambda job: job.title != "Sales",
        NONE_KNOWN,
    )

    assert list(jobs) == []


@pytest.mark.parametrize(("parse", "target", "payload"), PARSERS)
def test_the_filter_reads_the_job_before_its_description(parse, target, payload):
    seen = []

    def keep(job):
        seen.append(job)
        return True

    [job] = parse(payload("Dev", "<p>Hi</p>", "1"), target, keep, NONE_KNOWN)

    assert seen[0].title == "Dev"
    assert seen[0].description_md is None
    assert job.description_md == "Hi"


@pytest.mark.parametrize(("parse", "target", "payload"), PARSERS)
def test_a_job_already_stored_is_returned_without_its_description(
    parse, target, payload
):
    uid = f"{target.ats}:acme:1"

    [job] = parse(payload("Dev", "<p>Hi</p>", "1"), target, KEEP_ALL, {uid})

    assert job.uid == uid
    assert job.description_md is None


@pytest.mark.parametrize(("parse", "target", "payload"), PARSERS)
def test_a_new_job_next_to_a_known_one_gets_its_description(parse, target, payload):
    known = {f"{target.ats}:acme:1"}

    [job] = parse(payload("Dev", "<p>Hi</p>", "2"), target, KEEP_ALL, known)

    assert job.description_md == "Hi"


def test_greenhouse_description_is_unescaped_before_it_is_read_as_html():
    # the Greenhouse API gives the HTML of the description escaped
    payload = {
        "jobs": [
            {"id": 1, "content": "&lt;p&gt;Hello &lt;b&gt;you&lt;/b&gt;&lt;/p&gt;"}
        ]
    }

    [job] = parse_greenhouse(payload, GREENHOUSE_TARGET, KEEP_ALL, NONE_KNOWN)

    assert job.description_md == "Hello **you**"


# ---------------------------------------------------------------------
# Extra: what the ATS sends and the parser does not read
# ---------------------------------------------------------------------


def test_greenhouse_keeps_the_keys_it_does_not_read_in_extra(load_fixture):
    payload = load_fixture("greenhouse/extra_fields.json")

    [job] = parse_greenhouse(payload, GREENHOUSE_TARGET, KEEP_ALL, NONE_KNOWN)

    assert job.extra == {
        "requisition_id": "R-42",
        "departments": [{"id": 1, "name": "Engineering"}],
        "offices": [{"id": 2, "name": "Paris", "location": "Paris, France"}],
        "metadata": [{"id": 3, "name": "Remote policy", "value": "Hybrid"}],
    }


def test_ashby_keeps_the_keys_it_does_not_read_in_extra(load_fixture):
    payload = load_fixture("ashbyhq/extra_fields.json")

    [job] = parse_ashbyhq(payload, ASHBY_TARGET, KEEP_ALL, NONE_KNOWN)

    # no descriptionPlain: it repeats the description
    assert job.extra == {
        "isRemote": True,
        "workplaceType": "Remote",
        "department": "Engineering",
        "employmentType": "FullTime",
        "compensation": {"compensationTierSummary": "60K - 80K EUR"},
    }


def test_lever_keeps_the_keys_it_does_not_read_in_extra(load_fixture):
    payload = load_fixture("lever/extra_fields.json")

    [job] = parse_lever(payload, LEVER_TARGET, KEEP_ALL, NONE_KNOWN)

    # no descriptionPlain; categories stays whole, with its team and commitment
    assert job.extra == {
        "categories": {
            "commitment": "Full-time",
            "department": "Engineering",
            "location": "Paris",
            "team": "Backend",
            "allLocations": ["Paris"],
        },
        "workplaceType": "hybrid",
        "country": "FR",
        "salaryRange": {
            "currency": "EUR",
            "interval": "per-year-salary",
            "min": 60000,
            "max": 80000,
        },
    }

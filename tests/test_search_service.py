import asyncio
import sqlite3
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError

from jobfinder import CompaniesConfig, Config
from jobfinder.adapters import ADAPTERS
from jobfinder.errors import ConfigError
from jobfinder.search import SearchService
from jobfinder.search.session import AtsUnavailable

GREENHOUSE_ENDPOINT = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
LEVER_ENDPOINT = "https://api.lever.co/v0/postings/{slug}"


class FakeBoards:
    """Fake ATS servers: maps a URL (without query) to a status and a JSON payload."""

    def __init__(self):
        self.responses: dict[str, tuple[int, object]] = {}
        self.requests: list[httpx.Request] = []
        self.unavailable: set[str] = set()

    def add(self, url: str, payload, status: int = 200) -> None:
        self.responses[url] = (status, payload)

    def make_unavailable(self, url: str) -> None:
        """The session refuses to send this request: its host seems down."""
        self.unavailable.add(url)

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url.copy_with(query=None))
        if url in self.unavailable:  # raised before anything is sent, not recorded
            raise AtsUnavailable(f"{request.url.host} seems down")
        self.requests.append(request)
        status, payload = self.responses[url]
        return httpx.Response(status, json=payload)

    @property
    def requested_urls(self) -> list[str]:
        return sorted(str(r.url.copy_with(query=None)) for r in self.requests)


@pytest.fixture
def boards(monkeypatch, load_fixture):
    fake = FakeBoards()
    fake.add(
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        load_fixture("greenhouse/mixed_locations.json"),
    )
    monkeypatch.setattr(
        "jobfinder.search.service.build_session",
        lambda config: httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)),
    )
    return fake


@pytest.fixture
def config(valid_config_data) -> Config:
    valid_config_data["search"]["title_keywords"] = ["job"]
    return Config.model_validate(valid_config_data)


@pytest.fixture
def companies_config() -> CompaniesConfig:
    return CompaniesConfig.model_validate(
        {"ats": {"greenhouse": [{"name": "Acme", "slug": "acme"}]}}
    )


@pytest.fixture
def make_service(config, companies_config, store):
    def _make(
        config=config,
        companies_config=companies_config,
        ats_name=None,
        company_slug=None,
        dry_run=False,
        store=store,
    ) -> SearchService:
        return SearchService(
            config=config,
            companies_config=companies_config,
            store=store,
            ats_name=ats_name,
            company_slug=company_slug,
            dry_run=dry_run,
        )

    return _make


def search(service: SearchService) -> None:
    asyncio.run(service.search())


def stored_uids(store) -> list[str]:
    return sorted(asyncio.run(store.list_job_uids()))


def config_with(valid_config_data, **search_overrides) -> Config:
    valid_config_data["search"].update(search_overrides)
    return Config.model_validate(valid_config_data)


# ---------------------------------------------------------------------
# What to look for
# ---------------------------------------------------------------------


def test_without_a_search_section_the_search_says_what_to_write(
    valid_config_data, make_service
):
    del valid_config_data["search"]
    config = Config.model_validate(valid_config_data)

    with pytest.raises(ConfigError, match=r"write the `search` section.*edit config"):
        make_service(config=config)


@pytest.fixture
def keyed_config(valid_config_data) -> Config:
    """A config with the ATS whose endpoint needs a key of the company."""
    valid_config_data["ats"] += [
        {
            "name": "workday",
            "endpoint": "https://{slug}.{dc}.myworkdayjobs.com/wday/cxs/{slug}/{site}/jobs",
        },
        {
            "name": "eightfold",
            "endpoint": "https://{slug}.eightfold.ai/api/pcsx/search?domain={domain}",
        },
    ]
    return Config.model_validate(valid_config_data)


def test_a_company_lacking_a_key_of_its_endpoint_fails_before_any_request(
    boards, make_service, keyed_config
):
    companies = CompaniesConfig.model_validate(
        {
            "ats": {
                "workday": [{"name": "Airbus", "slug": "ag", "dc": "wd3"}],
                "eightfold": [{"name": "Microsoft", "slug": "apply"}],
            }
        }
    )

    with pytest.raises(ConfigError) as error:
        make_service(config=keyed_config, companies_config=companies)

    assert "workday company 'ag': missing `site`" in str(error.value)
    assert "eightfold company 'apply': missing `domain`" in str(error.value)
    assert boards.requests == []


def test_a_company_with_the_keys_of_its_endpoint_is_accepted(
    make_service, keyed_config
):
    companies = CompaniesConfig.model_validate(
        {
            "ats": {
                "workday": [{"name": "Airbus", "slug": "ag", "dc": "wd3", "site": "A"}],
                "eightfold": [{"name": "Microsoft", "slug": "a", "domain": "m.com"}],
            }
        }
    )

    make_service(config=keyed_config, companies_config=companies)


# ---------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------


def test_search_saves_the_jobs_matching_the_location(boards, make_service, store):
    search(make_service())

    # Both "Paris" and "London" are configured locations
    assert stored_uids(store) == ["greenhouse:acme:123", "greenhouse:acme:456"]


def test_search_ignores_jobs_outside_the_configured_locations(
    boards, make_service, store, valid_config_data
):
    config = config_with(valid_config_data, locations=["Paris"], title_keywords=["job"])

    search(make_service(config=config))

    assert stored_uids(store) == ["greenhouse:acme:123"]


def test_saved_payload_is_the_parsed_job(boards, make_service, store):
    search(make_service())

    job = asyncio.run(store.get_job("greenhouse:acme:123"))
    assert job.title == "Paris job"
    assert job.company == "Acme"
    assert job.description_md == "One"


def test_search_requests_the_adapter_params(boards, make_service):
    search(make_service())

    [request] = boards.requests
    assert request.url.params["content"] == "true"


def test_search_twice_does_not_duplicate_jobs(boards, make_service, store):
    search(make_service())
    search(make_service())

    assert stored_uids(store) == ["greenhouse:acme:123", "greenhouse:acme:456"]


def test_dry_run_saves_nothing(boards, make_service, store):
    search(make_service(dry_run=True))

    assert stored_uids(store) == []


# ---------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("location", "title", "kept"),
    [
        ("Paris, France", "Backend job", True),
        ("PARIS", "Backend job", True),
        ("Greater Paris Area", "Backend job", True),
        ("Parisian suburbs", "Backend job", False),
        ("Berlin", "Backend job", False),
        ("Paris", "Backend jobs", False),
        ("Paris", "JOB", True),
        ("Paris", "Sales", False),
    ],
)
def test_filter_matches_whole_words_case_insensitively(
    boards, make_service, store, valid_config_data, location, title, kept
):
    boards.add(
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        {"jobs": [{"id": 1, "title": title, "location": {"name": location}}]},
    )
    config = config_with(valid_config_data, locations=["Paris"], title_keywords=["job"])

    search(make_service(config=config))

    assert stored_uids(store) == (["greenhouse:acme:1"] if kept else [])


def test_filter_escapes_regex_characters_of_the_terms(
    boards, make_service, store, valid_config_data
):
    boards.add(
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        {
            "jobs": [
                {"id": 1, "title": "C++ job", "location": {"name": "Paris"}},
                {"id": 2, "title": "C job", "location": {"name": "Paris"}},
            ]
        },
    )
    config = config_with(valid_config_data, title_keywords=["C++"])

    search(make_service(config=config))

    assert stored_uids(store) == ["greenhouse:acme:1"]


# ---------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------


@pytest.fixture
def multi_config(valid_config_data) -> Config:
    valid_config_data["search"]["title_keywords"] = ["job"]
    valid_config_data["ats"] = [
        {"name": "greenhouse", "endpoint": GREENHOUSE_ENDPOINT},
        {"name": "lever", "endpoint": LEVER_ENDPOINT},
        {"name": "unknown-ats", "endpoint": "https://example.com/{slug}"},
    ]
    return Config.model_validate(valid_config_data)


@pytest.fixture
def multi_companies() -> CompaniesConfig:
    return CompaniesConfig.model_validate(
        {
            "ats": {
                "greenhouse": [
                    {"name": "Acme", "slug": "acme"},
                    {"name": "Globex", "slug": "globex"},
                ],
                "lever": [{"name": "Initech", "slug": "initech"}],
                "unknown-ats": [{"name": "Nobody", "slug": "nobody"}],
            }
        }
    )


@pytest.fixture
def multi_boards(boards):
    boards.add("https://boards-api.greenhouse.io/v1/boards/globex/jobs", {"jobs": []})
    boards.add("https://api.lever.co/v0/postings/initech", [])
    return boards


def test_search_requests_every_company_of_supported_ats(
    multi_boards, make_service, multi_config, multi_companies
):
    search(make_service(config=multi_config, companies_config=multi_companies))

    assert multi_boards.requested_urls == [
        "https://api.lever.co/v0/postings/initech",
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        "https://boards-api.greenhouse.io/v1/boards/globex/jobs",
    ]


def test_search_can_be_restricted_to_one_ats(
    multi_boards, make_service, multi_config, multi_companies
):
    search(
        make_service(
            config=multi_config, companies_config=multi_companies, ats_name="lever"
        )
    )

    assert multi_boards.requested_urls == ["https://api.lever.co/v0/postings/initech"]


def test_search_can_be_restricted_to_one_company(
    multi_boards, make_service, multi_config, multi_companies
):
    search(
        make_service(
            config=multi_config, companies_config=multi_companies, company_slug="globex"
        )
    )

    assert multi_boards.requested_urls == [
        "https://boards-api.greenhouse.io/v1/boards/globex/jobs"
    ]


# ---------------------------------------------------------------------
# Expired jobs
# ---------------------------------------------------------------------


def test_job_removed_from_the_board_is_deleted_from_storage(
    boards, make_service, store, load_fixture
):
    search(make_service())
    boards.add(
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        {"jobs": [load_fixture("greenhouse/mixed_locations.json")["jobs"][0]]},
    )

    search(make_service())

    assert stored_uids(store) == ["greenhouse:acme:123"]


def test_expired_jobs_are_kept_when_searching_a_single_company(
    boards, make_service, store
):
    search(make_service())
    boards.add("https://boards-api.greenhouse.io/v1/boards/acme/jobs", {"jobs": []})

    search(make_service(company_slug="acme"))

    assert stored_uids(store) == ["greenhouse:acme:123", "greenhouse:acme:456"]


def test_expired_jobs_are_kept_on_dry_run(boards, make_service, store):
    search(make_service())
    boards.add("https://boards-api.greenhouse.io/v1/boards/acme/jobs", {"jobs": []})

    search(make_service(dry_run=True))

    assert stored_uids(store) == ["greenhouse:acme:123", "greenhouse:acme:456"]


def test_company_answering_an_http_error_does_not_stop_the_others(
    multi_boards, make_service, multi_config, multi_companies, store
):
    multi_boards.add("https://boards-api.greenhouse.io/v1/boards/globex/jobs", {}, 500)

    search(make_service(config=multi_config, companies_config=multi_companies))

    assert stored_uids(store) == ["greenhouse:acme:123", "greenhouse:acme:456"]


def test_company_with_an_unparsable_payload_does_not_stop_the_others(
    multi_boards, make_service, multi_config, multi_companies, store
):
    multi_boards.add(
        "https://boards-api.greenhouse.io/v1/boards/globex/jobs",
        {"jobs": [{"title": "job without id"}]},
    )

    search(make_service(config=multi_config, companies_config=multi_companies))

    assert stored_uids(store) == ["greenhouse:acme:123", "greenhouse:acme:456"]


def test_company_with_a_null_location_does_not_stop_the_others(
    multi_boards, make_service, multi_config, multi_companies, store
):
    multi_boards.add(
        "https://boards-api.greenhouse.io/v1/boards/globex/jobs",
        {"jobs": [{"id": 1, "title": "job", "location": None}]},
    )

    search(make_service(config=multi_config, companies_config=multi_companies))

    assert stored_uids(store) == ["greenhouse:acme:123", "greenhouse:acme:456"]


# ---------------------------------------------------------------------
# Use of the store
# ---------------------------------------------------------------------

WRITES = {"add_jobs", "delete_jobs", "put_score"}


def test_new_jobs_are_added_in_a_single_call_in_the_order_received(
    boards, make_service, recording_store
):
    search(make_service(store=recording_store))

    [(args, kwargs)] = recording_store.calls_to("add_jobs")
    jobs = args[0] if args else kwargs["jobs"]
    assert [job.uid for job in jobs] == ["greenhouse:acme:123", "greenhouse:acme:456"]


def test_search_reports_the_new_jobs(boards, make_service):
    first = asyncio.run(make_service().search())
    second = asyncio.run(make_service().search())

    assert [job.uid for job in first.new_jobs] == [
        "greenhouse:acme:123",
        "greenhouse:acme:456",
    ]
    assert second.new_jobs == []
    assert (first.total, first.failed, first.skipped) == (1, [], [])


def test_dry_run_does_not_write_to_the_store(boards, make_service, recording_store):
    search(make_service(dry_run=True, store=recording_store))

    assert not WRITES & set(recording_store.names())


def test_expired_jobs_are_deleted_in_a_single_call(
    boards, make_service, recording_store, load_fixture
):
    search(make_service(store=recording_store))
    boards.add(
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        {"jobs": [load_fixture("greenhouse/mixed_locations.json")["jobs"][0]]},
    )
    recording_store.calls.clear()

    search(make_service(store=recording_store))

    [(args, kwargs)] = recording_store.calls_to("delete_jobs")
    uids = args[0] if args else kwargs["uids"]
    assert set(uids) == {"greenhouse:acme:456"}


def test_stored_jobs_are_loaded_once_to_clean(boards, make_service, recording_store):
    search(make_service(store=recording_store))
    recording_store.calls.clear()

    search(make_service(store=recording_store))

    assert recording_store.names().count("list_jobs_with_scores") == 1
    assert not {"get_job", "top_scored"} & set(recording_store.names())


def test_targeted_search_does_not_delete_anything(
    boards, make_service, recording_store
):
    search(make_service(store=recording_store))
    boards.add("https://boards-api.greenhouse.io/v1/boards/acme/jobs", {"jobs": []})
    recording_store.calls.clear()

    search(make_service(company_slug="acme", store=recording_store))

    assert "delete_jobs" not in recording_store.names()


# ---------------------------------------------------------------------
# Liked and applied jobs that left the board
# ---------------------------------------------------------------------

BOARD = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
GONE = "greenhouse:acme:456"
KEPT = "greenhouse:acme:123"


@pytest.fixture
def only_first_job(boards, load_fixture):
    """Makes the board list only the first job (`KEPT`) from now on."""

    def remove() -> None:
        boards.add(
            BOARD,
            {"jobs": [load_fixture("greenhouse/mixed_locations.json")["jobs"][0]]},
        )

    return remove


def entry(store, uid: str):
    return asyncio.run(store.list_jobs_with_scores(uid))[0]


def mark(store, uid: str, kind: str) -> None:
    now = datetime.now(UTC)
    asyncio.run(getattr(store, f"set_{kind}")(uid, now))


@pytest.mark.parametrize("kind", ["liked", "applied"])
def test_marked_job_removed_from_the_board_is_expired_not_deleted(
    make_service, store, only_first_job, kind
):
    search(make_service(store=store))
    mark(store, GONE, kind)
    only_first_job()

    search(make_service(store=store))

    assert stored_uids(store) == [KEPT, GONE]
    assert entry(store, GONE).expired_at is not None
    assert entry(store, KEPT).expired_at is None


def test_unmarked_job_removed_from_the_board_is_still_deleted(
    make_service, store, only_first_job
):
    search(make_service(store=store))
    only_first_job()

    search(make_service(store=store))

    assert stored_uids(store) == [KEPT]


def test_the_expiration_date_is_not_renewed_by_later_searches(
    make_service, store, only_first_job
):
    search(make_service(store=store))
    mark(store, GONE, "liked")
    only_first_job()
    search(make_service(store=store))
    first = entry(store, GONE).expired_at

    search(make_service(store=store))

    assert entry(store, GONE).expired_at == first


def test_expired_job_listed_again_is_restored(
    boards, make_service, store, only_first_job, load_fixture
):
    search(make_service(store=store))
    mark(store, GONE, "liked")
    only_first_job()
    search(make_service(store=store))
    boards.add(BOARD, load_fixture("greenhouse/mixed_locations.json"))

    search(make_service(store=store))

    restored = entry(store, GONE)
    assert restored.expired_at is None
    assert restored.liked_at is not None


def test_expired_job_whose_marks_were_removed_is_deleted(
    make_service, store, only_first_job
):
    search(make_service(store=store))
    mark(store, GONE, "liked")
    only_first_job()
    search(make_service(store=store))
    asyncio.run(store.set_liked(GONE, None))

    search(make_service(store=store))

    assert stored_uids(store) == [KEPT]


def test_dry_run_does_not_expire_nor_restore(
    boards, make_service, store, only_first_job, load_fixture
):
    search(make_service(store=store))
    mark(store, GONE, "liked")
    only_first_job()

    search(make_service(store=store, dry_run=True))
    assert entry(store, GONE).expired_at is None

    search(make_service(store=store))
    boards.add(BOARD, load_fixture("greenhouse/mixed_locations.json"))
    search(make_service(store=store, dry_run=True))
    assert entry(store, GONE).expired_at is not None


def test_targeted_search_restores_but_does_not_expire(
    boards, make_service, store, only_first_job, load_fixture
):
    search(make_service(store=store))
    mark(store, GONE, "liked")
    only_first_job()

    search(make_service(store=store, company_slug="acme"))
    assert entry(store, GONE).expired_at is None

    search(make_service(store=store))
    boards.add(BOARD, load_fixture("greenhouse/mixed_locations.json"))
    search(make_service(store=store, company_slug="acme"))
    assert entry(store, GONE).expired_at is None


def test_failing_company_leaves_marked_jobs_alone(boards, make_service, store):
    search(make_service(store=store))
    mark(store, GONE, "liked")
    boards.add(BOARD, {}, status=500)

    search(make_service(store=store))

    assert stored_uids(store) == [KEPT, GONE]
    assert entry(store, GONE).expired_at is None


def test_job_deleted_meanwhile_does_not_stop_the_search(
    make_service, store, only_first_job, monkeypatch, caplog
):
    search(make_service(store=store))
    mark(store, GONE, "liked")
    only_first_job()

    async def deleted(uid, expired_at):
        raise KeyError(uid)

    monkeypatch.setattr(store, "set_expired", deleted)

    with caplog.at_level("WARNING"):
        search(make_service(store=store))

    assert f"{GONE} : job deleted meanwhile" in caplog.text


# ---------------------------------------------------------------------
# An ATS that seems down
# ---------------------------------------------------------------------

GLOBEX = "https://boards-api.greenhouse.io/v1/boards/globex/jobs"
GLOBEX_JOB = "greenhouse:globex:123"
INITECH = "https://api.lever.co/v0/postings/initech"


def test_company_of_an_ats_that_seems_down_is_skipped_not_requested(
    multi_boards, make_service, multi_config, multi_companies, store, caplog
):
    multi_boards.make_unavailable(GLOBEX)

    with caplog.at_level("INFO"):
        search(make_service(config=multi_config, companies_config=multi_companies))

    assert GLOBEX not in multi_boards.requested_urls
    assert "greenhouse/globex : skipped, ATS looks down" in caplog.text
    assert stored_uids(store) == [KEPT, GONE]  # the others went on


def test_skipped_company_leaves_its_stored_jobs_alone(
    multi_boards, make_service, multi_config, multi_companies, store, load_fixture
):
    multi_boards.add(GLOBEX, load_fixture("greenhouse/mixed_locations.json"))
    everything = {"config": multi_config, "companies_config": multi_companies}
    search(make_service(**everything))
    stored = stored_uids(store)
    assert GLOBEX_JOB in stored
    mark(store, GLOBEX_JOB, "liked")
    multi_boards.make_unavailable(GLOBEX)

    search(make_service(**everything))

    assert stored_uids(store) == stored
    assert entry(store, GLOBEX_JOB).expired_at is None


def test_the_summary_counts_failed_and_skipped_companies_apart(
    multi_boards, make_service, multi_config, multi_companies, caplog
):
    multi_boards.make_unavailable(GLOBEX)
    multi_boards.add(INITECH, [], status=500)

    with caplog.at_level("INFO"):
        search(make_service(config=multi_config, companies_config=multi_companies))

    assert (
        "Summary: 2 new offer(s), 1 target(s) failed, 1 target(s) skipped"
        in caplog.text
    )


def test_the_report_names_the_failed_and_the_skipped_companies(
    multi_boards, make_service, multi_config, multi_companies
):
    multi_boards.make_unavailable(GLOBEX)
    multi_boards.add(INITECH, [], status=500)
    service = make_service(config=multi_config, companies_config=multi_companies)

    report = asyncio.run(service.search())

    assert [(t.ats, t.slug) for t in report.failed] == [("lever", "initech")]
    assert [(t.ats, t.slug) for t in report.skipped] == [("greenhouse", "globex")]
    assert report.total == 3
    assert len(report.new_jobs) == 2


def test_progress_is_reported_from_zero_to_the_number_of_companies(
    multi_boards, make_service, multi_config, multi_companies
):
    calls = []
    service = make_service(config=multi_config, companies_config=multi_companies)

    asyncio.run(service.search(on_progress=lambda done, total: calls.append(done)))

    assert calls == [0, 1, 2, 3]  # the company of an unsupported ATS is not counted


def test_failed_and_skipped_companies_count_as_handled(
    multi_boards, make_service, multi_config, multi_companies
):
    multi_boards.make_unavailable(GLOBEX)
    multi_boards.add(INITECH, [], status=500)
    calls = []
    service = make_service(config=multi_config, companies_config=multi_companies)

    asyncio.run(service.search(on_progress=lambda *progress: calls.append(progress)))

    assert calls[0] == (0, 3)
    assert calls[-1] == (3, 3)


def test_a_search_without_companies_reports_zero_of_zero(boards, make_service, config):
    calls = []
    nobody = CompaniesConfig.model_validate({"ats": {"greenhouse": []}})

    report = asyncio.run(
        make_service(companies_config=nobody).search(
            on_progress=lambda *progress: calls.append(progress)
        )
    )

    assert calls == [(0, 0)]
    assert report.total == 0


def test_ats_failing_for_enough_companies_is_not_queried_any_more(
    monkeypatch, make_service, valid_config_data, caplog
):
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path.rsplit("/", 1)[1])
        return httpx.Response(504)

    # the real session, over a fake network
    monkeypatch.setattr(
        "jobfinder.search.session.httpx.AsyncHTTPTransport",
        lambda: httpx.MockTransport(handler),
    )
    valid_config_data["search"]["title_keywords"] = ["job"]
    valid_config_data["ats"] = [{"name": "lever", "endpoint": LEVER_ENDPOINT}]
    valid_config_data["http"]["max_async_requests"] = 1  # a deterministic order
    valid_config_data["http"]["retry"]["number"] = 0
    valid_config_data["http"]["ats_max_failures"] = 3
    companies = CompaniesConfig.model_validate(
        {"ats": {"lever": [{"name": slug, "slug": slug} for slug in "abcde"]}}
    )
    service = make_service(
        config=Config.model_validate(valid_config_data), companies_config=companies
    )

    with caplog.at_level("INFO"):
        search(service)

    assert requested == ["a", "b", "c"]
    assert (
        "Summary: 0 new offer(s), 3 target(s) failed, 2 target(s) skipped"
        in caplog.text
    )


# ---------------------------------------------------------------------
# Descriptions
# ---------------------------------------------------------------------


def test_the_description_is_stored_as_markdown(boards, make_service, store):
    search(make_service())

    jobs = {
        uid: asyncio.run(store.get_job(uid))
        for uid in ("greenhouse:acme:123", "greenhouse:acme:456")
    }
    assert [j.description_md for j in jobs.values()] == ["One", "Two"]


def test_a_dry_run_reports_only_the_new_jobs(boards, make_service):
    search(make_service(company_slug="acme"))

    report = asyncio.run(make_service(dry_run=True).search())

    assert report.new_jobs == []


# ---------------------------------------------------------------------
# Countries
# ---------------------------------------------------------------------


class RecordingAdapter:
    """Reads nothing; keeps the context of each fetch."""

    params = None

    def __init__(self):
        self.contexts = []

    async def fetch(self, ctx):
        self.contexts.append(ctx)
        return []


@pytest.fixture
def recording(monkeypatch, boards):
    adapter = RecordingAdapter()
    monkeypatch.setitem(ADAPTERS, "greenhouse", adapter)
    return adapter


def test_the_adapters_get_the_countries_of_the_config_once_each(
    recording, valid_config_data, make_service
):
    config = config_with(valid_config_data, countries=["France", "FR", "South Korea"])

    search(make_service(config=config))

    (ctx,) = recording.contexts
    assert [c.alpha_2 for c in ctx.countries] == ["FR", "KR"]


def test_without_countries_the_adapters_get_none(recording, make_service):
    search(make_service())

    assert recording.contexts[0].countries == ()


def test_an_unknown_country_stops_the_search_before_any_request(
    boards, valid_config_data
):
    with pytest.raises(ValidationError, match="Narnia"):
        config_with(valid_config_data, countries=["Narnia"])

    assert boards.requests == []


# ---------------------------------------------------------------------
# Unreadable stored jobs
# ---------------------------------------------------------------------


def corrupt(store, uid: str) -> None:
    conn = sqlite3.connect(store._path)
    conn.execute("UPDATE jobs SET data = '{not json' WHERE uid = ?", (uid,))
    conn.commit()
    conn.close()


def test_an_unreadable_stored_job_is_deleted_then_stored_again(
    boards, make_service, store
):
    search(make_service())
    corrupt(store, "greenhouse:acme:123")

    search(make_service())
    assert stored_uids(store) == ["greenhouse:acme:456"]

    search(make_service())
    assert stored_uids(store) == ["greenhouse:acme:123", "greenhouse:acme:456"]
    job = asyncio.run(store.get_job("greenhouse:acme:123"))
    assert job.description_md == "One"


def test_an_unreadable_job_of_a_company_not_searched_is_deleted_too(
    boards, make_service, store
):
    search(make_service())
    corrupt(store, "greenhouse:acme:123")

    search(make_service(company_slug="other"))

    assert stored_uids(store) == ["greenhouse:acme:456"]


def test_dry_run_keeps_the_unreadable_jobs(boards, make_service, store):
    search(make_service())
    corrupt(store, "greenhouse:acme:123")

    search(make_service(dry_run=True))

    assert stored_uids(store) == ["greenhouse:acme:123", "greenhouse:acme:456"]

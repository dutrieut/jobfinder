from datetime import UTC, datetime

import pytest

from jobfinder import load_companies_config
from jobfinder.job_query import JobFilter, company_tags, select_jobs
from jobfinder.storage import StoredJob

NOW = datetime(2026, 9, 1, tzinfo=UTC)


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


@pytest.fixture
def entries(make_job):
    """Four jobs: scored 80 (liked), scored 40, rejected (null value), unscored."""
    return {
        "python": StoredJob(
            job=make_job(
                job_id="1", title="Python Developer", published_at=utc(2026, 8, 14)
            ),
            score={"value": 80.0},
            liked_at=NOW,
        ),
        "go": StoredJob(
            job=make_job(
                job_id="2",
                company="Globex",
                company_slug="globex",
                title="Go Engineer",
                published_at=utc(2026, 9, 1),
            ),
            score={"value": 40.0},
            applied_at=NOW,
        ),
        "rejected": StoredJob(
            job=make_job(
                job_id="3", title="Cobol Maintainer", published_at=utc(2026, 8, 30)
            ),
            score={"value": None},
            expired_at=NOW,
        ),
        "unscored": StoredJob(
            job=make_job(
                job_id="4", title="Rust Engineer", published_at=utc(2026, 7, 1)
            ),
            score=None,
        ),
    }


def ids(selected) -> list[str]:
    return [s.job.job_id for s in selected]


def test_no_filter_keeps_everything_best_score_first(entries):
    # score order: 80, 40, then the jobs without a value by recency
    assert ids(select_jobs(entries.values())) == ["1", "2", "3", "4"]


def test_sort_by_publication_date(entries):
    assert ids(select_jobs(entries.values(), sort="published")) == ["2", "3", "1", "4"]


@pytest.mark.parametrize(
    ("job_filter", "expected"),
    [
        pytest.param(JobFilter(q="engineer"), ["2", "4"], id="title"),
        pytest.param(JobFilter(q="GLOBEX"), ["2"], id="company-name"),
        pytest.param(JobFilter(company="globex"), ["2"], id="company-slug"),
        pytest.param(JobFilter(ats="lever"), [], id="ats"),
        pytest.param(JobFilter(scored=True), ["1", "2", "3"], id="scored"),
        pytest.param(JobFilter(scored=False), ["4"], id="not-scored"),
        pytest.param(JobFilter(liked=True), ["1"], id="liked"),
        pytest.param(JobFilter(applied=True), ["2"], id="applied"),
        pytest.param(JobFilter(expired=True), ["3"], id="expired"),
        pytest.param(JobFilter(expired=False), ["1", "2", "4"], id="not-expired"),
        pytest.param(JobFilter(min_score=50), ["1"], id="min-score"),
    ],
)
def test_filters(entries, job_filter, expected):
    assert ids(select_jobs(entries.values(), job_filter)) == expected


def test_tags_keep_the_jobs_of_any_of_them(entries):
    tags = {("greenhouse", "acme"): ["fintech"], ("greenhouse", "globex"): ["AI"]}

    def pick(*wanted):
        return ids(select_jobs(entries.values(), JobFilter(tags=wanted), tags=tags))

    assert pick("ai") == ["2"]
    assert pick("FINTECH") == ["1", "3", "4"]
    assert pick("ai", "fintech") == ["1", "2", "3", "4"]
    assert pick("crypto") == []


def test_tags_without_a_mapping_match_nothing(entries):
    assert select_jobs(entries.values(), JobFilter(tags=["ai"])) == []


def test_company_tags_come_from_the_companies_configuration(
    write_user_file, valid_companies_data, user_files
):
    valid_companies_data["ats"]["greenhouse"][0]["tags"] = ["fintech", "ai"]
    valid_companies_data["ats"]["lever"] = [{"name": "Bar", "slug": "bar"}]
    write_user_file("companies.yaml", valid_companies_data)

    tags = company_tags(load_companies_config(user_files))

    assert tags[("greenhouse", "atek")] == ["fintech", "ai"]
    assert tags[("greenhouse", "acme")] == []
    assert tags[("lever", "bar")] == []

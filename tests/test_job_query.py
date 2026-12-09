from datetime import UTC, datetime

import pytest

from jobfinder import load_companies_config
from jobfinder.job_query import JobFilter, company_tags, select_jobs, text_excerpt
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


# ---------------------------------------------------------------------
# Words in the title, the location or the description
# ---------------------------------------------------------------------


@pytest.fixture
def described(make_job):
    """Jobs whose description says what the title does not."""
    return [
        StoredJob(
            job=make_job(
                job_id="django",
                title="Software Engineer",
                location="Paris",
                description_md="Our **backend** runs on Django and PostgreSQL.",
            ),
            score=None,
        ),
        StoredJob(
            job=make_job(
                job_id="golang",
                title="Backend Engineer",
                location="Remote",
                description_md="Services in Go, deployed on Google Cloud.",
            ),
            score=None,
        ),
        StoredJob(
            job=make_job(
                job_id="python",
                title="Python Developer",
                location="Lyon",
                description_md=None,
            ),
            score=None,
        ),
    ]


def text_ids(entries, *words, mode="any") -> list[str]:
    selected = select_jobs(entries, JobFilter(text=words, text_mode=mode))
    return sorted(ids(selected))


def test_words_are_searched_in_the_description_too(described):
    assert text_ids(described, "django") == ["django"]


def test_words_are_searched_in_the_title_and_the_location(described):
    assert text_ids(described, "python") == ["python"]
    assert text_ids(described, "remote") == ["golang"]


def test_a_word_matches_whole_words_only(described):
    assert text_ids(described, "go") == ["golang"]  # not "Google" nor "Django"
    assert text_ids(described, "post") == []


def test_one_of_the_words_is_enough_by_default(described):
    assert text_ids(described, "django", "python") == ["django", "python"]


def test_with_all_every_word_must_appear_anywhere(described):
    assert text_ids(described, "backend", "remote", mode="all") == ["golang"]
    assert text_ids(described, "backend", "django", mode="all") == ["django"]
    assert text_ids(described, "django", "python", mode="all") == []


def test_blank_words_do_not_filter(described):
    assert text_ids(described, "", "  ") == ["django", "golang", "python"]


def test_the_words_combine_with_the_other_filters(described):
    selected = select_jobs(described, JobFilter(text=["backend"], q="software"))

    assert ids(selected) == ["django"]


# ---------------------------------------------------------------------
# Excerpts
# ---------------------------------------------------------------------


def test_the_excerpt_is_the_passage_around_the_first_word_found(make_job):
    job = make_job(description_md="We build APIs.\n\nThe stack is Python and Django.")

    assert text_excerpt(job, ["django", "python"]) == (
        "We build APIs. The stack is Python and Django."
    )


def test_a_long_description_is_cut_between_words_on_both_sides(make_job):
    before = " ".join(f"word{i}" for i in range(30))
    after = " ".join(f"next{i}" for i in range(30))
    job = make_job(description_md=f"{before} Kubernetes {after}")

    excerpt = text_excerpt(job, ["kubernetes"], width=20)

    assert excerpt.startswith("…") and excerpt.endswith("…")
    assert "Kubernetes" in excerpt
    inside = excerpt.strip("…").split()
    assert all(w.startswith(("word", "next")) or w == "Kubernetes" for w in inside)
    assert len(excerpt) <= len("Kubernetes") + 2 * 20 + 2


def test_no_excerpt_when_the_word_is_not_in_the_description(make_job):
    job = make_job(title="Python Developer", description_md="Build things")

    assert text_excerpt(job, ["python"]) is None


def test_no_excerpt_without_description_or_words(make_job):
    assert text_excerpt(make_job(description_md=None), ["python"]) is None
    assert text_excerpt(make_job(description_md="Python"), []) is None


SINCE = utc(2026, 9, 1)


@pytest.fixture
def discovered(make_job):
    """Jobs found by the store before, at and after SINCE, and one stored before
    found_at was recorded."""
    return [
        StoredJob(
            job=make_job(job_id="before", title="Python Developer"),
            score=None,
            found_at=utc(2026, 8, 31, 23, 59),
        ),
        StoredJob(
            job=make_job(job_id="at", title="Python Developer"),
            score=None,
            found_at=SINCE,
            liked_at=NOW,
        ),
        StoredJob(
            job=make_job(job_id="after", title="Go Engineer"),
            score=None,
            found_at=utc(2026, 9, 2),
        ),
        StoredJob(
            job=make_job(job_id="undated", title="Python Developer"),
            score=None,
            found_at=None,
        ),
    ]


def found_ids(entries, job_filter) -> list[str]:
    return sorted(ids(select_jobs(entries, job_filter)))


def test_found_since_keeps_the_jobs_found_at_or_after_the_date(discovered):
    assert found_ids(discovered, JobFilter(found_since=SINCE)) == ["after", "at"]


def test_found_since_leaves_out_the_jobs_without_a_found_date(discovered):
    assert "undated" not in found_ids(
        discovered, JobFilter(found_since=utc(2000, 1, 1))
    )


def test_without_found_since_the_jobs_without_a_found_date_are_kept(discovered):
    assert "undated" in found_ids(discovered, JobFilter())


def test_found_since_combines_with_the_other_filters(discovered):
    assert found_ids(discovered, JobFilter(found_since=SINCE, text=["python"])) == [
        "at"
    ]
    assert found_ids(discovered, JobFilter(found_since=SINCE, liked=False)) == ["after"]


def test_words_are_searched_in_the_company_name(make_job):
    jobs = [
        StoredJob(
            job=make_job(
                job_id="parallel",
                company="Parallel",
                title="Engineer",
                location="Paris",
                description_md="Build things.",
            ),
            score=None,
        ),
        StoredJob(
            job=make_job(
                job_id="other",
                company="Globex",
                title="Engineer",
                location="Paris",
                description_md="Build things.",
            ),
            score=None,
        ),
    ]

    assert text_ids(jobs, "parallel") == ["parallel"]
    assert text_ids(jobs, "parallel", "engineer", mode="all") == ["parallel"]
    assert text_ids(jobs, "paral") == []  # whole words only, in the name too

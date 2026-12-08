from datetime import UTC, datetime

import pytest

from jobfinder.models import Job, Target


def test_target_url_formats_the_slug_into_the_endpoint():
    target = Target(
        ats="greenhouse",
        name="Acme",
        slug="acme",
        endpoint="https://example.com/boards/{slug}/jobs",
    )

    assert target.url == "https://example.com/boards/acme/jobs"


def test_job_uid_combines_ats_slug_and_id(make_job):
    job = make_job(ats="lever", company_slug="acme", job_id="42")

    assert job.uid == "lever:acme:42"


def test_job_repr_shows_the_uid(make_job):
    assert repr(make_job()) == "Job<greenhouse:acme:1>"


def test_job_is_immutable(make_job):
    job = make_job()

    with pytest.raises(AttributeError):
        job.title = "Other"


def test_to_dict_includes_uid_and_drops_none_values(make_job):
    data = make_job().to_dict()

    assert data["uid"] == "greenhouse:acme:1"
    assert "published_at" not in data
    assert "updated_at" not in data


def test_to_dict_serializes_dates_as_iso_strings(make_job):
    published = datetime(2026, 8, 14, 15, 17, 23, tzinfo=UTC)

    data = make_job(published_at=published).to_dict()

    assert data["published_at"] == "2026-08-14T15:17:23+00:00"


def test_from_dict_round_trips_to_dict(make_job):
    job = make_job(
        published_at=datetime(2026, 8, 14, 15, 17, 23, tzinfo=UTC),
        updated_at=datetime(2026, 9, 2, 9, 38, 47, tzinfo=UTC),
    )

    assert Job.from_dict(job.to_dict()) == job


def test_from_dict_round_trips_a_job_without_dates(make_job):
    job = make_job()

    assert Job.from_dict(job.to_dict()) == job


def test_from_dict_does_not_mutate_its_input(make_job):
    data = make_job(published_at=datetime(2026, 8, 14, tzinfo=UTC)).to_dict()
    snapshot = dict(data)

    Job.from_dict(data)

    assert data == snapshot


def test_to_json_keeps_non_ascii_characters(make_job):
    assert "Zürich" in make_job(location="Zürich").to_json()


def test_content_hash_is_stable(make_job):
    assert make_job().content_hash() == make_job().content_hash()


@pytest.mark.parametrize(
    "override",
    [
        {"title": "Other"},
        {"location": "London"},
        {"company": "Globex"},
        {"description_md": "Other things"},
        {"extra": {"workplaceType": "remote"}},
    ],
)
def test_content_hash_changes_with_content(make_job, override):
    assert make_job().content_hash() != make_job(**override).content_hash()


def test_content_hash_does_not_depend_on_the_order_of_the_extra_keys(make_job):
    one = make_job(extra={"a": 1, "b": {"c": 2, "d": 3}})
    other = make_job(extra={"b": {"d": 3, "c": 2}, "a": 1})

    assert one.content_hash() == other.content_hash()


def test_extra_is_in_the_dict_and_survives_the_round_trip(make_job):
    job = make_job(extra={"workplaceType": "remote", "salaryRange": {"min": 50000}})

    assert job.to_dict()["extra"] == job.extra
    assert Job.from_dict(job.to_dict()) == job


def test_extra_is_empty_by_default_and_not_shared_between_jobs(make_job):
    first, second = make_job(), make_job()

    assert first.extra == {}
    assert first.extra is not second.extra

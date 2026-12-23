import copy

import pytest
import yaml
from fakes import cv_source
from pydantic import ValidationError

from jobfinder.cv.source import build_cv_source, load_cv_source
from jobfinder.errors import ConfigError


def test_a_full_cv_is_valid():
    cv = build_cv_source(cv_source())

    assert cv.header.name == "Alex Martin"
    assert cv.experience[1].missions[1].organization == "Contoso Bank"


def test_only_the_header_is_required():
    cv = build_cv_source({"header": {"name": "Alex"}})

    assert cv.experience == [] and cv.education == []


def test_an_unknown_key_is_refused():
    with pytest.raises(ValidationError, match="photo"):
        build_cv_source(cv_source() | {"photo": "me.jpg"})


@pytest.mark.parametrize("date", ["2022", "2022-13", "10/2022", "2022-1"])
def test_a_date_is_a_year_and_a_month(date):
    data = cv_source()
    data["education"][0]["date"] = date

    with pytest.raises(ValidationError):
        build_cv_source(data)


def test_a_bullet_may_be_as_long_as_the_user_wants():
    # the agent shortens it for a CV: the limits are its own
    data = cv_source()
    data["experience"][0]["bullets"] = ["word " * 200]

    assert build_cv_source(data)


def test_an_entry_cannot_end_before_it_starts():
    data = cv_source()
    data["experience"][0]["end"] = "2019-01"

    with pytest.raises(ValidationError, match=r"ends \(2019-01\) before it starts"):
        build_cv_source(data)


@pytest.mark.parametrize(
    "dates",
    [{}, {"start": "2024-01"}, {"start": "2024-01", "end": "2025-06"}],
    ids=["no-dates", "ongoing", "start-and-end"],
)
def test_a_project_may_have_no_dates_or_a_start(dates):
    data = cv_source()
    data["projects"] = [{"id": "p", "name": "taskrunner", **dates}]

    assert build_cv_source(data).projects[0].start == dates.get("start")


def test_a_project_cannot_end_without_a_start():
    data = cv_source()
    data["projects"] = [{"id": "p", "name": "taskrunner", "end": "2024-01"}]

    with pytest.raises(ValidationError, match=r"ends \(2024-01\) with no start"):
        build_cv_source(data)


def test_a_job_has_a_title_or_missions():
    data = cv_source()
    del data["experience"][0]["title"]

    with pytest.raises(ValidationError, match="tailspin: give a title or missions"):
        build_cv_source(data)


def test_an_id_is_used_once_across_the_cv():
    data = cv_source()
    data["education"][0]["id"] = "fabrikam"  # the id of a mission

    with pytest.raises(ValidationError, match="ids used more than once: fabrikam"):
        build_cv_source(data)


def test_an_id_has_no_space():
    data = cv_source()
    data["education"][0]["id"] = "my school"

    with pytest.raises(ValidationError):
        build_cv_source(data)


def test_the_data_is_not_changed_by_validating_it():
    data = cv_source()
    before = copy.deepcopy(data)

    build_cv_source(data)

    assert data == before


def test_the_cv_is_loaded_from_the_user_file(user_files, cv_file):
    assert load_cv_source(user_files) == build_cv_source(cv_source())


def test_an_invalid_cv_is_an_error_naming_the_file(user_files, cv_file):
    cv_file.write_text(yaml.safe_dump(cv_source() | {"photo": 1}), encoding="utf-8")

    with pytest.raises(ConfigError, match=r"cv\.yaml is invalid:\n  photo"):
        load_cv_source(user_files)

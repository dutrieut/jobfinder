import pytest
from fakes import cv_document
from pydantic import ValidationError

from jobfinder.cv.document import CvDocument, extra_sections, in_order

ALL_SECTIONS = [
    "summary",
    "experience",
    "projects",
    "skills",
    "education",
    "certifications",
    "languages",
    "interests",
]


def without(data: dict, *sections: str) -> dict:
    return {key: value for key, value in data.items() if key not in sections}


# ---------------------------------------------------------------------
# What the agent may send
# ---------------------------------------------------------------------


def test_a_full_cv_is_valid():
    cv = CvDocument.model_validate(cv_document())

    assert cv.header.name == "Alex Martin"
    assert cv.experience[1].missions[1].organization == "Contoso Bank"


def test_only_the_header_is_required():
    cv = CvDocument.model_validate({"header": cv_document()["header"]})

    assert cv.filled_sections() == set()


def test_an_unknown_key_is_refused():
    data = cv_document() | {"photo": "me.jpg"}

    with pytest.raises(ValidationError, match="photo"):
        CvDocument.model_validate(data)


@pytest.mark.parametrize("date", ["2022", "2022-13", "10/2022", "2022-1"])
def test_a_date_is_a_year_and_a_month(date):
    data = cv_document()
    data["education"][0]["date"] = date

    with pytest.raises(ValidationError):
        CvDocument.model_validate(data)


def test_an_entry_cannot_end_before_it_starts():
    data = cv_document()
    data["experience"][0]["end"] = "2019-01"

    with pytest.raises(ValidationError, match=r"ends \(2019-01\) before it starts"):
        CvDocument.model_validate(data)


@pytest.mark.parametrize(
    "dates",
    [{}, {"start": "2024-01"}, {"start": "2024-01", "end": "2025-06"}],
    ids=["no-dates", "ongoing", "start-and-end"],
)
def test_a_project_may_have_no_dates_or_a_start(dates):
    data = cv_document()
    project = {"name": "taskrunner", **dates}
    data["projects"] = [project]

    assert CvDocument.model_validate(data).projects[0].start == dates.get("start")


def test_a_project_cannot_end_before_it_starts():
    data = cv_document()
    data["projects"][0] |= {"start": "2025-06", "end": "2024-01"}

    with pytest.raises(ValidationError, match=r"ends \(2024-01\) before it starts"):
        CvDocument.model_validate(data)


def test_a_project_cannot_end_without_a_start():
    data = cv_document()
    del data["projects"][0]["start"]
    data["projects"][0]["end"] = "2024-01"

    with pytest.raises(ValidationError, match=r"ends \(2024-01\) with no start"):
        CvDocument.model_validate(data)


def test_a_job_has_a_title_or_missions():
    data = cv_document()
    del data["experience"][0]["title"]

    with pytest.raises(ValidationError, match="Tailspin Toys: give a title"):
        CvDocument.model_validate(data)


def test_the_texts_are_stripped_and_cannot_be_blank():
    data = cv_document()
    data["header"]["name"] = "  Alex Martin "

    assert CvDocument.model_validate(data).header.name == "Alex Martin"

    data["interests"] = ["  "]
    with pytest.raises(ValidationError):
        CvDocument.model_validate(data)


def test_the_bullets_of_an_entry_are_bounded():
    data = cv_document()
    data["experience"][0]["bullets"] = ["Did something."] * 9

    with pytest.raises(ValidationError, match="at most 8"):
        CvDocument.model_validate(data)


def test_a_bullet_is_one_or_two_sentences():
    data = cv_document()
    data["experience"][0]["bullets"] = ["word " * 70]

    with pytest.raises(ValidationError, match="at most 300"):
        CvDocument.model_validate(data)


def test_the_schema_tells_the_agent_to_invent_nothing():
    schema = str(CvDocument.model_json_schema())

    assert "never made up" in schema
    assert "never invent" in schema


def test_the_schema_tells_the_agent_that_a_job_is_not_a_project():
    project = CvDocument.model_json_schema()["$defs"]["Project"]

    assert "A personal project, done outside any job" in project["description"]
    assert "Never a job, an internship or a mission" in project["description"]


# ---------------------------------------------------------------------
# The sections of the format
# ---------------------------------------------------------------------


def test_the_filled_sections():
    data = without(cv_document(), "projects", "interests")

    filled = CvDocument.model_validate(data).filled_sections()

    assert filled == set(ALL_SECTIONS) - {"projects", "interests"}


def test_a_cv_with_the_sections_of_the_format_has_no_extra_one():
    cv = CvDocument.model_validate(cv_document())

    assert extra_sections(cv, ALL_SECTIONS) == []


def test_a_section_of_the_format_the_cv_leaves_empty_is_no_problem():
    # the user's CV may have no project to tell
    cv = CvDocument.model_validate(without(cv_document(), "projects"))

    assert extra_sections(cv, ALL_SECTIONS) == []


def test_the_sections_out_of_the_format_are_named():
    cv = CvDocument.model_validate(cv_document())
    sections = ["summary", "experience", "projects", "skills", "education"]

    assert extra_sections(cv, sections) == ["certifications", "interests", "languages"]


# ---------------------------------------------------------------------
# The order of the dated entries
# ---------------------------------------------------------------------


def test_the_jobs_and_the_missions_are_put_latest_first():
    cv = in_order(CvDocument.model_validate(cv_document()))

    assert [e.organization for e in cv.experience] == [
        "Northwind Consulting",  # ongoing
        "Tailspin Toys",
    ]
    assert [m.organization for m in cv.experience[0].missions] == [
        "Contoso Bank",
        "Fabrikam Insurance",
    ]


def test_two_jobs_ending_the_same_month_are_put_by_their_start():
    data = cv_document()
    job = data["experience"][0]
    data["experience"] = [
        dict(job, organization="Older", start="2019-01", end="2020-09"),
        dict(job, organization="Newer", start="2020-04", end="2020-09"),
    ]

    cv = in_order(CvDocument.model_validate(data))

    assert [e.organization for e in cv.experience] == ["Newer", "Older"]


def test_the_education_is_put_latest_first():
    cv = in_order(CvDocument.model_validate(cv_document()))

    assert [e.degree for e in cv.education] == [
        "Engineering degree",
        "Preparatory classes",
    ]


def test_the_projects_and_the_skills_keep_the_order_of_the_agent():
    data = cv_document()
    data["skills"].reverse()

    cv = in_order(CvDocument.model_validate(data))

    assert [g.category for g in cv.skills] == ["Cloud and DevOps", "Languages"]

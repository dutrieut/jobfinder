import pytest
from fakes import cv_document, cv_source

from jobfinder.cv.document import CvDocument
from jobfinder.cv.resolve import CvDocumentError, extra_sections, left_out, resolve
from jobfinder.cv.source import build_cv_source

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


def resolved(document=None, source=None):
    return resolve(
        build_cv_source(source or cv_source()),
        CvDocument.model_validate(document or cv_document()),
    )


def problems(document, source=None) -> str:
    with pytest.raises(CvDocumentError) as error:
        resolved(document, source)
    return str(error.value)


# ---------------------------------------------------------------------
# the facts are the user's, the words the agent's
# ---------------------------------------------------------------------


def test_the_facts_come_from_the_source():
    cv = resolved()

    job = next(j for j in cv.experience if j.id == "tailspin")
    assert (job.organization, job.location, job.title) == (
        "Tailspin Toys",
        "Lyon",
        "Software engineering intern",
    )
    assert (job.start, job.end) == ("2020-04", "2020-09")
    assert cv.education[0].school == "Example School"
    assert cv.header.email == "alex.martin@example.com"


def test_the_words_come_from_the_agent():
    cv = resolved()

    job = next(j for j in cv.experience if j.id == "tailspin")
    assert job.bullets == ["Wrote the stock service."]  # the source has two
    assert cv.summary == "Backend engineer with 5 years of experience."


def test_the_title_is_the_agents_not_the_sources():
    cv = resolved(cv_document() | {"title": "Platform engineer"})

    assert cv.title == "Platform engineer"


def test_an_entry_the_agent_leaves_out_is_not_in_the_cv():
    document = cv_document()
    document["experience"] = document["experience"][:1]

    assert [j.id for j in resolved(document).experience] == ["tailspin"]


def test_the_technologies_keep_the_spelling_of_the_source():
    document = cv_document()
    document["experience"][0]["stack"] = ["python", "FASTAPI"]

    job = next(j for j in resolved(document).experience if j.id == "tailspin")

    assert job.stack == ["Python", "FastAPI"]


def test_a_mission_has_its_own_facts():
    cv = resolved()

    northwind = next(j for j in cv.experience if j.id == "northwind")
    assert [(m.id, m.organization, m.end) for m in northwind.missions] == [
        ("contoso", "Contoso Bank", None),
        ("fabrikam", "Fabrikam Insurance", "2022-02"),
    ]


def test_the_skills_keep_the_spelling_of_the_source():
    document = cv_document()
    document["skills"] = [{"category": "languages", "items": ["go", "PYTHON"]}]

    skills = resolved(document).skills

    assert [(g.category, g.items) for g in skills] == [("Languages", ["Go", "Python"])]


def test_the_languages_and_the_interests_are_the_users():
    cv = resolved()

    assert [(e.language, e.level, e.detail) for e in cv.languages] == [
        ("French", "Native", None),
        ("English", "Fluent", "TOEIC 950/990"),
    ]
    assert cv.interests == ["Climbing"]


# ---------------------------------------------------------------------
# what the agent cannot do
# ---------------------------------------------------------------------


def test_an_unknown_id_is_named_with_the_known_ones():
    document = cv_document()
    document["experience"][0]["id"] = "initech"

    message = problems(document)

    assert "experience 'initech' is not in the user's CV" in message
    assert "tailspin, northwind" in message


def test_an_entry_given_twice_is_refused():
    document = cv_document()
    document["education"] = ["prep", "prep"]

    assert "education 'prep' is given twice" in problems(document)


def test_a_mission_of_another_job_is_refused():
    document = cv_document()
    document["experience"][0]["missions"] = [{"id": "contoso"}]

    assert "experience 'tailspin': mission 'contoso'" in problems(document)


def test_a_technology_the_user_does_not_have_is_refused():
    document = cv_document()
    document["experience"][0]["stack"] = ["Python", "Rust"]

    assert "experience 'tailspin': technology 'Rust'" in problems(document)


def test_a_technology_of_another_entry_is_refused():
    document = cv_document()
    document["projects"][0]["stack"] = ["Kafka"]

    assert "project 'taskrunner': technology 'Kafka'" in problems(document)


def test_a_skill_the_user_does_not_have_is_refused():
    document = cv_document()
    document["skills"][0]["items"] = ["Python", "Haskell"]

    assert "skills 'Languages': skill 'Haskell'" in problems(document)


def test_a_skill_category_the_user_does_not_have_is_refused():
    document = cv_document()
    document["skills"] = [{"category": "Cooking", "items": ["Soup"]}]

    assert "skills category 'Cooking' is not in the user's CV" in problems(document)


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("languages", ["Klingon"], "language 'Klingon'"),
        ("interests", ["Chess"], "interest 'Chess'"),
        ("certifications", ["cissp"], "certification 'cissp'"),
        ("projects", [{"id": "other"}], "project 'other'"),
    ],
)
def test_every_pick_is_checked(field, value, expected):
    assert expected in problems(cv_document() | {field: value})


def test_a_job_without_a_title_needs_a_mission():
    document = cv_document()
    document["experience"][1]["missions"] = []

    assert "experience 'northwind' has no title of its own" in problems(document)


def test_every_problem_is_listed_at_once():
    document = cv_document()
    document["education"] = ["nowhere"]
    document["interests"] = ["Chess"]

    message = problems(document)

    assert "education 'nowhere'" in message
    assert "interest 'Chess'" in message


# ---------------------------------------------------------------------
# the order of the dated entries
# ---------------------------------------------------------------------


def test_the_jobs_and_the_missions_are_put_latest_first():
    cv = resolved()

    assert [e.organization for e in cv.experience] == [
        "Northwind Consulting",  # ongoing
        "Tailspin Toys",
    ]
    assert [m.organization for m in cv.experience[0].missions] == [
        "Contoso Bank",
        "Fabrikam Insurance",
    ]


def test_two_jobs_ending_the_same_month_are_put_by_their_start():
    source = cv_source()
    job = source["experience"][0]
    source["experience"] = [
        dict(job, id="older", start="2019-01", end="2020-09"),
        dict(job, id="newer", start="2020-04", end="2020-09"),
    ]
    document = cv_document() | {
        "experience": [{"id": "older"}, {"id": "newer"}],
        "projects": [],
    }

    cv = resolved(document, source)

    assert [e.id for e in cv.experience] == ["newer", "older"]


def test_the_education_is_put_latest_first():
    assert [e.id for e in resolved().education] == ["engineer", "prep"]


def test_the_projects_and_the_skills_keep_the_order_of_the_agent():
    document = cv_document()
    document["skills"].reverse()

    assert [g.category for g in resolved(document).skills] == [
        "Cloud and DevOps",
        "Languages",
    ]


# ---------------------------------------------------------------------
# the sections of the format
# ---------------------------------------------------------------------


def test_the_filled_sections():
    document = cv_document() | {"projects": [], "interests": []}

    assert resolved(document).filled_sections() == set(ALL_SECTIONS) - {
        "projects",
        "interests",
    }


def test_a_cv_with_the_sections_of_the_format_has_no_extra_one():
    assert extra_sections(resolved(), ALL_SECTIONS) == []


def test_a_section_of_the_format_the_cv_leaves_empty_is_no_problem():
    # the user's CV may have no project to tell
    cv = resolved(cv_document() | {"projects": []})

    assert extra_sections(cv, ALL_SECTIONS) == []


def test_the_sections_out_of_the_format_are_named():
    sections = ["summary", "experience", "projects", "skills", "education"]

    assert extra_sections(resolved(), sections) == [
        "certifications",
        "interests",
        "languages",
    ]


# ---------------------------------------------------------------------
# what the CV leaves out
# ---------------------------------------------------------------------


def left_out_of(document=None, source=None):
    source = build_cv_source(source or cv_source())
    cv = resolve(source, CvDocument.model_validate(document or cv_document()))
    return left_out(source, cv)


def test_what_the_user_has_and_the_cv_does_not_tell_is_listed():
    document = cv_document()
    document["experience"] = [document["experience"][1]]  # not Tailspin Toys
    document["experience"][0]["missions"] = [{"id": "contoso"}]  # not Fabrikam
    document["skills"] = document["skills"][:1]
    document["education"] = ["engineer"]
    document["languages"] = ["French"]
    document["interests"] = []
    document["projects"] = []
    document["certifications"] = []

    assert left_out_of(document) == {
        "experience": ["tailspin", "fabrikam"],
        "projects": ["taskrunner"],
        "skills": ["Cloud and DevOps"],
        "education": ["prep"],
        "certifications": ["ckad"],
        "languages": ["English"],
        "interests": ["Climbing", "Cycling"],
    }


def test_a_section_with_nothing_left_out_is_not_listed():
    left = left_out_of()

    assert "experience" not in left and "education" not in left
    assert left == {"interests": ["Cycling"]}  # the fake CV tells one of two

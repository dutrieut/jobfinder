import pytest
from fakes import cv_document
from pydantic import ValidationError

from jobfinder.cv.document import CvDocument


def test_a_full_document_is_valid():
    cv = CvDocument.model_validate(cv_document())

    assert cv.title == "Backend engineer"
    assert cv.experience[1].missions[1].id == "contoso"


def test_only_the_title_is_required():
    cv = CvDocument.model_validate({"title": "Backend engineer"})

    assert cv.experience == []
    assert cv.summary is None


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("organization", "Acme"),
        ("start", "2020-01"),
        ("end", "2021-01"),
        ("location", "Paris"),
    ],
)
def test_the_facts_of_an_entry_cannot_be_sent(key, value):
    # they are the user's: an agent cannot give them, even by mistake
    data = cv_document()
    data["experience"][0][key] = value

    with pytest.raises(ValidationError, match=key):
        CvDocument.model_validate(data)


def test_a_degree_is_picked_by_its_id_only():
    data = cv_document()
    data["education"] = [{"id": "prep", "degree": "Made up"}]

    with pytest.raises(ValidationError):
        CvDocument.model_validate(data)


def test_an_unknown_key_is_refused():
    with pytest.raises(ValidationError, match="photo"):
        CvDocument.model_validate(cv_document() | {"photo": "me.jpg"})


def test_the_texts_are_stripped_and_cannot_be_blank():
    data = cv_document() | {"title": "  Backend engineer "}

    assert CvDocument.model_validate(data).title == "Backend engineer"

    with pytest.raises(ValidationError):
        CvDocument.model_validate(data | {"interests": ["  "]})


def test_the_bullets_of_an_entry_are_bounded():
    data = cv_document()
    data["experience"][0]["bullets"] = ["Did something."] * 6

    with pytest.raises(ValidationError, match="at most 5"):
        CvDocument.model_validate(data)


def test_a_bullet_is_one_or_two_sentences():
    data = cv_document()
    data["experience"][0]["bullets"] = ["word " * 70]

    with pytest.raises(ValidationError, match="at most 220"):
        CvDocument.model_validate(data)


def test_the_summary_is_bounded():
    with pytest.raises(ValidationError, match="at most 400"):
        CvDocument.model_validate(cv_document() | {"summary": "word " * 150})


def test_the_schema_tells_the_agent_to_invent_nothing():
    schema = str(CvDocument.model_json_schema())

    assert "never made up" in schema
    assert "never invent" in schema
    assert "The CV is one page" in schema


def test_the_technologies_of_an_entry_are_bounded():
    data = cv_document()
    data["experience"][0]["stack"] = ["Python"] * 9

    with pytest.raises(ValidationError, match="at most 8"):
        CvDocument.model_validate(data)

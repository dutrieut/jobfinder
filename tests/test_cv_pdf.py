import io

import pytest
from fakes import cv_document
from pypdf import PdfReader

from jobfinder.cv.document import CvDocument
from jobfinder.cv.pdf import UnsupportedText, render

SECTIONS = [
    "summary",
    "experience",
    "projects",
    "skills",
    "education",
    "certifications",
    "languages",
    "interests",
]


def pdf_text(data: bytes) -> str:
    """The text of every page, as a recruiter's software reads it."""
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


def rendered_text(data=None, sections=SECTIONS, language="en") -> str:
    cv = CvDocument.model_validate(data or cv_document())
    return pdf_text(render(cv, sections, language).data)


def test_the_pdf_has_the_header_and_the_title():
    text = rendered_text()

    assert text.startswith("Alex Martin\n")
    assert "alex.martin@example.com | 75011 Paris | github.com/alexmartin" in text
    assert "BACKEND ENGINEER" in text


def test_the_sections_follow_the_order_of_the_format():
    sections = ["skills", "experience", "education"]
    data = {key: value for key, value in cv_document().items() if key != "summary"}

    text = rendered_text(data, sections)

    titles = ["TECHNICAL SKILLS", "WORK EXPERIENCE", "EDUCATION"]
    assert [text.index(title) for title in titles] == sorted(
        text.index(title) for title in titles
    )
    assert "PERSONAL PROJECTS" not in text


def test_a_section_of_the_format_the_cv_leaves_empty_is_left_out():
    data = {key: value for key, value in cv_document().items() if key != "projects"}

    text = rendered_text(data)

    assert "PERSONAL PROJECTS" not in text
    assert "TECHNICAL SKILLS" in text


def test_without_a_summary_the_first_section_keeps_its_title():
    data = {key: value for key, value in cv_document().items() if key != "summary"}

    assert rendered_text(data).index("WORK EXPERIENCE") < rendered_text(data).index(
        "TECHNICAL SKILLS"
    )


def test_the_summary_under_the_title_has_no_title_of_its_own():
    assert "SUMMARY" not in rendered_text()


def test_a_summary_further_down_has_its_title():
    sections = ["experience", "summary"]
    data = {key: cv_document()[key] for key in ("header", "experience", "summary")}

    assert "SUMMARY" in rendered_text(data, sections)


def test_the_jobs_are_latest_first_with_their_missions_and_dates():
    text = rendered_text()

    assert text.index("Northwind Consulting, Paris") < text.index("Tailspin Toys")
    assert text.index("Contoso Bank") < text.index("Fabrikam Insurance")
    assert "October 2020 - Present" in text
    assert "April 2020 - September 2020" in text


def test_an_entry_shows_its_title_context_bullets_and_stack():
    text = rendered_text()

    assert "BACKEND ENGINEER\nThe payment platform, a team of 6." in text
    assert "• Split the monolith into 4 Go services." in text
    assert "Stack: Go, Kubernetes" in text


def test_the_other_sections_are_written():
    text = rendered_text()

    assert "github.com/alexmartin/taskrunner" in text
    assert "Languages: Python, Go" in text
    assert "ENGINEERING DEGREE September 2020" in text
    assert "Example School, Lyon" in text
    assert "CKAD, CNCF, May 2023" in text
    assert "English: Fluent (TOEIC 950/990)" in text
    assert "• Climbing" in text


def test_in_french_the_titles_and_the_dates_are_french():
    text = rendered_text(language="fr")

    assert "EXPÉRIENCE PROFESSIONNELLE" in text
    assert "CENTRES D'INTÉRÊT" in text
    assert "Octobre 2020 - Aujourd'hui" in text
    assert "Avril 2020 - Septembre 2020" in text


def test_the_typographic_characters_of_western_languages_are_written():
    data = cv_document()
    data["interests"] = ["Teams’ œuvre – “quoted” … 975€"]

    assert "Teams’ œuvre – “quoted” … 975€" in rendered_text(data)


def test_a_character_the_fonts_cannot_write_is_named():
    data = cv_document()
    data["header"]["name"] = "Łukasz Nowak"

    with pytest.raises(UnsupportedText, match="replace Ł"):
        rendered_text(data)


def test_the_pages_are_counted():
    data = cv_document()
    job = data["experience"][0]
    job["bullets"] = ["Did one more thing, with a long description of it."] * 8
    data["experience"] = [dict(job, start=f"20{n:02}-01") for n in range(10, 20)]
    cv = CvDocument.model_validate(data)

    full = cv_document()
    short = render(
        CvDocument.model_validate({k: full[k] for k in ("header", "summary")}),
        SECTIONS,
        "en",
    )
    long = render(cv, SECTIONS, "en")

    assert short.pages == 1
    assert long.pages > 1
    assert len(PdfReader(io.BytesIO(long.data)).pages) == long.pages


def link_targets(data: bytes) -> list[str]:
    """Where the links of the first page lead, in their order."""
    page = PdfReader(io.BytesIO(data)).pages[0]
    return [
        annotation.get_object()["/A"]["/URI"]
        for annotation in page.get("/Annots", [])
        if annotation.get_object().get("/Subtype") == "/Link"
    ]


def test_the_email_and_the_links_can_be_clicked():
    data = cv_document()
    data["header"]["links"] = ["github.com/alexmartin", "https://alex.example"]
    cv = CvDocument.model_validate(data)

    targets = link_targets(render(cv, SECTIONS, "en").data)

    assert targets[:3] == [
        "mailto:alex.martin@example.com",
        "https://github.com/alexmartin",  # the protocol is added
        "https://alex.example",  # kept as written
    ]


def test_the_links_show_the_address_as_written():
    text = rendered_text()

    assert "github.com/alexmartin" in text
    assert "https://github.com" not in text


def test_the_address_of_a_project_can_be_clicked():
    cv = CvDocument.model_validate(cv_document())

    targets = link_targets(render(cv, SECTIONS, "en").data)

    assert "https://github.com/alexmartin/taskrunner" in targets


def test_the_phone_and_the_location_are_not_links():
    data = cv_document()
    data["header"] |= {"phone": "+33 6 01 02 03 04", "links": []}
    cv = CvDocument.model_validate(data)

    assert link_targets(render(cv, ["summary"], "en").data) == [
        "mailto:alex.martin@example.com"
    ]


def test_the_pdf_names_its_author():
    cv = CvDocument.model_validate(cv_document())

    metadata = PdfReader(io.BytesIO(render(cv, SECTIONS, "en").data)).metadata

    assert metadata.author == "Alex Martin"
    assert metadata.title == "Alex Martin - CV"

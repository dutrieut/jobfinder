import html as htmllib
import re

import pytest
from fakes import cv_document, cv_source

from jobfinder.cv.document import CvDocument
from jobfinder.cv.layout import DENSITIES, LAYOUTS_DIR, layout_names, render_html
from jobfinder.cv.resolve import resolve
from jobfinder.cv.source import build_cv_source
from jobfinder.errors import ConfigError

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


def html_of(
    document=None, source=None, sections=SECTIONS, language="en", layout="classic"
) -> str:
    cv = resolve(
        build_cv_source(source or cv_source()),
        CvDocument.model_validate(document or cv_document()),
    )
    return render_html(cv, sections, language, layout)


def text_of(html: str) -> str:
    """The text of the page, as a reader (or an ATS) gets it: no tag, no style."""
    html = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", htmllib.unescape(text))


def headings(html: str) -> list[str]:
    return re.findall(r"<h2>(.*?)</h2>", html)


def test_the_page_has_the_name_the_role_and_the_contact():
    html = html_of()

    assert "<h1>Alex Martin</h1>" in html
    assert '<p class="role">Backend engineer</p>' in html
    assert "<title>Alex Martin - CV</title>" in html
    assert "alex.martin@example.com" in html and "75011 Paris" in html


def test_the_sections_follow_the_order_of_the_format():
    document = {k: v for k, v in cv_document().items() if k != "summary"}

    html = html_of(document, sections=["skills", "experience", "education"])

    # both degrees are up in the header: nothing is left for the section
    assert headings(html) == ["Technical skills", "Work experience"]


def test_a_section_of_the_format_the_cv_leaves_empty_is_left_out():
    html = html_of(cv_document() | {"projects": []})

    assert "Personal projects" not in headings(html)
    assert "Technical skills" in headings(html)


def test_the_summary_right_under_the_title_has_no_title_of_its_own():
    html = html_of()

    assert "Summary" not in headings(html)
    assert "Backend engineer with 5 years of experience." in html


def test_a_summary_further_down_has_its_title():
    html = html_of(sections=["experience", "summary"])

    assert headings(html) == ["Work experience", "Summary"]


def test_without_a_summary_the_first_section_keeps_its_title():
    html = html_of(cv_document() | {"summary": None})

    assert headings(html)[0] == "Work experience"


def test_the_jobs_are_latest_first_with_their_dates_and_missions():
    text = text_of(html_of())

    for expected in (
        "Northwind Consulting, Paris October 2020 - Present",
        "Contoso Bank – Backend engineer March 2022 - Present",
        "Fabrikam Insurance – Data engineer October 2020 - February 2022",
        "Tailspin Toys, Lyon – Software engineering intern April 2020 - September 2020",
    ):
        assert expected in text
    assert text.index("Northwind") < text.index("Tailspin")


def test_an_entry_shows_its_title_context_bullets_and_stack():
    text = text_of(html_of())

    assert "Backend engineer March 2022 - Present The payment platform, a team" in text
    assert "Split the monolith into 4 Go services." in text
    assert "Stack: Go · Kubernetes" in text


def test_a_field_the_cv_leaves_empty_leaves_no_trace():
    source = cv_source()
    for job in source["experience"]:
        job.pop("location", None)
    document = cv_document()
    document["experience"][0]["stack"] = []
    html = html_of(document, source)

    assert 'class="stack"' not in html.split("Tailspin")[1].split("</article>")[0]
    assert "Tailspin Toys," not in html
    assert "None" not in text_of(html)


def test_in_french_the_titles_and_the_dates_are_french():
    text = text_of(html_of(language="fr"))

    assert "Expérience professionnelle" in text
    assert "Octobre 2020 - Aujourd'hui" in text
    assert '<html lang="fr">' in html_of(language="fr")


def test_the_other_sections_are_written():
    text = text_of(html_of())

    assert "Languages: Python, Go" in text
    assert "Example School · Engineering degree · 2020" in text
    assert "CKAD, CNCF, May 2023" in text
    assert "English: Fluent (TOEIC 950/990)" in text
    assert "Climbing" in text


def test_the_email_and_the_links_can_be_clicked():
    source = cv_source()
    source["header"]["links"] = ["github.com/alexmartin", "https://alex.example"]
    html = html_of(source=source)

    assert '<a href="mailto:alex.martin@example.com">' in html
    assert '<a href="https://github.com/alexmartin">github.com/alexmartin</a>' in html
    assert '<a href="https://alex.example">https://alex.example</a>' in html


def test_the_address_of_a_project_can_be_clicked():
    html = html_of()

    assert (
        '<a href="https://github.com/alexmartin/taskrunner">'
        "github.com/alexmartin/taskrunner</a>"
    ) in html


def test_the_phone_and_the_location_are_not_links():
    source = cv_source()
    source["header"] |= {"phone": "+33 6 01 02 03 04", "links": []}
    html = html_of(source=source)

    assert "<span>+33 6 01 02 03 04</span>" in html
    assert "<span>75011 Paris</span>" in html
    assert html.count("<a href") == 2  # the email and the project


def test_what_the_agent_writes_is_escaped():
    document = cv_document()
    document["summary"] = '<script>alert("x")</script> & more'
    document["experience"][0]["bullets"] = ["<img src=x onerror=alert(1)>"]

    html = html_of(document)

    assert "<script>" not in html
    assert "<img" not in html
    assert "&lt;script&gt;" in html
    assert "&amp; more" in html


def test_what_the_user_writes_is_escaped_too():
    source = cv_source()
    source["header"]["name"] = "Alex <b>Martin</b>"

    assert "<b>Martin" not in html_of(source=source)


def test_the_page_is_self_contained():
    html = html_of()

    assert "<style>" in html and "@page" in html
    assert "<link" not in html and "<script" not in html


def test_the_page_has_one_column_and_only_text():
    html = html_of()

    assert "<table" not in html and "<img" not in html
    style = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
    assert not re.search(r"column-count|columns:|grid-template-columns", style)


# ---------------------------------------------------------------------
# the layouts
# ---------------------------------------------------------------------


def test_the_classic_layout_is_shipped():
    assert "classic" in layout_names()


def test_a_layout_that_does_not_exist_is_a_config_error():
    with pytest.raises(ConfigError, match=r"cv.layout 'fancy'.*available: classic"):
        html_of(layout="fancy")


@pytest.mark.parametrize("name", ["../classic", "classic/..", ""])
def test_a_layout_cannot_leave_the_layouts_folder(name):
    with pytest.raises(ConfigError):
        html_of(layout=name)


def test_a_second_layout_is_a_folder_with_no_change_of_the_code(tmp_path):
    layout = tmp_path / "plain"
    layout.mkdir()
    (layout / "cv.html").write_text(
        "<style>{{ style }}</style><h1>{{ cv.header.name }}</h1>"
        "{% for s in sections %}<i>{{ labels.sections[s] }}</i>{% endfor %}",
        encoding="utf-8",
    )
    (layout / "style.css").write_text("h1 { color: red; }", encoding="utf-8")
    cv = resolve(build_cv_source(cv_source()), CvDocument.model_validate(cv_document()))

    html = render_html(cv, ["summary", "skills"], "en", "plain", tmp_path)

    assert "h1 { color: red; }" in html
    assert "<h1>Alex Martin</h1><i>Summary</i><i>Technical skills</i>" in html
    assert layout_names(tmp_path) == ["plain"]


def test_a_folder_without_a_template_is_not_a_layout(tmp_path):
    (tmp_path / "empty").mkdir()

    assert layout_names(tmp_path) == []


def test_the_shipped_layouts_have_a_template_and_a_style():
    for name in layout_names():
        assert (LAYOUTS_DIR / name / "style.css").is_file()


# ---------------------------------------------------------------------
# the header and its degrees
# ---------------------------------------------------------------------


def test_the_latest_degrees_are_up_in_the_header():
    html = html_of()

    degrees = re.search(r'<p class="degrees">(.*?)</p>', html, re.S).group(1)
    assert text_of(degrees).split() == [
        "Example",
        "School",
        "·",
        "Engineering",
        "degree",
        "·",
        "2020",
        "Example",
        "High",
        "School",
        "·",
        "Preparatory",
        "classes",
        "·",
        "2017",
    ]
    assert html.index('class="degrees"') < html.index("<main>")


def test_the_education_section_keeps_the_degrees_the_header_does_not_show():
    source = cv_source()
    source["education"].append(
        {"id": "old", "degree": "Diploma", "school": "Old School", "date": "2015-06"}
    )
    document = cv_document() | {"education": ["prep", "engineer", "old"]}

    html = html_of(document, source)

    assert "Education" in headings(html)
    section = re.search(r'<section class="education">(.*?)</section>', html, re.S)
    assert "Old School" in section.group(1)
    assert "Example School" not in section.group(1)


def test_without_the_education_section_in_the_format_the_header_has_no_degrees():
    html = html_of(sections=["summary", "experience"])

    assert 'class="degrees"' not in html


def test_without_a_degree_the_header_has_no_degrees_line():
    html = html_of(cv_document() | {"education": []})

    assert 'class="degrees"' not in html


def test_the_page_tells_its_density_to_the_style():
    cv = resolve(build_cv_source(cv_source()), CvDocument.model_validate(cv_document()))

    for density in range(3):
        html = render_html(cv, SECTIONS, "en", "classic", density=density)
        assert f'<body class="density-{density}">' in html


def test_every_density_has_its_look_in_the_classic_style():
    style = (LAYOUTS_DIR / "classic" / "style.css").read_text(encoding="utf-8")

    for density in range(1, DENSITIES):
        assert f"body.density-{density}" in style

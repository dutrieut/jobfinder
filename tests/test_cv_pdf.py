import asyncio
import io

import pytest
from fakes import cv_document, cv_source
from playwright.async_api import Error
from pypdf import PdfReader

from jobfinder.cv import pdf
from jobfinder.cv.document import CvDocument
from jobfinder.cv.layout import render_html
from jobfinder.cv.pdf import BrowserError, render_pdf
from jobfinder.cv.resolve import resolve
from jobfinder.cv.source import build_cv_source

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


def html_of(document=None, source=None, sections=SECTIONS, language="en") -> str:
    cv = resolve(
        build_cv_source(source or cv_source()),
        CvDocument.model_validate(document or cv_document()),
    )
    return render_html(cv, sections, language, "classic")


def pdf_of(document=None, source=None, **options):
    return asyncio.run(render_pdf(html_of(document, source, **options)))


def reader(data: bytes) -> PdfReader:
    return PdfReader(io.BytesIO(data))


def pdf_text(data: bytes) -> str:
    """The text of every page, as a recruiter's software reads it."""
    return "\n".join(page.extract_text() for page in reader(data).pages)


# ---------------------------------------------------------------------
# what needs Chromium (`playwright install chromium`)
# ---------------------------------------------------------------------

chromium = pytest.mark.chromium


@chromium
def test_the_pdf_is_a_single_a4_page_of_selectable_text():
    rendered = pdf_of()
    page = reader(rendered.data).pages[0]

    assert rendered.pages == 1
    assert (round(float(page.mediabox.width)), round(float(page.mediabox.height))) == (
        595,
        842,
    )
    text = pdf_text(rendered.data)
    assert text.startswith("Alex Martin\n")
    assert "Split the monolith into 4 Go services." in text


@chromium
def test_the_titles_are_the_usual_ones_in_the_order_of_the_format():
    text = pdf_text(pdf_of(sections=["skills", "experience", "interests"]).data)

    titles = ["TECHNICAL SKILLS", "WORK EXPERIENCE", "INTERESTS"]
    positions = [text.upper().index(title) for title in titles]
    assert positions == sorted(positions)
    assert "PERSONAL PROJECTS" not in text.upper()


@chromium
def test_the_facts_of_the_user_are_in_the_pdf():
    text = pdf_text(pdf_of().data)

    assert "Tailspin Toys" in text
    assert "April 2020 - September 2020" in text
    assert "Engineering degree" in text


@chromium
def test_the_characters_beyond_western_europe_are_written():
    source = cv_source()
    source["header"]["name"] = "Łukasz Nowak"

    assert "Łukasz Nowak" in pdf_text(pdf_of(source=source).data)


@chromium
def test_the_pages_are_counted():
    source = cv_source()
    job = source["experience"][0]
    job["bullets"] = ["Did one more thing, with a long description of it."] * 5
    source["experience"] = [
        dict(job, id=f"job{n}", start=f"20{n:02}-01", end=f"20{n:02}-06")
        for n in range(10, 20)
    ]
    document = cv_document() | {
        "experience": [
            {"id": f"job{n}", "bullets": job["bullets"]} for n in range(10, 20)
        ]
    }

    long = pdf_of(document, source)

    assert pdf_of().pages == 1
    assert long.pages > 1
    assert len(reader(long.data).pages) == long.pages


@chromium
def test_a_long_unbreakable_text_stays_inside_the_page():
    source = cv_source()
    source["experience"][0]["bullets"] = ["x" * 215]
    document = cv_document()
    document["experience"][0]["bullets"] = ["x" * 215]

    assert "x" * 100 in pdf_text(pdf_of(document, source).data).replace("\n", "")


@chromium
def test_the_email_and_the_links_can_be_clicked():
    source = cv_source()
    source["header"]["links"] = ["github.com/alexmartin", "https://alex.example"]

    page = reader(pdf_of(source=source).data).pages[0]

    targets = [
        a.get_object()["/A"]["/URI"]
        for a in page.get("/Annots", [])
        if a.get_object().get("/Subtype") == "/Link"
    ]
    assert targets[:3] == [
        "mailto:alex.martin@example.com",
        "https://github.com/alexmartin",
        "https://alex.example/",  # Chromium writes the path of a bare host
    ]
    assert "https://github.com/alexmartin/taskrunner" in targets


@chromium
def test_the_pdf_has_a_title():
    assert reader(pdf_of().data).metadata.title == "Alex Martin - CV"


# ---------------------------------------------------------------------
# without Chromium
# ---------------------------------------------------------------------


def test_a_missing_chromium_says_how_to_install_it(monkeypatch):
    def not_installed():
        raise Error(
            "BrowserType.launch: Executable doesn't exist at /x/chrome\n"
            "Please run: playwright install"
        )

    monkeypatch.setattr(pdf, "async_playwright", not_installed)

    with pytest.raises(BrowserError, match="playwright install chromium"):
        asyncio.run(render_pdf("<p>hi</p>"))


def test_a_chromium_failure_is_a_browser_error(monkeypatch):
    def broken():
        raise Error("Target closed")

    monkeypatch.setattr(pdf, "async_playwright", broken)

    with pytest.raises(BrowserError, match="could not print the CV: Target closed"):
        asyncio.run(render_pdf("<p>hi</p>"))


@chromium
def test_a_full_cv_of_the_fake_user_fits_one_page():
    assert pdf_of().pages == 1


@chromium
def test_the_first_page_that_fits_is_the_one_printed():
    short = html_of(sections=["summary"])
    long = html_of(source=_long_source(), document=_long_document(), sections=SECTIONS)

    rendered = asyncio.run(render_pdf([long, short, long], max_pages=1))

    assert (rendered.variant, rendered.pages) == (1, 1)
    assert "Backend engineer with 5 years" in pdf_text(rendered.data)


@chromium
def test_when_no_page_fits_the_last_one_is_printed_over_the_limit():
    long = html_of(source=_long_source(), document=_long_document(), sections=SECTIONS)

    rendered = asyncio.run(render_pdf([long, long], max_pages=1))

    assert rendered.variant == 1
    assert rendered.pages > 1


def _long_source():
    source = cv_source()
    job = source["experience"][0]
    job["bullets"] = ["Did one more thing, with a long description of it."] * 5
    source["experience"] = [
        dict(job, id=f"job{n}", start=f"20{n:02}-01", end=f"20{n:02}-06")
        for n in range(10, 20)
    ]
    return source


def _long_document():
    bullets = ["Did one more thing, with a long description of it."] * 5
    return cv_document() | {
        "experience": [{"id": f"job{n}", "bullets": bullets} for n in range(10, 20)]
    }


@chromium
def test_the_fill_says_how_much_of_the_page_the_cv_takes():
    minimal = pdf_of(cv_document() | {"experience": [], "projects": []})
    full = pdf_of()

    assert 0.05 < minimal.fill < full.fill < 1


@chromium
def test_a_cv_over_the_page_has_a_fill_over_one():
    long = asyncio.run(
        render_pdf(
            html_of(source=_long_source(), document=_long_document(), sections=SECTIONS)
        )
    )

    assert long.fill > 1
    assert long.pages == -(-long.fill // 1)  # the pages are the fill, rounded up


@chromium
@pytest.mark.parametrize("density", range(3))
def test_the_space_under_every_section_heading_is_the_same(density):
    from playwright.async_api import async_playwright

    cv = resolve(build_cv_source(cv_source()), CvDocument.model_validate(cv_document()))
    html = render_html(cv, SECTIONS, "en", "classic", density=density)
    script = """() => [...document.querySelectorAll('section > h2')].map(h => {
        const next = h.nextElementSibling.getBoundingClientRect();
        return [h.parentElement.className, next.top - h.getBoundingClientRect().bottom];
    })"""

    async def gaps():
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            page = await browser.new_page()
            await page.set_content(html)
            await page.emulate_media(media="print")
            try:
                return await page.evaluate(script)
            finally:
                await browser.close()

    measured = dict(asyncio.run(gaps()))

    # the sections with their heading over their content (languages and interests
    # have theirs on the same line)
    stacked = {k: v for k, v in measured.items() if k not in ("languages", "interests")}
    assert {"experience", "projects", "skills", "certifications"} <= set(stacked)
    assert max(stacked.values()) - min(stacked.values()) < 0.5, stacked

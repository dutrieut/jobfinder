"""The edge cases of the layouts: a normal CV, a CV with almost nothing, and one
with everything at its limit (tests/fixtures/cv_samples)."""

import html as htmllib
import io
import re
from pathlib import Path

import pytest
import yaml
from pypdf import PdfReader

from jobfinder.config import CvSection
from jobfinder.cv.document import CvDocument
from jobfinder.cv.layout import layout_names, render_html
from jobfinder.cv.resolve import ResolvedCv, resolve
from jobfinder.cv.source import build_cv_source

SAMPLES_DIR = Path(__file__).parent / "fixtures" / "cv_samples"
SECTIONS: list[CvSection] = [
    "summary",
    "experience",
    "projects",
    "skills",
    "education",
    "certifications",
    "languages",
    "interests",
]
chromium = pytest.mark.chromium


def sample(name: str) -> ResolvedCv:
    data = yaml.safe_load((SAMPLES_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    return resolve(
        build_cv_source(data["source"]), CvDocument.model_validate(data["document"])
    )


def text_of(html: str) -> str:
    text = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", text)))


@pytest.mark.parametrize("layout", layout_names())
@pytest.mark.parametrize("name", ["normal", "long", "minimal"])
@pytest.mark.parametrize("language", ["en", "fr"])
def test_every_layout_renders_every_sample(layout, name, language):
    html = render_html(sample(name), SECTIONS, language, layout)

    assert "None" not in text_of(html)
    assert "<h1>" in html


def test_the_minimal_cv_has_no_empty_section_nor_leftover():
    html = render_html(sample("minimal"), SECTIONS, "en", "classic")

    assert re.findall(r"<h2>(.*?)</h2>", html) == ["Work experience"]
    assert "<ul" not in html  # no bullets, no stack
    assert "<p></p>" not in html
    assert 'class="context"' not in html


def test_the_long_cv_keeps_every_word_of_every_entry():
    cv = sample("long")
    html = render_html(cv, SECTIONS, "en", "classic")
    text = text_of(html)

    for job in cv.experience:
        assert all(bullet in text for bullet in job.bullets)
    assert "Interest number 7" in text
    assert "Tech5-7" in text


def test_the_long_cv_escapes_what_it_contains():
    html = render_html(sample("long"), SECTIONS, "en", "classic")

    assert "<Ltd>" not in html
    assert "&amp; Sons &lt;Ltd&gt;" in html


@chromium
def test_the_minimal_cv_takes_one_page_and_the_long_one_is_over():
    import asyncio

    from jobfinder.cv.pdf import render_pdf  # slow to load

    pages = {
        name: asyncio.run(
            render_pdf(render_html(sample(name), SECTIONS, "en", "classic"))
        )
        for name in ("minimal", "long")
    }

    assert pages["minimal"].pages == 1
    assert pages["long"].pages > 1
    last = PdfReader(io.BytesIO(pages["long"].data)).pages[-1].extract_text()
    assert "Interest number 7" in last  # nothing is cut at the end


@chromium
def test_the_normal_cv_fits_one_page_at_its_normal_look():
    import asyncio

    from jobfinder.cv.pdf import render_pdf  # slow to load

    rendered = asyncio.run(
        render_pdf(render_html(sample("normal"), SECTIONS, "en", "classic"))
    )

    assert rendered.pages == 1


@chromium
def test_a_cv_just_over_a_page_is_tightened_to_fit():
    import asyncio

    from jobfinder.cv.layout import DENSITIES
    from jobfinder.cv.pdf import render_pdf  # slow to load

    cv = sample("normal")
    # two more jobs than the page takes at its normal look
    extras = [cv.experience[0].model_copy(update={"id": f"e{n}"}) for n in range(2)]
    cv = cv.model_copy(update={"experience": [*cv.experience, *extras]})
    pages = [
        render_html(cv, SECTIONS, "en", "classic", density=d) for d in range(DENSITIES)
    ]

    rendered = asyncio.run(render_pdf(pages))

    assert rendered.pages == 1
    assert rendered.variant > 0


@chromium
def test_a_long_job_does_not_leave_its_head_alone_at_the_bottom_of_a_page():
    import asyncio

    from jobfinder.cv.pdf import render_pdf  # slow to load

    rendered = asyncio.run(
        render_pdf(render_html(sample("long"), SECTIONS, "en", "classic"))
    )

    for page in PdfReader(io.BytesIO(rendered.data)).pages:
        lines = [line for line in page.extract_text().splitlines() if line.strip()]
        # the last line of a page is never the heading of a section
        assert not lines[-1].isupper() or len(lines[-1]) > 40, lines[-3:]

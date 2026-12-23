"""An HTML page (`jobfinder.cv.layout`) printed as a PDF by Chromium, which is what
a browser prints too: text stays text, so that a recruiter's software (an ATS)
can read it.

It imports Playwright, slow to load: import this module only to render. Chromium
is not part of the package, `playwright install chromium` fetches it.
"""

import io
from collections.abc import Sequence
from dataclasses import dataclass

from playwright.async_api import Browser, Error, async_playwright
from pypdf import PdfReader

from jobfinder.cv.document import MAX_PAGES
from jobfinder.errors import JobfinderError

INSTALL = "uv run playwright install chromium"
A4_HEIGHT_PX = 297 / 25.4 * 96  # what a page holds, at the 96 dpi of a browser


class BrowserError(JobfinderError):
    """Chromium cannot print the CV."""


@dataclass(frozen=True, slots=True)
class RenderedCv:
    data: bytes  # the PDF
    pages: int
    variant: int = 0  # which of the pages given was printed
    fill: float = 0.0  # the height of the CV over the one of a page: 1 is full


async def render_pdf(
    html: str | Sequence[str], max_pages: int = MAX_PAGES
) -> RenderedCv:
    """`html` as an A4 PDF. Given several pages (the same CV, each tighter than the
    one before), prints them in turn and stops at the first of at most
    `max_pages`; if none fits, the result is the last one, over the limit. Raises
    BrowserError."""
    variants = [html] if isinstance(html, str) else list(html)
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            try:
                for variant, page_html in enumerate(variants):
                    rendered = await _print(browser, page_html, variant)
                    if rendered.pages <= max_pages:
                        break
            finally:
                await browser.close()
    except Error as exc:
        if "Executable doesn't exist" in str(exc):
            raise BrowserError(
                "Chromium is not installed, and jobfinder needs it to write a PDF: "
                f"run `{INSTALL}` (in the environment where jobfinder is installed)"
            ) from exc
        raise BrowserError(f"Chromium could not print the CV: {exc}") from exc
    return rendered


async def _print(browser: Browser, html: str, variant: int) -> RenderedCv:
    page = await browser.new_page()
    try:
        await page.set_content(html, wait_until="load")
        await page.emulate_media(media="print")
        # a layout keeps the margins of the page in the padding of its body
        height = await page.evaluate("document.body.getBoundingClientRect().height")
        data = await page.pdf(
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
            tagged=True,
        )
    finally:
        await page.close()
    return RenderedCv(
        data=data,
        pages=len(PdfReader(io.BytesIO(data)).pages),
        variant=variant,
        fill=height / A4_HEIGHT_PX,
    )

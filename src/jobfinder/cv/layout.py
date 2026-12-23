"""A ResolvedCv laid out as an HTML page, by a layout: a folder of
`cv/layouts/<name>/` with its `cv.html` (a Jinja2 template) and its `style.css`.
All the style is in the layout; adding one is adding a folder, this module does
not change.

The page is self-contained (the CSS is inlined), so that the same HTML is what a
browser previews and what Chromium prints (`jobfinder.cv.pdf`).

It imports Jinja2: import this module only to render.
"""

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup

from jobfinder.config import CvSection
from jobfinder.cv.labels import LABELS, Labels, Language
from jobfinder.cv.resolve import ResolvedCv
from jobfinder.errors import ConfigError

LAYOUTS_DIR = Path(__file__).parent / "layouts"
TEMPLATE_FILE = "cv.html"
STYLE_FILE = "style.css"
# how many times a layout can tighten itself: `density` 0 is the normal look, the
# next ones are tighter, for a CV that does not fit its page
DENSITIES = 3


def layout_names(layouts_dir: Path = LAYOUTS_DIR) -> list[str]:
    """The layouts available: the folders that have a template."""
    return sorted(
        p.name for p in layouts_dir.iterdir() if (p / TEMPLATE_FILE).is_file()
    )


def render_html(
    cv: ResolvedCv,
    sections: list[CvSection],
    language: Language,
    layout: str,
    layouts_dir: Path = LAYOUTS_DIR,
    density: int = 0,
) -> str:
    """`cv` as a page, with those of `sections` it fills, in that order, at the
    `density` (0 to DENSITIES - 1) that the layout turns into a tighter look.
    Raises ConfigError for a layout that does not exist."""
    names = layout_names(layouts_dir)
    if layout not in names:
        raise ConfigError(
            f"cv.layout {layout!r} does not exist (available: {', '.join(names)})"
        )
    folder = layouts_dir / layout
    labels = LABELS[language]
    environment = Environment(
        loader=FileSystemLoader(folder),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.filters["month"] = lambda date: _month(date, labels)
    environment.filters["year"] = lambda date: date.split("-")[0]
    environment.filters["period"] = lambda entry: _period(entry, labels)
    environment.filters["web_target"] = _web_target
    filled = cv.filled_sections()
    return environment.get_template(TEMPLATE_FILE).render(
        cv=cv,
        sections=[s for s in sections if s in filled],
        labels=labels,
        language=language,
        density=density,
        style=Markup((folder / STYLE_FILE).read_text(encoding="utf-8")),
    )


def _month(date: str, labels: Labels) -> str:
    year, month = date.split("-")
    return f"{labels.months[int(month) - 1]} {year}"


def _period(entry: Any, labels: Labels) -> str:
    """The dates of an entry: "March 2023 - Present", or nothing without a start."""
    if entry.start is None:
        return ""
    last = labels.present if entry.end is None else _month(entry.end, labels)
    return f"{_month(entry.start, labels)} - {last}"


def _web_target(address: str) -> str:
    """Where a click on a web address leads: the address as written, which a CV
    often gives without its protocol (github.com/someone), made a full URL."""
    return address if "://" in address else f"https://{address}"

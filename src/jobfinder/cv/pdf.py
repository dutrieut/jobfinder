"""A CvDocument laid out as a PDF, the same way whatever the agent sent: one
column, standard titles, the dates on the right, text that a recruiter's software
(an ATS) can read.

It imports fpdf2, slow to load (Pillow comes with it): import this module only
to render.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Literal

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from jobfinder.config import CvSection
from jobfinder.cv.document import (
    Certification,
    CvDocument,
    Education,
    Experience,
    Mission,
    Project,
    in_order,
)

Language = Literal["en", "fr"]

# the built-in fonts of a PDF: no font file to ship, and they write every letter
# of the Western European languages with this encoding
_ENCODING = "windows-1252"
_FONT = "Helvetica"

_TITLES: dict[Language, dict[CvSection, str]] = {
    "en": {
        "summary": "Summary",
        "experience": "Work experience",
        "projects": "Personal projects",
        "skills": "Technical skills",
        "education": "Education",
        "certifications": "Certifications",
        "languages": "Languages",
        "interests": "Interests",
    },
    "fr": {
        "summary": "Profil",
        "experience": "Expérience professionnelle",
        "projects": "Projets personnels",
        "skills": "Compétences techniques",
        "education": "Formation",
        "certifications": "Certifications",
        "languages": "Langues",
        "interests": "Centres d'intérêt",
    },
}
_MONTHS: dict[Language, list[str]] = {
    "en": [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ],
    "fr": [
        "Janvier",
        "Février",
        "Mars",
        "Avril",
        "Mai",
        "Juin",
        "Juillet",
        "Août",
        "Septembre",
        "Octobre",
        "Novembre",
        "Décembre",
    ],
}
_ONGOING: dict[Language, str] = {"en": "Present", "fr": "Aujourd'hui"}

_MARGIN = 15  # mm, on every side of an A4 page
_LINE = 6  # mm, the height of a line of body text
_INDENT = 5  # mm, of the missions under their employer
_BULLET = 4  # mm, from the bullet to its text


class UnsupportedText(ValueError):
    """The CV has characters that the fonts of the PDF cannot write."""


@dataclass(frozen=True, slots=True)
class RenderedCv:
    data: bytes  # the PDF
    pages: int


def render(cv: CvDocument, sections: list[CvSection], language: Language) -> RenderedCv:
    """`cv` as a PDF, with those of `sections` it fills, in that order. Raises
    UnsupportedText."""
    _check_encoding(cv)
    pdf = _Pdf(language)
    pdf.set_title(f"{cv.header.name} - CV")
    pdf.set_author(cv.header.name)
    pdf.set_creator("jobfinder")
    pdf.add_page()
    ordered = in_order(cv)
    pdf.header_block(ordered)
    # a section of the format that the CV leaves empty is left out
    filled = cv.filled_sections()
    for index, section in enumerate(s for s in sections if s in filled):
        # the summary right under the title needs no title of its own
        if section != "summary" or index > 0:
            pdf.heading(_TITLES[language][section])
        _SECTIONS[section](pdf, ordered)
    return RenderedCv(data=bytes(pdf.output()), pages=pdf.pages_count)


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _check_encoding(cv: CvDocument) -> None:
    unsupported = set()
    for text in _strings(cv.model_dump()):
        for char in text:
            try:
                char.encode(_ENCODING)
            except UnicodeEncodeError:
                unsupported.add(char)
    if unsupported:
        raise UnsupportedText(
            "the fonts of the PDF only write the Western European characters: "
            f"replace {' '.join(sorted(unsupported))}"
        )


class _Pdf(FPDF):
    def __init__(self, language: Language) -> None:
        super().__init__(format="A4", unit="mm")
        self.core_fonts_encoding = _ENCODING
        self.language = language
        self.set_margins(_MARGIN, _MARGIN, _MARGIN)
        self.set_auto_page_break(auto=True, margin=_MARGIN)

    # -- dates -----------------------------------------------------------

    def month(self, date: str) -> str:
        year, month = date.split("-")
        return f"{_MONTHS[self.language][int(month) - 1]} {year}"

    def period(self, start: str | None, end: str | None) -> str:
        if start is None:
            return ""
        last = _ONGOING[self.language] if end is None else self.month(end)
        return f"{self.month(start)} - {last}"

    # -- blocks ----------------------------------------------------------

    def text_font(self, style: str = "", size: float = 11) -> None:
        self.set_font(_FONT, style=style, size=size)

    def header_block(self, cv: CvDocument) -> None:
        header = cv.header
        self.text_font("B", 19)
        self.cell(text=header.name, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        # (what is shown, where a click leads)
        contact: list[tuple[str, str]] = []
        if header.email:
            contact.append((header.email, f"mailto:{header.email}"))
        contact += [(text, "") for text in (header.phone, header.location) if text]
        contact += [(link, _web_target(link)) for link in header.links]
        self.text_font(size=10.5)
        for index, (text, target) in enumerate(contact):
            if index:
                self.write(_LINE, " | ")
            self.write(_LINE, text, link=target)
        self.ln(_LINE + 3)
        self.text_font("B", 14)
        self.cell(text=header.title.upper(), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1)

    def heading(self, title: str) -> None:
        self.ln(3)
        self.text_font("B", 13)
        self.cell(text=title.upper(), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        y = self.get_y()
        self.line(self.l_margin, y, self.w - self.r_margin, y)
        self.ln(1.5)

    def entry_head(self, left: str, right: str, indent: float = 0) -> None:
        """`left` in bold, `right` (the dates) at the right of the same line, or
        under it when both do not fit."""
        self.ln(1)
        x = self.l_margin + indent
        self.text_font()
        right_width = self.get_string_width(right) + 1 if right else 0
        self.text_font("B")
        room = self.w - self.r_margin - x - right_width
        self.set_x(x)
        if self.get_string_width(left) <= room:
            self.cell(w=room, h=_LINE, text=left)
        else:
            self.multi_cell(align="L", w=0, h=_LINE, text=left, new_x=XPos.LMARGIN)
            self.set_x(self.w - self.r_margin - right_width)
        self.text_font()
        self.cell(
            w=right_width,
            h=_LINE,
            text=right,
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    def paragraph(self, text: str, style: str = "", indent: float = 0) -> None:
        self.text_font(style)
        self.set_x(self.l_margin + indent)
        self.multi_cell(
            align="J", w=0, h=_LINE, text=text, new_x=XPos.LMARGIN, new_y=YPos.NEXT
        )

    def bullets(self, items: list[str], indent: float = 0) -> None:
        self.text_font()
        for item in items:
            self.set_x(self.l_margin + indent)
            self.cell(w=_BULLET, h=_LINE, text="•")
            self.multi_cell(
                align="J", w=0, h=_LINE, text=item, new_x=XPos.LMARGIN, new_y=YPos.NEXT
            )

    def labelled(self, label: str, text: str, indent: float = 0) -> None:
        """`label` in bold, then `text`, wrapped after the label."""
        self.set_x(self.l_margin + indent)
        self.text_font("B")
        self.cell(w=self.get_string_width(label) + 1.5, h=_LINE, text=label)
        self.text_font()
        self.multi_cell(
            align="L", w=0, h=_LINE, text=text, new_x=XPos.LMARGIN, new_y=YPos.NEXT
        )

    def role(
        self,
        title: str | None,
        context: str | None,
        bullets: list[str],
        stack: list[str],
        indent: float = 0,
    ) -> None:
        if title:
            self.paragraph(title.upper(), "B", indent)
        if context:
            self.paragraph(context, "I", indent)
        self.bullets(bullets, indent)
        if stack:
            self.labelled("Stack:", ", ".join(stack), indent)


def _web_target(address: str) -> str:
    """Where a click on a web address leads: the address as written, which a CV
    often gives without its protocol (github.com/someone), made a full URL."""
    return address if "://" in address else f"https://{address}"


def _place(organization: str, location: str | None) -> str:
    return f"{organization}, {location}" if location else organization


def _summary(pdf: _Pdf, cv: CvDocument) -> None:
    if cv.summary:
        pdf.paragraph(cv.summary)


def _experience(pdf: _Pdf, cv: CvDocument) -> None:
    for job in cv.experience:
        _job(pdf, job)


def _job(pdf: _Pdf, job: Experience) -> None:
    pdf.entry_head(
        _place(job.organization, job.location), pdf.period(job.start, job.end)
    )
    pdf.role(job.title, job.context, job.bullets, job.stack)
    for mission in job.missions:
        _mission(pdf, mission)


def _mission(pdf: _Pdf, mission: Mission) -> None:
    place = _place(mission.organization, mission.location)
    pdf.entry_head(place, pdf.period(mission.start, mission.end), _INDENT)
    pdf.role(mission.title, mission.context, mission.bullets, mission.stack, _INDENT)


def _projects(pdf: _Pdf, cv: CvDocument) -> None:
    for project in cv.projects:
        _project(pdf, project)


def _project(pdf: _Pdf, project: Project) -> None:
    pdf.entry_head(project.name, pdf.period(project.start, project.end))
    if project.url:
        pdf.text_font()
        pdf.write(_LINE, project.url, link=_web_target(project.url))
        pdf.ln(_LINE)
    pdf.role(None, project.context, project.bullets, project.stack)


def _skills(pdf: _Pdf, cv: CvDocument) -> None:
    for group in cv.skills:
        pdf.labelled(f"{group.category}:", ", ".join(group.items))


def _education(pdf: _Pdf, cv: CvDocument) -> None:
    for entry in cv.education:
        _school(pdf, entry)


def _school(pdf: _Pdf, entry: Education) -> None:
    pdf.entry_head(entry.degree.upper(), pdf.month(entry.date))
    pdf.paragraph(_place(entry.school, entry.location))
    for detail in entry.details:
        pdf.paragraph(detail)


def _certifications(pdf: _Pdf, cv: CvDocument) -> None:
    pdf.bullets([_certification(pdf, c) for c in cv.certifications])


def _certification(pdf: _Pdf, certification: Certification) -> str:
    date = certification.date and pdf.month(certification.date)
    return ", ".join(p for p in (certification.name, certification.issuer, date) if p)


def _languages(pdf: _Pdf, cv: CvDocument) -> None:
    for entry in cv.languages:
        level = f"{entry.level} ({entry.detail})" if entry.detail else entry.level
        pdf.labelled(f"{entry.language}:", level)


def _interests(pdf: _Pdf, cv: CvDocument) -> None:
    pdf.bullets(cv.interests)


_SECTIONS: dict[CvSection, Callable[[_Pdf, CvDocument], None]] = {
    "summary": _summary,
    "experience": _experience,
    "projects": _projects,
    "skills": _skills,
    "education": _education,
    "certifications": _certifications,
    "languages": _languages,
    "interests": _interests,
}

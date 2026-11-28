"""What an agent sends to write a CV: the content, picked from the user's cv.md and
worded for a job. The code lays it out (`jobfinder.cv.pdf`) and orders the dated
entries: the agent never decides the format.

The descriptions of the fields are the agent's instructions: it reads them in the
input schema of the `write_cv` tool.
"""

from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from jobfinder.config import CvSection


def _text(max_length: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


_Word = Annotated[str, _text(40)]  # an item of a stack or of a skill group
_Line = Annotated[str, _text(100)]  # a name, a title, an organization
_Long = Annotated[str, _text(160)]  # a degree
_Sentence = Annotated[str, _text(300)]  # a bullet, a context
_Paragraph = Annotated[str, _text(700)]  # the summary
YearMonth = Annotated[
    str,
    StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    Field(description='"YYYY-MM"'),
]

_FACTS = "from the user's CV only, never made up"


def _bullets() -> Any:
    return Field(
        default_factory=list,
        max_length=8,
        description="what was done and its results, " + _FACTS + "; worded for the "
        "job, the most relevant first, starting with an action verb",
    )


def _stack() -> Any:
    return Field(
        default_factory=list,
        max_length=20,
        description="the technologies used, " + _FACTS,
    )


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Header(_Strict):
    name: _Line
    title: _Line = Field(
        description="the role, worded for the job if the CV supports it, e.g. "
        "Backend engineer"
    )
    email: _Line | None = None
    phone: _Line | None = None
    location: _Line | None = None
    links: list[_Line] = Field(default_factory=list, max_length=4)


def _check_period(start: str, end: str | None) -> None:
    if end is not None and end < start:  # "YYYY-MM" sorts like the dates
        raise ValueError(f"ends ({end}) before it starts ({start})")


class _Dated(_Strict):
    start: YearMonth
    end: YearMonth | None = Field(default=None, description="null: ongoing")

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> Self:
        _check_period(self.start, self.end)
        return self


class _OptionalDates(_Strict):
    """Dates that the user's CV may not give: none at all, or a start with its
    end, or a start alone (ongoing)."""

    start: YearMonth | None = None
    end: YearMonth | None = Field(
        default=None, description="null: ongoing, or no dates without a start"
    )

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> Self:
        if self.start is None:
            if self.end is not None:
                raise ValueError(f"ends ({self.end}) with no start: give its start")
        else:
            _check_period(self.start, self.end)
        return self


class Mission(_Dated):
    """A mission of a consultant at a client of the employer, inside its job."""

    organization: _Line = Field(description="the client")
    location: _Line | None = None
    title: _Line
    context: _Sentence | None = Field(
        default=None, description="one sentence: the team, the product"
    )
    bullets: list[_Sentence] = _bullets()
    stack: list[_Word] = _stack()


class Experience(_Dated):
    """A job at an employer. A consultant's job also has its missions, one per
    client; its own title is then optional."""

    organization: _Line = Field(description="the employer")
    location: _Line | None = None
    title: _Line | None = Field(default=None, description="required without missions")
    context: _Sentence | None = Field(
        default=None, description="one sentence: the team, the product"
    )
    bullets: list[_Sentence] = _bullets()
    stack: list[_Word] = _stack()
    missions: list[Mission] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def _has_a_title_or_missions(self) -> Self:
        if self.title is None and not self.missions:
            raise ValueError(f"{self.organization}: give a title or missions")
        return self


class Project(_OptionalDates):
    """A personal project, done outside any job, as the user's CV lists it among
    its projects. Never a job, an internship or a mission of the experience."""

    name: _Line
    url: _Line | None = None
    context: _Sentence | None = Field(default=None, description="what it is")
    bullets: list[_Sentence] = _bullets()
    stack: list[_Word] = _stack()


class Education(_Strict):
    degree: _Long
    school: _Line
    location: _Line | None = None
    date: YearMonth = Field(description="when it was obtained, or will be")
    details: list[_Sentence] = Field(default_factory=list, max_length=3)


class SkillGroup(_Strict):
    category: _Line = Field(description="e.g. Languages, Cloud and DevOps")
    items: list[_Word] = Field(min_length=1, max_length=25)


class Language(_Strict):
    language: _Line
    level: _Line = Field(description="e.g. Native, Fluent")
    detail: _Line | None = Field(default=None, description="e.g. TOEIC 975/990")


class Certification(_Strict):
    name: _Line
    issuer: _Line | None = None
    date: YearMonth | None = None


class CvDocument(_Strict):
    """A CV for one job. Write only the sections that get_cv lists, in its
    language, with facts from the user's CV only: pick and reword, never invent a
    job, a result or a skill, and leave a section empty when the CV has nothing
    for it. The dated entries are put in order by jobfinder."""

    header: Header
    summary: _Paragraph | None = Field(
        default=None,
        description="a few sentences: who the user is for this job, " + _FACTS,
    )
    experience: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    skills: list[SkillGroup] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    languages: list[Language] = Field(default_factory=list)
    interests: list[_Line] = Field(default_factory=list)

    def filled_sections(self) -> set[CvSection]:
        """The sections that have content."""
        contents: dict[CvSection, object] = {
            "summary": self.summary,
            "experience": self.experience,
            "projects": self.projects,
            "skills": self.skills,
            "education": self.education,
            "certifications": self.certifications,
            "languages": self.languages,
            "interests": self.interests,
        }
        return {section for section, content in contents.items() if content}


def extra_sections(cv: CvDocument, sections: list[CvSection]) -> list[CvSection]:
    """The sections that `cv` fills but the format leaves out. A section of the
    format that `cv` leaves empty is no problem: the user's CV may have nothing
    for it, and the PDF goes without it."""
    return sorted(cv.filled_sections() - set(sections))


def _latest_first(start: str, end: str | None) -> tuple[str, str]:
    # an ongoing entry ("9999-12") comes before the ones that ended
    return (end or "9999-12", start)


def in_order(cv: CvDocument) -> CvDocument:
    """`cv` with its dated entries latest first: the experience and the missions
    by their end then their start, the education and the certifications by their
    date. The projects, the skills and the rest keep the agent's order."""
    experience = [
        e.model_copy(
            update={
                "missions": sorted(
                    e.missions,
                    key=lambda m: _latest_first(m.start, m.end),
                    reverse=True,
                )
            }
        )
        for e in sorted(
            cv.experience, key=lambda e: _latest_first(e.start, e.end), reverse=True
        )
    ]
    return cv.model_copy(
        update={
            "experience": experience,
            "education": sorted(cv.education, key=lambda e: e.date, reverse=True),
            "certifications": sorted(
                cv.certifications, key=lambda c: c.date or "", reverse=True
            ),
        }
    )

"""The facts of the user's CV (`cv.yaml`): what a CV may state, and nothing else.

The dates, the employers, the degrees come from here and never from the text an
agent writes (`jobfinder.cv.document`): the agent picks entries by their `id` and
words what it says about them, `jobfinder.cv.resolve` puts the facts back.
"""

from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from jobfinder.errors import readable_errors
from jobfinder.user_files import UserFiles

_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_Id = Annotated[
    str,
    StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"),
    Field(description="unique, the agent picks the entry by it"),
]
YearMonth = Annotated[
    str,
    StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    Field(description='"YYYY-MM"'),
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _check_period(start: str, end: str | None) -> None:
    if end is not None and end < start:  # "YYYY-MM" sorts like the dates
        raise ValueError(f"ends ({end}) before it starts ({start})")


class Contact(_Strict):
    name: _Text
    email: _Text | None = None
    phone: _Text | None = None
    location: _Text | None = None
    links: list[_Text] = Field(default_factory=list)


class Entry(_Strict):
    """What a job, a mission or a project says about itself."""

    context: _Text | None = Field(default=None, description="the team, the product")
    bullets: list[_Text] = Field(default_factory=list)
    stack: list[_Text] = Field(default_factory=list)


class _Dated(Entry):
    id: _Id
    start: YearMonth
    end: YearMonth | None = Field(default=None, description="null: ongoing")

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> Self:
        _check_period(self.start, self.end)
        return self

    @property
    def recency(self) -> tuple[bool, str, str]:
        """Larger for the more recent: the ongoing ones, then by end, then by start."""
        return (self.end is None, self.end or "", self.start)


class Mission(_Dated):
    """A mission of a consultant at a client of the employer, inside its job."""

    organization: _Text = Field(description="the client")
    location: _Text | None = None
    title: _Text


class Job(_Dated):
    """A job at an employer. A consultant's job also has its missions, one per
    client; its own title is then optional."""

    organization: _Text = Field(description="the employer")
    location: _Text | None = None
    title: _Text | None = Field(default=None, description="required without missions")
    missions: list[Mission] = Field(default_factory=list)

    @model_validator(mode="after")
    def _has_a_title_or_missions(self) -> Self:
        if self.title is None and not self.missions:
            raise ValueError(f"{self.id}: give a title or missions")
        return self


class Project(Entry):
    """A personal project, done outside any job."""

    id: _Id
    name: _Text
    url: _Text | None = None
    start: YearMonth | None = None
    end: YearMonth | None = Field(
        default=None, description="null: ongoing, or no dates without a start"
    )

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> Self:
        if self.start is None:
            if self.end is not None:
                raise ValueError(f"{self.id}: ends ({self.end}) with no start")
        else:
            _check_period(self.start, self.end)
        return self


class SkillGroup(_Strict):
    category: _Text
    items: list[_Text] = Field(min_length=1)


class Education(_Strict):
    id: _Id
    degree: _Text
    school: _Text
    location: _Text | None = None
    date: YearMonth = Field(description="when it was obtained, or will be")
    details: list[_Text] = Field(default_factory=list)


class Certification(_Strict):
    id: _Id
    name: _Text
    issuer: _Text | None = None
    date: YearMonth | None = None


class Language(_Strict):
    language: _Text
    level: _Text
    detail: _Text | None = None


class CvSource(_Strict):
    """The user's CV, as the facts an agent may use to write one for a job."""

    header: Contact
    title: _Text | None = Field(default=None, description="the usual role")
    summary: _Text | None = Field(default=None, description="who the user is")
    experience: list[Job] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    skills: list[SkillGroup] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    languages: list[Language] = Field(default_factory=list)
    interests: list[_Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ids_are_unique(self) -> Self:
        ids = [
            *(job.id for job in self.experience),
            *(m.id for job in self.experience for m in job.missions),
            *(p.id for p in self.projects),
            *(e.id for e in self.education),
            *(c.id for c in self.certifications),
        ]
        if twice := sorted({i for i in ids if ids.count(i) > 1}):
            raise ValueError(f"ids used more than once: {', '.join(twice)}")
        return self


def build_cv_source(data: dict[str, Any]) -> CvSource:
    return CvSource.model_validate(data)


def load_cv_source(user_files: UserFiles) -> CvSource:
    """The user's `cv.yaml`. Raises ConfigError, naming the file."""
    with readable_errors(user_files.cv_path):
        return build_cv_source(user_files.read_cv())

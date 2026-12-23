"""What an agent sends to write a CV: the words, for the entries of the user's CV
(`jobfinder.cv.source`) that it picks by their `id`. The facts (dates, employers,
degrees) are never in it: `jobfinder.cv.resolve` takes them from the source, and
`jobfinder.cv.layout` lays the result out. The agent never decides the format.

The descriptions of the fields are the agent's instructions: it reads them in the
input schema of the `write_cv` tool.
"""

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


def _text(max_length: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


# A CV is one page (MAX_PAGES): the limits keep each part short enough for it.
MAX_PAGES = 1

_Word = Annotated[str, _text(40)]  # an item of a stack or of a skill group
_Line = Annotated[str, _text(100)]  # a title, a category
_Sentence = Annotated[str, _text(220)]  # a bullet, a context
_Paragraph = Annotated[str, _text(400)]  # the summary
_Id = Annotated[str, _text(100)]

_FACTS = "from the user's CV only, never made up"


def _bullets() -> Any:
    return Field(
        default_factory=list,
        max_length=5,
        description="what was done and its results, " + _FACTS + "; worded for the "
        "job, the most relevant first, starting with an action verb; the CV is one "
        "page: 3 to 5 for the latest job, fewer for the others",
    )


def _stack() -> Any:
    return Field(
        default_factory=list,
        max_length=8,
        description="the 5 to 8 technologies of the entry that matter most for the "
        "job, taken from its stack in the user's CV, the most relevant first",
    )


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EntryText(_Strict):
    """What the CV says about a mission, a job or a project of the user's CV: the
    entry is picked by its id, its dates, employer and title are the user's."""

    id: _Id = Field(description="the id of the entry in the user's CV")
    context: _Sentence | None = Field(
        default=None, description="one sentence: the team, the product, what it is"
    )
    bullets: list[_Sentence] = _bullets()
    stack: list[_Word] = _stack()


class JobText(EntryText):
    """A job, with the missions of a consultant's one that the CV tells."""

    missions: list[EntryText] = Field(
        default_factory=list,
        max_length=6,
        description="the ids of the job's missions in the user's CV",
    )


class SkillGroupText(_Strict):
    category: _Line = Field(
        description="a category of the user's CV, e.g. Languages, Cloud and DevOps"
    )
    items: list[_Word] = Field(
        min_length=1,
        max_length=15,
        description="skills of this category in the user's CV, the most relevant first",
    )


class CvDocument(_Strict):
    """A CV for one job. Write only the sections that get_cv lists, in its
    language, with facts from the user's CV only: pick the entries by their id and
    word them, never invent a job, a result or a skill, and leave a section empty
    when the CV has nothing for it. The CV is one page: pick what matters most for
    the job and leave the rest out, in short sentences. The dates, employers,
    degrees and the order of the dated entries are the user's: jobfinder puts them
    in."""

    title: _Line = Field(
        description="the role, worded for the job if the CV supports it, e.g. "
        "Backend engineer"
    )
    summary: _Paragraph | None = Field(
        default=None,
        description="a few sentences: who the user is for this job, " + _FACTS,
    )
    experience: list[JobText] = Field(default_factory=list)
    projects: list[EntryText] = Field(default_factory=list)
    skills: list[SkillGroupText] = Field(
        default_factory=list,
        max_length=6,
        description="a few categories, the ones that matter for the job",
    )
    education: list[_Id] = Field(
        default_factory=list, description="the ids of the degrees to show"
    )
    certifications: list[_Id] = Field(
        default_factory=list, description="the ids of the certifications to show"
    )
    languages: list[_Line] = Field(
        default_factory=list, description="the languages of the user's CV to show"
    )
    interests: list[_Line] = Field(
        default_factory=list, description="the interests of the user's CV to show"
    )

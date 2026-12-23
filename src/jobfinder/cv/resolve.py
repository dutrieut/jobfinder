"""From what an agent sends (`CvDocument`) and the user's CV (`CvSource`) to the CV
to lay out (`ResolvedCv`): the entries the agent picked by id, with their facts
from the source and the words of the agent, the dated ones latest first.
"""

from collections.abc import Callable, Iterable
from operator import attrgetter

from pydantic import BaseModel

from jobfinder.config import CvSection
from jobfinder.cv.document import CvDocument, EntryText, JobText, SkillGroupText
from jobfinder.cv.source import (
    Certification,
    Contact,
    CvSource,
    Education,
    Entry,
    Job,
    Language,
    Mission,
    Project,
    SkillGroup,
)


class CvDocumentError(ValueError):
    """The agent's CV does not match the user's: the message lists every problem."""


class ResolvedCv(BaseModel):
    """A CV ready to be laid out: every fact is the user's."""

    header: Contact
    title: str
    summary: str | None = None
    experience: list[Job] = []
    projects: list[Project] = []
    skills: list[SkillGroup] = []
    education: list[Education] = []
    certifications: list[Certification] = []
    languages: list[Language] = []
    interests: list[str] = []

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


def extra_sections(cv: ResolvedCv, sections: list[CvSection]) -> list[CvSection]:
    """The sections that `cv` fills but the format leaves out. A section of the
    format that `cv` leaves empty is no problem: the user's CV may have nothing
    for it, and the PDF goes without it."""
    return sorted(cv.filled_sections() - set(sections))


def _pick[T](
    what: str,
    wanted: Iterable[str],
    known: dict[str, T],
    problems: list[str],
    *,
    fold: bool = False,
) -> list[T]:
    """The entries of `known` named by `wanted`, in that order; the unknown or
    repeated names are added to `problems`."""
    found: list[T] = []
    seen: set[str] = set()
    index = {(k.casefold() if fold else k): v for k, v in known.items()}
    for name in wanted:
        key = name.casefold() if fold else name
        if key in seen:
            problems.append(f"{what} {name!r} is given twice")
        elif key not in index:
            problems.append(
                f"{what} {name!r} is not in the user's CV (it has: "
                f"{', '.join(known) or 'none'})"
            )
        else:
            found.append(index[key])
        seen.add(key)
    return found


def _stack(
    what: str, wanted: list[str], allowed: list[str], problems: list[str]
) -> list[str]:
    """`wanted` with the spelling of `allowed`; what is not allowed is a problem."""
    known = {item: item for item in allowed}
    return _pick(f"{what}: technology", wanted, known, problems, fold=True)


def _worded[E: Entry](entry: E, text: EntryText, what: str, problems: list[str]) -> E:
    return entry.model_copy(
        update={
            "context": text.context,
            "bullets": text.bullets,
            "stack": _stack(what, text.stack, entry.stack, problems),
        }
    )


def _job(job: Job, text: JobText, problems: list[str]) -> Job:
    what = f"experience {job.id!r}"
    missions = text.missions
    chosen = _pick(
        f"{what}: mission",
        [m.id for m in missions],
        {m.id: m for m in job.missions},
        problems,
    )
    texts = {m.id: m for m in missions}
    worded = [
        _worded(m, texts[m.id], f"mission {m.id!r}", problems)
        for m in chosen
        if m.id in texts
    ]
    if job.title is None and not worded:
        problems.append(f"{what} has no title of its own: pick some of its missions")
    return _worded(job, text, what, problems).model_copy(update={"missions": worded})


def _skills(
    texts: list[SkillGroupText], source: CvSource, problems: list[str]
) -> list[SkillGroup]:
    """The skill groups of `texts`, each with the skills the agent picked."""
    groups = {group.category: group for group in source.skills}
    skills = []
    for text in texts:
        found = _pick("skills category", [text.category], groups, problems, fold=True)
        for group in found:
            items = _pick(
                f"skills {group.category!r}: skill",
                text.items,
                {item: item for item in group.items},
                problems,
                fold=True,
            )
            skills.append(group.model_copy(update={"items": items}))
    return skills


def resolve(source: CvSource, document: CvDocument) -> ResolvedCv:
    """The CV that `document` describes, with the facts of `source`. Raises
    CvDocumentError listing everything that does not match."""
    problems: list[str] = []

    def by_id[T: Job | Project | Education | Certification](
        items: list[T],
    ) -> dict[str, T]:
        return {item.id: item for item in items}

    jobs = _pick(
        "experience",
        [t.id for t in document.experience],
        by_id(source.experience),
        problems,
    )
    job_texts = {t.id: t for t in document.experience}
    experience = [_job(job, job_texts[job.id], problems) for job in jobs]
    projects_picked = _pick(
        "project", [t.id for t in document.projects], by_id(source.projects), problems
    )
    project_texts = {t.id: t for t in document.projects}
    projects = [
        _worded(p, project_texts[p.id], f"project {p.id!r}", problems)
        for p in projects_picked
    ]
    education = _pick(
        "education", document.education, by_id(source.education), problems
    )
    certifications = _pick(
        "certification",
        document.certifications,
        by_id(source.certifications),
        problems,
    )
    languages = _pick(
        "language",
        document.languages,
        {entry.language: entry for entry in source.languages},
        problems,
        fold=True,
    )
    interests = _pick(
        "interest",
        document.interests,
        {i: i for i in source.interests},
        problems,
        fold=True,
    )
    skills = _skills(document.skills, source, problems)
    if problems:
        raise CvDocumentError(
            "the CV does not match the user's CV:\n"
            + "\n".join(f"- {problem}" for problem in problems)
        )
    return in_order(
        ResolvedCv(
            header=source.header,
            title=document.title,
            summary=document.summary,
            experience=experience,
            projects=projects,
            skills=skills,
            education=education,
            certifications=certifications,
            languages=languages,
            interests=interests,
        )
    )


def left_out(source: CvSource, cv: ResolvedCv) -> dict[CvSection, list[str]]:
    """What the user's CV has and `cv` leaves out, by section: the ids of the
    jobs, missions, projects, degrees and certifications, the categories of the
    skills, the languages and the interests. The sections with nothing left out
    are not in the result."""
    jobs = {job.id: job for job in cv.experience}
    experience = []
    for job in source.experience:
        if job.id not in jobs:
            experience.append(job.id)
            continue
        shown = {m.id for m in jobs[job.id].missions}
        experience += [m.id for m in job.missions if m.id not in shown]
    left: dict[CvSection, list[str]] = {
        "experience": experience,
        "projects": [p.id for p in source.projects if p.id not in _ids(cv.projects)],
        "skills": [
            g.category
            for g in source.skills
            if g.category not in {s.category for s in cv.skills}
        ],
        "education": [e.id for e in source.education if e.id not in _ids(cv.education)],
        "certifications": [
            c.id for c in source.certifications if c.id not in _ids(cv.certifications)
        ],
        "languages": [
            lang.language
            for lang in source.languages
            if lang.language not in {x.language for x in cv.languages}
        ],
        "interests": [i for i in source.interests if i not in cv.interests],
    }
    return {section: names for section, names in left.items() if names}


def _ids(entries: Iterable[Job | Project | Education | Certification]) -> set[str]:
    return {entry.id for entry in entries}


def in_order(cv: ResolvedCv) -> ResolvedCv:
    """`cv` with its dated entries latest first: the experience and the missions
    by their recency, the education and the certifications by their date. The
    projects, the skills and the rest keep the agent's order."""
    recency: Callable[[Job | Mission], tuple[bool, str, str]] = attrgetter("recency")
    experience = [
        e.model_copy(update={"missions": sorted(e.missions, key=recency, reverse=True)})
        for e in sorted(cv.experience, key=recency, reverse=True)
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

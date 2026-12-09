"""Filtering and sorting of the stored jobs, for the interfaces (the TUI first).

Keep the rules here, not in the interfaces: they all filter the same way.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from jobfinder.models import Job
from jobfinder.storage import StoredJob
from jobfinder.text_match import terms_pattern

if TYPE_CHECKING:
    from jobfinder.config import CompaniesConfig

Sort = Literal["score", "published"]
# "any": one of the words is enough; "all": every word must appear
TextMode = Literal["any", "all"]
# (ats, company slug) -> sectors of that company
CompanyTags = Mapping[tuple[str, str], Sequence[str]]


@dataclass(frozen=True, slots=True)
class JobFilter:
    """What to keep; a field left at its default does not filter."""

    q: str | None = None  # text in the title or the company
    uids: Iterable[str] = ()  # only these jobs
    ats: str | None = None
    company: str | None = None  # company slug
    scored: bool | None = None  # a score exists, or not
    applied: bool | None = None
    liked: bool | None = None
    expired: bool | None = None
    tags: Iterable[str] = ()  # sectors: the jobs of any of them
    min_score: float | None = None
    # whole words (case ignored) in the title, the location or the description
    text: Iterable[str] = ()
    text_mode: TextMode = "any"
    # first stored at or after this date (StoredJob.found_at)
    found_since: datetime | None = None


def company_tags(config: CompaniesConfig) -> dict[tuple[str, str], list[str]]:
    """The sectors of each company listed in the configuration."""
    return {
        (ats_name, company_config.slug): company_config.tags
        for ats_name, companies_config in config.ats.items()
        for company_config in companies_config
    }


def tags_of(tags: CompanyTags, job: Job) -> Sequence[str]:
    return tags.get((job.ats, job.company_slug), ())


def score_value(stored: StoredJob) -> float | None:
    return None if stored.score is None else stored.score.get("value")


def _date(stored: StoredJob) -> float:
    job = stored.job
    date = job.published_at or job.updated_at
    return date.timestamp() if date else float("-inf")


def _found_since(stored: StoredJob, since: datetime) -> bool:
    """Whether the store got the job at `since` or later. A job stored before
    found_at was recorded (found_at None) is not kept: its date is unknown."""
    date = stored.found_at
    if date is None:
        return False
    return date >= since


def _searched_text(job: Job) -> str:
    return "\n".join(
        part for part in (job.title, job.location, job.description_md) if part
    )


def _text_matcher(terms: Iterable[str], mode: TextMode) -> Callable[[Job], bool] | None:
    """Whether a job has the words of `terms`; None when there is no word."""
    words = [term for term in map(str.strip, terms) if term]
    if not words:
        return None
    groups = [words] if mode == "any" else [[word] for word in words]
    patterns = [p for p in map(terms_pattern, groups) if p is not None]

    def matches(job: Job) -> bool:
        text = _searched_text(job)
        return all(pattern.search(text) for pattern in patterns)

    return matches


def text_excerpt(job: Job, terms: Iterable[str], width: int = 80) -> str | None:
    """The first passage of the description where one of `terms` appears, with
    about `width` characters on each side, on one line, cut between words; None
    when no term is in the description (it may be in the title or the location).
    """
    pattern = terms_pattern(terms)
    if pattern is None or not job.description_md:
        return None
    text = " ".join(job.description_md.split())
    match = pattern.search(text)
    if match is None:
        return None
    return _around(text, match, width)


def _around(text: str, match: re.Match[str], width: int) -> str:
    start = max(0, match.start() - width)
    end = min(len(text), match.end() + width)
    if start > 0:
        space = text.find(" ", start, match.start())
        start = start if space == -1 else space + 1
    if end < len(text):
        space = text.rfind(" ", match.end(), end)
        end = end if space == -1 else space
    head = "…" if start > 0 else ""
    tail = "…" if end < len(text) else ""
    return f"{head}{text[start:end]}{tail}"


def _sort_key(sort: Sort) -> Callable[[StoredJob], tuple]:
    if sort == "published":
        return lambda s: (-_date(s), s.job.uid)
    # best score first, jobs without a value last
    return lambda s: (
        score_value(s) is None,
        -(score_value(s) or 0),
        -_date(s),
        s.job.uid,
    )


def select_jobs(
    entries: Iterable[StoredJob],
    job_filter: JobFilter | None = None,
    *,
    sort: Sort = "score",
    tags: CompanyTags | None = None,
) -> list[StoredJob]:
    """The entries matching the filter, sorted. `tags` gives the sectors of the
    companies, to filter on them."""
    f = job_filter or JobFilter()
    needle = f.q.casefold() if f.q else None
    wanted = {tag.casefold() for tag in f.tags}
    only = set(f.uids)
    company_sectors = tags or {}
    has_text = _text_matcher(f.text, f.text_mode)

    def keep(stored: StoredJob) -> bool:
        job = stored.job
        value = score_value(stored)
        return (
            (not only or job.uid in only)
            and (f.ats is None or job.ats == f.ats)
            and (f.company is None or job.company_slug == f.company)
            and (f.scored is None or (stored.score is not None) == f.scored)
            and (f.applied is None or (stored.applied_at is not None) == f.applied)
            and (f.liked is None or (stored.liked_at is not None) == f.liked)
            and (f.expired is None or (stored.expired_at is not None) == f.expired)
            and (
                not wanted
                or not wanted.isdisjoint(
                    t.casefold() for t in tags_of(company_sectors, job)
                )
            )
            and (f.min_score is None or (value is not None and value >= f.min_score))
            and (
                needle is None
                or needle in (job.title or "").casefold()
                or needle in job.company.casefold()
            )
            and (has_text is None or has_text(job))
            and (f.found_since is None or _found_since(stored, f.found_since))
        )

    return sorted((s for s in entries if keep(s)), key=_sort_key(sort))

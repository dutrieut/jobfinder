"""Filtering and sorting of the stored jobs, used by the TUI."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from jobfinder.models import Job
from jobfinder.storage import StoredJob

if TYPE_CHECKING:
    from jobfinder.config import CompaniesConfig

Sort = Literal["score", "published"]
# (ats, company slug) -> sectors of that company
CompanyTags = Mapping[tuple[str, str], Sequence[str]]


@dataclass(frozen=True, slots=True)
class JobFilter:
    """What to keep; a field left at its default does not filter."""

    q: str | None = None  # text in the title or the company
    ats: str | None = None
    company: str | None = None  # company slug
    scored: bool | None = None  # a score exists, or not
    applied: bool | None = None
    liked: bool | None = None
    expired: bool | None = None
    tags: Iterable[str] = ()  # sectors: the jobs of any of them
    min_score: float | None = None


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
    company_sectors = tags or {}

    def keep(stored: StoredJob) -> bool:
        job = stored.job
        value = score_value(stored)
        return (
            (f.ats is None or job.ats == f.ats)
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
        )

    return sorted((s for s in entries if keep(s)), key=_sort_key(sort))

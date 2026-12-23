"""What the tools of the MCP server return: pydantic models, so that the client gets
both the JSON text and its schema (structured output)."""

from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel, Field

from jobfinder.config import CvSection
from jobfinder.cv.source import CvSource
from jobfinder.job_query import score_value
from jobfinder.storage import StoredJob


class JobSummary(BaseModel):
    """A job in a list: enough to sort them, `get_job` gives the rest."""

    uid: str
    title: str | None
    company: str
    location: str | None
    url: str | None
    published_at: datetime | None
    found_at: datetime | None = Field(
        description="when jobfinder first stored it; null if stored before this was "
        "recorded"
    )
    scored: bool
    score: float | None = Field(
        description="0-100; null when not scored or rejected by a knockout"
    )
    liked: bool
    applied: bool
    expired: bool = Field(description="no longer listed by its company")
    excerpt: str | None = Field(
        default=None,
        description="the passage of the description around the first word of `text` "
        "found",
    )

    @classmethod
    def of(cls, stored: StoredJob, excerpt: str | None = None) -> Self:
        job = stored.job
        return cls(
            uid=job.uid,
            title=job.title,
            company=job.company,
            location=job.location,
            url=job.url,
            published_at=job.published_at,
            found_at=stored.found_at,
            scored=stored.score is not None,
            score=score_value(stored),
            liked=stored.liked_at is not None,
            applied=stored.applied_at is not None,
            expired=stored.expired_at is not None,
            excerpt=excerpt,
        )


class JobPage(BaseModel):
    total: int = Field(description="jobs matching the filters, on every page")
    offset: int
    jobs: list[JobSummary]


class ShownJobs(JobPage):
    """What `show_jobs` returns: the first page of `list_jobs`, and a notice when the
    client cannot display the jobs view."""

    notice: str | None = Field(
        default=None,
        description="set when the client cannot display the view: the user then sees "
        "none of these jobs",
    )


class JobDetail(BaseModel):
    """A job with its description and the details of its score."""

    uid: str
    ats: str
    company: str
    company_slug: str
    title: str | None
    location: str | None
    url: str | None
    published_at: datetime | None
    updated_at: datetime | None
    description_md: str | None = Field(description="the description as Markdown")
    extra: dict[str, Any] = Field(
        description="Read it: the data the job board sent that has no field of its "
        "own, often the most useful (the remote policy or workplace type, the "
        "salary, the team, the department...). The keys depend on the board."
    )
    found_at: datetime | None
    liked_at: datetime | None
    applied_at: datetime | None
    expired_at: datetime | None
    score: float | None = Field(
        description="0-100; null when not scored or rejected by a knockout"
    )
    score_details: dict[str, Any] | None = Field(
        description="the level and justification of each criterion and knockout; "
        "null when not scored"
    )
    scored_by: str | None = Field(
        description='"agent" for a score an agent gave, else the LLM model asked; '
        "null when not scored"
    )
    model_used: str | None = Field(
        description="the model that answered: the one a router such as "
        "openrouter/auto picked, else the same as scored_by; null when not scored"
    )

    @classmethod
    def of(cls, stored: StoredJob) -> Self:
        job = stored.job
        details = scored_by = model_used = None
        if stored.score is not None:
            meta = stored.score.get("meta")
            if isinstance(meta, dict):
                model_used = meta.get("model_used")
                if isinstance(meta.get("config"), dict):
                    scored_by = meta["config"].get("model_requested")
            # meta (model, hashes) only tells whether the score is up to date, and
            # value is `score`
            details = {
                k: v for k, v in stored.score.items() if k not in ("meta", "value")
            }
        return cls(
            uid=job.uid,
            ats=job.ats,
            company=job.company,
            company_slug=job.company_slug,
            title=job.title,
            location=job.location,
            url=job.url,
            published_at=job.published_at,
            updated_at=job.updated_at,
            description_md=job.description_md,
            extra=job.extra,
            found_at=stored.found_at,
            liked_at=stored.liked_at,
            applied_at=stored.applied_at,
            expired_at=stored.expired_at,
            score=score_value(stored),
            score_details=details,
            scored_by=scored_by,
            model_used=model_used,
        )


class CvBrief(BaseModel):
    """The user's CV, and the format of the ones `write_cv` makes."""

    cv: CvSource = Field(
        description="the user's CV: the facts a CV may state, and nothing else; "
        "write_cv takes its entries by their id"
    )
    allowed_sections: list[CvSection] = Field(
        description="the sections a CV may have, in their order; write one only if "
        "the user's CV has content for it, and never the others"
    )
    max_pages: int = Field(
        description="the CV is this many pages, no more: a longer one is refused"
    )
    language: str = Field(description='"en" or "fr": the language to write it in')


class CvFile(BaseModel):
    path: str = Field(description="where the PDF is: tell it to the user")
    pages: int
    page_fill: int = Field(
        description="how much of the page the CV takes, in percent: aim for 90 to "
        "100, and add back what the user's CV has (left_out) if it is lower"
    )
    left_out: dict[CvSection, list[str]] = Field(
        description="what the user's CV has and this one leaves out, by section: "
        "ids of entries, categories of skills, languages, interests"
    )
    advice: str | None = Field(
        description="what to do to improve the CV, when there is something"
    )


class Company(BaseModel):
    ats: str
    name: str
    slug: str = Field(description="what the `company` filter of list_jobs takes")
    tags: list[str] = Field(description="its sectors, for the `tags` filter")

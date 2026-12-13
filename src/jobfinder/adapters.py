from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field, replace
from functools import partial
from html import escape
from typing import Any

from jobfinder.models import Job, Target
from jobfinder.utils import html_to_markdown, parse_date, sanitize_html

Keep = Callable[[Job], bool]
# payload, target, filter, uids already stored -> the jobs to keep
Parse = Callable[[Any, Target, Keep, Collection[str]], Iterator[Job]]


# The fully consumed keys.
_GREENHOUSE_CONSUMED = frozenset(
    {
        "id",
        "title",
        "location",
        "absolute_url",
        "first_published",
        "updated_at",
        "content",
    }
)
_ASHBYHQ_CONSUMED = frozenset(
    {
        "id",
        "title",
        "location",
        "secondaryLocations",
        "jobUrl",
        "publishedAt",
        "descriptionHtml",
    },
)
_LEVER_CONSUMED = frozenset(
    {
        "id",
        "text",
        "hostedUrl",
        "createdAt",
        "opening",
        "description",
        "descriptionBody",
        "lists",
        "additional",
    },
)
_ASHBYHQ_IGNORED = frozenset({"descriptionPlain"})
_LEVER_IGNORED = frozenset(
    {"openingPlain", "descriptionPlain", "descriptionBodyPlain", "additionalPlain"}
)


def _describe(
    job: Job,
    keep: Keep,
    known: Collection[str],
    describe: Callable[[], str],
) -> Job | None:
    """The job with its markdown description, if it passes the filter and is new."""
    if not keep(job):
        return None
    if job.uid in known:  # already stored: add_jobs ignores it, quitting
        return job
    description_md = describe()
    return replace(job, description_md=description_md)


def _extra(
    raw: dict[str, Any],
    consumed: Collection[str],
    ignored: Collection[str] = (),
) -> dict[str, Any]:
    return {k: v for k, v in raw.items() if k not in consumed and k not in ignored}


def _md(raw: str | None, unescape: bool = False) -> str:
    return html_to_markdown(sanitize_html(raw, unescape=unescape))


@dataclass(frozen=True, slots=True)
class Adapter:
    parse: Parse
    params: dict[str, str] = field(default_factory=dict)


ADAPTERS: dict[str, Adapter] = {}


def register(
    ats: str, params: dict[str, str] | None = None
) -> Callable[[Parse], Parse]:
    """Registers ATS parsing function"""

    def decorator(func: Parse) -> Parse:
        ADAPTERS[ats] = Adapter(parse=func, params=params or {})
        return func

    return decorator


@register("greenhouse", params={"content": "true"})
def parse_greenhouse(
    payload: Any, target: Target, keep: Keep, known: Collection[str]
) -> Iterator[Job]:
    for raw in payload.get("jobs", []):
        light = Job(
            ats=target.ats,
            company=target.name,
            company_slug=target.slug,
            job_id=str(raw["id"]),
            title=raw.get("title"),
            location=(raw.get("location") or {}).get("name"),
            url=raw.get("absolute_url"),
            published_at=parse_date(raw.get("first_published")),
            updated_at=parse_date(raw.get("updated_at")),
            extra=_extra(raw, _GREENHOUSE_CONSUMED),
        )
        job = _describe(
            light,
            keep,
            known,
            partial(_md, raw.get("content"), unescape=True),
        )
        if job is not None:
            yield job


@register("ashbyhq")
def parse_ashbyhq(
    payload: Any, target: Target, keep: Keep, known: Collection[str]
) -> Iterator[Job]:
    for raw in payload.get("jobs", []):
        locations = [
            raw.get("location"),
            *(
                secondary.get("location")
                for secondary in raw.get("secondaryLocations") or []
            ),
        ]
        location = ",".join(name for name in locations if name) or None
        light = Job(
            ats=target.ats,
            company=target.name,
            company_slug=target.slug,
            job_id=raw["id"],
            title=raw.get("title"),
            location=location,
            url=raw.get("jobUrl"),
            published_at=parse_date(raw.get("publishedAt")),
            extra=_extra(raw, _ASHBYHQ_CONSUMED, _ASHBYHQ_IGNORED),
        )
        job = _describe(
            light,
            keep,
            known,
            partial(_md, raw.get("descriptionHtml")),
        )
        if job is not None:
            yield job


@register("lever", params={"mode": "json"})
def parse_lever(
    payload: Any, target: Target, keep: Keep, known: Collection[str]
) -> Iterator[Job]:
    for raw in payload:
        description = raw.get("description")
        body = (
            [description]
            if description
            else [raw.get("opening"), raw.get("descriptionBody")]
        )
        html_parts = [
            *body,
            *(
                f"<h3>{escape(item.get('text', ''))}</h3>"
                f"<ul>{item.get('content', '')}</ul>"
                for item in raw.get("lists", [])
            ),
            raw.get("additional"),
        ]
        categories = raw.get("categories") or {}
        location = (
            ",".join(categories.get("allLocations") or [])
            or categories.get("location")
            or ""
        )
        light = Job(
            ats=target.ats,
            company=target.name,
            company_slug=target.slug,
            job_id=raw["id"],
            title=raw.get("text", ""),
            location=location,
            url=raw.get("hostedUrl"),
            published_at=parse_date(raw.get("createdAt")),
            extra=_extra(raw, _LEVER_CONSUMED, _LEVER_IGNORED),
        )
        job = _describe(
            light,
            keep,
            known,
            partial(_md, "".join(part for part in html_parts if part)),
        )
        if job is not None:
            yield job

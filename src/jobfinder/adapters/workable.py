from collections.abc import Collection, Iterator, Mapping
from functools import partial
from typing import Any, ClassVar

from jobfinder.adapters.base import FetchContext, Keep, get_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target
from jobfinder.utils import parse_date

_CONSUMED = frozenset(
    {
        "shortcode",
        "title",
        "city",
        "state",
        "country",
        "url",
        "published_on",
        "description",
    }
)
_IGNORED = frozenset(
    {
        "shortcode",
        "code",
        "shortlink",
        "application_url",
        "created_at",
    }
)

def _location(raw: dict[str, Any]) -> str | None:
    parts = [raw.get("city"), raw.get("state"), raw.get("country")]
    return ", ".join(part for part in parts if part) or None


class WorkableAdapter:
    params: ClassVar[Mapping[str, str] | None] = {"details": "true"}

    @staticmethod
    def parse(
        payload: Any, target: Target, keep: Keep, known: Collection[str]
    ) -> Iterator[Job]:
        for raw in payload.get("jobs", []):
            light = Job(
                ats=target.ats,
                company=target.name,
                company_slug=target.slug,
                job_id=raw["shortcode"],
                title=raw.get("title"),
                location=_location(raw),
                url=raw.get("url"),
                published_at=parse_date(raw.get("published_on")),
                extra=extra(raw, _CONSUMED, _IGNORED),
            )
            job = describe(
                light, keep, known, partial(md, raw.get("description"), unescape=True)
            )
            if job is not None:
                yield job

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        payload = await get_json(ctx, ctx.target.url, self.params)
        return list(self.parse(payload, ctx.target, ctx.keep, ctx.known))

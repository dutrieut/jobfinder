from collections.abc import Collection, Iterator, Mapping
from functools import partial
from typing import Any, ClassVar

from jobfinder.adapters.base import FetchContext, Keep, get_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target
from jobfinder.utils import parse_date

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


class GreenhouseAdapter:
    params: ClassVar[Mapping[str, str] | None] = {"content": "true"}

    @staticmethod
    def parse(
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
                extra=extra(raw, _GREENHOUSE_CONSUMED),
            )
            job = describe(
                light, keep, known, partial(md, raw.get("content"), unescape=True)
            )
            if job is not None:
                yield job

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        payload = await get_json(ctx, ctx.target.url, self.params)
        return list(self.parse(payload, ctx.target, ctx.keep, ctx.known))

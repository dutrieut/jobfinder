import asyncio
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from functools import partial
from typing import Any, ClassVar
from urllib.parse import urljoin

from jobfinder.adapters.base import FetchContext, Keep, get_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target

_CONCURRENCY = 5

_CONSUMED = frozenset(
    {
        "id",
        "name",
        "locations",
        "postedTs",
        "creationTs",
        "publicUrl",
        "positionUrl",
        "jobDescription",
    }
)
_IGNORED = frozenset(
    {
        "displayJobId",
        "standardizedLocations",
        "solrScore",
        "stars",
        "isHot",
        "atsJobId",
        "efcustomTextTextTimeType",
        "efcustomTextPcsPostingJobLevel",
        "jdHighlight",
        "positionUserActions",
    }
)


def _posted_date(payload: Any) -> datetime | None:
    """`postedTs` is in seconds (`parse_date` reads integers as milliseconds), and
    0.0 when the job has no publication date: the creation date is used then."""
    seconds = payload.get("postedTs") or payload.get("creationTs")
    return datetime.fromtimestamp(seconds, UTC) if seconds else None


def _light(payload: Any, target: Target) -> Job:
    """The job without its description. The listing has no publicUrl, the detail has."""
    return Job(
        ats=target.ats,
        company=target.name,
        company_slug=target.slug,
        job_id=str(payload["id"]),
        title=payload["name"],
        location=", ".join(payload.get("locations") or []),
        url=payload.get("publicUrl") or urljoin(target.url, payload["positionUrl"]),
        published_at=_posted_date(payload),
        extra=extra(payload, _CONSUMED, _IGNORED),
    )


class EightfoldAdapter:
    params: ClassVar[Mapping[str, str] | None] = None

    @staticmethod
    def parse(
        payload: Any, target: Target, keep: Keep, known: Collection[str]
    ) -> Job | None:
        return describe(
            _light(payload, target),
            keep,
            known,
            partial(md, payload.get("jobDescription") or ""),
        )

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        semaphore = asyncio.Semaphore(_CONCURRENCY)

        async def get(url: str, params: dict[str, str] | None = None) -> Any:
            async with semaphore:
                return (await get_json(ctx, url, params))["data"]

        async def build(position: Any) -> Job | None:
            light = _light(position, ctx.target)
            if not ctx.keep(light):
                return None
            if light.uid in ctx.known:
                return light
            detail = await get(ctx.target.detail_url(position["id"]))
            return self.parse({**position, **detail}, ctx.target, ctx.keep, ctx.known)

        first = await get(ctx.target.url, {"start": "0"})
        size = len(first["positions"])
        starts = range(size, first["count"], size) if size else ()
        rest = await asyncio.gather(
            *(get(ctx.target.url, {"start": str(start)}) for start in starts)
        )
        # a job moves from a page to the next one when the listing changes: once only
        positions = {
            p["id"]: p for page in (first, *rest) for p in page["positions"]
        }.values()

        built = await asyncio.gather(*(build(p) for p in positions))
        return list({job.uid: job for job in built if job}.values())

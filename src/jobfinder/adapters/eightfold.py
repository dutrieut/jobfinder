import asyncio
from collections.abc import Collection, Mapping
from functools import partial
from typing import Any, ClassVar
from urllib.parse import urljoin

from jobfinder.adapters.base import FetchContext, Keep, get_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target
from jobfinder.utils import parse_date

_CONCURRENCY = 5

_CONSUMED = frozenset(
    {
        "id",
        "name",
        "locations",
        "postedTs",
        "creationTs",
        "publicUrl",
        "job_description",
    }
)
_IGNORED = frozenset(
    {
        "displayJobId",
        "standardizedLocations",
        "solrScore",
        "stars",
        "creationTs",
        "isHot",
        "atsJobid",
        "positionUrl",
        "efcustomTextTextTimeType",
        "efcustomTextPcsPostingJobLevel",
        "jdHighlight",
        "positionUserActions",
    }
)


def _posted_date(payload: Any) -> int | None:
    return payload.get("postedTs") or payload.get("creationTs")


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
        published_at=parse_date(_posted_date(payload)),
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
            partial(md, payload.get("job_description") or ""),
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
        positions = [p for page in (first, *rest) for p in page["positions"]]

        built = await asyncio.gather(*(build(p) for p in positions))
        return list({job.uid: job for job in built if job}.values())

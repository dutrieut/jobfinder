import asyncio
from collections.abc import Collection, Mapping
from functools import partial
from html import escape
from typing import Any, ClassVar

from jobfinder.adapters.base import FetchContext, Keep, get_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target
from jobfinder.utils import parse_date

_CONCURRENCY = 10
_CONSUMED = frozenset(
    {
        "id",
        "name",
        "postingUrl",
        "first_published",
        "releasedDate",
        "jobAd",
    }
)
_IGNORED = frozenset(
    {
        "uuid",
        "jobAdId",
        "defaultJobAd",
        "refNumber",
        "company",
        "visibility",
        "creator",
        "applyUrl",
        "referralUrl",
    }
)
_SECTIONS = (
    "companyDescription",
    "jobDescription",
    "qualifications",
    "additionalInformation",
)


def _html_parts(job_ad: dict[str, Any]) -> list[str]:
    sections = job_ad.get("sections") or {}
    parts = []
    for key in _SECTIONS:
        section = sections.get(key) or {}
        text = section.get("text")
        if not text:
            continue
        title = section.get("title")
        parts.append(f"<h2>{escape(title)}</h2>{text}" if title else text)
    return parts


def _light(payload: Any, target: Target) -> Job:
    """The job without its description. The listing has no postingUrl,
    the detail has."""
    return Job(
        ats=target.ats,
        company=target.name,
        company_slug=target.slug,
        job_id=payload["id"],
        title=payload["name"],
        location=payload["location"]["fullLocation"],
        url=payload.get("postingUrl")
        or f"https://jobs.smartrecruiters.com/{target.slug}/{payload['id']}",
        published_at=parse_date(payload["releasedDate"]),
        extra=extra(payload, _CONSUMED, _IGNORED),
    )


class SmartRecruitersAdapter:
    params: ClassVar[Mapping[str, str] | None] = None
    page_size: ClassVar[int] = 100

    @staticmethod
    def parse(
        payload: Any, target: Target, keep: Keep, known: Collection[str]
    ) -> Job | None:
        html_parts = _html_parts(payload.get("jobAd") or {})
        return describe(
            _light(payload, target),
            keep,
            known,
            partial(md, "".join(part for part in html_parts if part)),
        )

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        semaphore = asyncio.Semaphore(_CONCURRENCY)

        async def get(url: str, params: dict[str, str] | None = None) -> Any:
            async with semaphore:
                return await get_json(ctx, url, params)

        async def build(content: Any) -> Job | None:
            light = _light(content, ctx.target)
            if not ctx.keep(light):
                return None
            if light.uid in ctx.known:
                return light
            detail = await get(ctx.target.detail_url(content["id"]))
            return self.parse({**content, **detail}, ctx.target, ctx.keep, ctx.known)

        def page_params(offset: int) -> dict[str, str]:
            return {"limit": str(self.page_size), "offset": str(offset)}

        first = await get(ctx.target.url, page_params(0))
        size = len(first["content"])
        offsets = range(size, first["totalFound"], size) if size else ()
        rest = await asyncio.gather(
            *(get(ctx.target.url, page_params(offset)) for offset in offsets)
        )
        # a job moves from a page to the next one when the listing changes: once only
        contents = {
            c["id"]: c for page in (first, *rest) for c in page["content"]
        }.values()

        built = await asyncio.gather(*(build(c) for c in contents))
        return list({job.uid: job for job in built if job}.values())

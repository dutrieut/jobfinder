from collections.abc import Collection, Mapping
from functools import partial
from html import escape
from typing import Any, ClassVar

from jobfinder.adapters.base import FetchContext, Keep, get_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target
from jobfinder.utils import parse_date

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
_SECTIONS = (
    "companyDescription",
    "jobDescription",
    "qualifications",
    "additionalInformation",
)


def _smartrecruiters_html_parts(job_ad: dict[str, Any]) -> list[str]:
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


class SmartRecruitersAdapter:
    params: ClassVar[Mapping[str, str] | None] = None
    page_size: ClassVar[int] = 100

    @staticmethod
    def parse(
        payload: Any, target: Target, keep: Keep, known: Collection[str]
    ) -> Job | None:
        light = Job(
            ats=target.ats,
            company=target.name,
            company_slug=target.slug,
            job_id=payload["id"],
            title=payload["name"],
            location=payload["location"]["fullLocation"],
            url=payload["postingUrl"],
            published_at=parse_date(payload["releasedDate"]),
            extra=extra(payload, _CONSUMED),
        )
        html_parts = _smartrecruiters_html_parts(payload.get("jobAd") or {})
        job = describe(
            light,
            keep,
            known,
            partial(md, "".join(part for part in html_parts if part)),
        )
        return job

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        jobs = []
        offset = 0
        while True:
            page = await get_json(
                ctx,
                ctx.target.url,
                {"limit": str(self.page_size), "offset": str(offset)},
            )
            contents = page["content"]
            for content in contents:
                payload = await get_json(ctx, ctx.target.detail_url(content["id"]))
                job = self.parse(payload, ctx.target, ctx.keep, ctx.known)
                if job:
                    jobs.append(job)
            offset += len(contents)
            if not contents or offset >= page["totalFound"]:
                return jobs

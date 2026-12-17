from collections.abc import Collection, Iterator, Mapping
from functools import partial
from typing import Any, ClassVar

from jobfinder.adapters.base import FetchContext, Keep, get_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target
from jobfinder.utils import parse_date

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
_ASHBYHQ_IGNORED = frozenset({"descriptionPlain"})


class AshbyAdapter:
    params: ClassVar[Mapping[str, str] | None] = None

    @staticmethod
    def parse(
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
                extra=extra(raw, _ASHBYHQ_CONSUMED, _ASHBYHQ_IGNORED),
            )
            job = describe(
                light,
                keep,
                known,
                partial(md, raw.get("descriptionHtml")),
            )
            if job is not None:
                yield job

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        payload = await get_json(ctx, ctx.target.url, self.params)
        return list(self.parse(payload, ctx.target, ctx.keep, ctx.known))

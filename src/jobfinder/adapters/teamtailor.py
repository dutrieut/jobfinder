from collections.abc import Collection, Iterator, Mapping
from functools import partial
from typing import Any, ClassVar

from jobfinder.adapters.base import FetchContext, Keep, get_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target
from jobfinder.utils import parse_date

_CONSUMED = frozenset(
    {
        "id",
        "title",
        "url",
        "date_published",
        "content_html",
    }
)
_IGNORED = frozenset(
    {
        "_jobposting.@context",
        "_jobposting.@type",
        "_jobposting.title",
        "_jobposting.description",
        "_jobposting.identifier",
        "_jobposting.datePosted",
        "_jobposting.directApply",
        "_jobposting.hiringOrganization",
    }
)


def _location(raw: dict[str, Any]) -> str | None:
    places = (raw.get("_jobposting") or {}).get("jobLocation") or []
    if isinstance(places, dict):  # schema.org allows a single place
        places = [places]
    names: list[str] = []
    for place in places:
        address = place.get("address") or {}
        parts = (
            address.get("addressLocality"),
            address.get("addressRegion"),
            address.get("addressCountry"),
        )
        name = ", ".join(part.strip() for part in parts if part)
        if name and name not in names:
            names.append(name)
    return ", ".join(names) or None


class TeamtailorAdapter:
    params: ClassVar[Mapping[str, str] | None] = None

    @staticmethod
    def parse(
        payload: Any, target: Target, keep: Keep, known: Collection[str]
    ) -> Iterator[Job]:
        for raw in payload.get("items", []):
            light = Job(
                ats=target.ats,
                company=target.name,
                company_slug=target.slug,
                job_id=raw["id"],
                title=raw.get("title"),
                location=_location(raw),
                url=raw.get("absolute_url"),
                published_at=parse_date(raw.get("date_published")),
                extra=extra(raw, _CONSUMED, _IGNORED),
            )
            job = describe(
                light, keep, known, partial(md, raw.get("content_html"), unescape=True)
            )
            if job is not None:
                yield job

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        payload = await get_json(ctx, ctx.target.url, self.params)
        return list(self.parse(payload, ctx.target, ctx.keep, ctx.known))

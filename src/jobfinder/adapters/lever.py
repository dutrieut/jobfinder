from collections.abc import Collection, Iterator, Mapping
from functools import partial
from html import escape
from typing import Any, ClassVar

from jobfinder.adapters.base import FetchContext, Keep, get_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target
from jobfinder.utils import parse_date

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
_LEVER_IGNORED = frozenset(
    {"openingPlain", "descriptionPlain", "descriptionBodyPlain", "additionalPlain"}
)


def parse(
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
                f"<h3>{escape(item.get('text', ''))}</h3>{item.get('content', '')}"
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
            extra=extra(raw, _LEVER_CONSUMED, _LEVER_IGNORED),
        )
        job = describe(
            light,
            keep,
            known,
            partial(md, "".join(part for part in html_parts if part)),
        )
        if job is not None:
            yield job


class LeverAdapter:
    params: ClassVar[Mapping[str, str] | None] = {"mode": "json"}

    @staticmethod
    def parse(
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
                    f"<h3>{escape(item.get('text', ''))}</h3>{item.get('content', '')}"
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
                extra=extra(raw, _LEVER_CONSUMED, _LEVER_IGNORED),
            )
            job = describe(
                light,
                keep,
                known,
                partial(md, "".join(part for part in html_parts if part)),
            )
            if job is not None:
                yield job

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        payload = await get_json(ctx, ctx.target.url, self.params)
        return list(self.parse(payload, ctx.target, ctx.keep, ctx.known))

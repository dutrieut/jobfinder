import xml.etree.ElementTree as ET
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from functools import partial
from typing import Any, ClassVar

from jobfinder.adapters.base import FetchContext, Keep, get_xml
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.models import Job, Target

_ATOM = "{http://www.w3.org/2005/Atom}"
_CONSUMED = frozenset({"id", "title", "url", "location", "updated", "description"})
_IGNORED = frozenset({"author", "summary", "content"})


def _entry(element: ET.Element) -> dict[str, Any]:
    """An Atom entry as a flat mapping. `<department><name>X</name></department>`
    becomes `department: "X"`, the alternate link becomes `url`."""
    payload: dict[str, Any] = {}
    for child in element:
        key = child.tag.removeprefix(_ATOM)
        if key == "link":
            if child.get("rel") == "alternate":
                payload["url"] = child.get("href")
            continue
        name = child.find(f"{_ATOM}name")
        payload[key] = ((name if name is not None else child).text or "").strip()
    return payload


class HomerunAdapter:
    params: ClassVar[Mapping[str, str] | None] = None

    @staticmethod
    def parse(
        payload: Any, target: Target, keep: Keep, known: Collection[str]
    ) -> Job | None:
        light = Job(
            ats=target.ats,
            company=target.name,
            company_slug=target.slug,
            job_id=payload["id"],
            title=payload["title"],
            location=payload.get("location", ""),
            url=payload["url"],
            published_at=datetime.fromisoformat(payload["updated"]).replace(tzinfo=UTC),
            extra=extra(payload, _CONSUMED, _IGNORED),
        )
        return describe(
            light,
            keep,
            known,
            partial(md, payload.get("description") or ""),
        )

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        feed = await get_xml(ctx, ctx.target.url)
        jobs = (
            self.parse(_entry(entry), ctx.target, ctx.keep, ctx.known)
            for entry in feed.iter(f"{_ATOM}entry")
        )
        return [job for job in jobs if job]

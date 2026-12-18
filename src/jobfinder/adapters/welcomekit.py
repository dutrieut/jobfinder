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
        "name",
        "websites_urls",
        "published_at",
        "description",
        "profile",
        "recruitment_process",
    }
)

_IGNORED = frozenset(
    {
        "reference",
        "slug",
        "created_at",
        "cms_sites_references",
    }
)

_SECTIONS = (
    ("description", "About the job"),
    ("profile", "Profile"),
    ("recruitment_process", "Recruitment process"),
)


def _location(raw: dict[str, Any]) -> str | None:
    offices = raw.get("offices") or ([raw["office"]] if raw.get("office") else [])
    names: list[str] = []
    for office in offices:
        country = office.get("country") or {}
        parts = (
            office.get("city"),
            country.get("en") or country.get("fr"),
        )
        name = ", ".join(part for part in parts if part)
        if name and name not in names:
            names.append(name)
    return "; ".join(names) or None


def _url(raw: dict[str, Any]) -> str | None:
    websites = [w for w in raw.get("websites_urls") or [] if w.get("url")]
    for website in websites:
        if website.get("website_reference") == "wttj_fr":
            return website["url"]
    return websites[0]["url"] if websites else None


def _description(raw: dict[str, Any]) -> str | None:
    """The HTML of the description: each non-empty section under its title."""
    html = "".join(
        f"<h2>{title}</h2>{raw[key]}" for key, title in _SECTIONS if raw.get(key)
    )
    return html or None


class WelcomekitAdapter:
    params: ClassVar[Mapping[str, str] | None] = None

    @staticmethod
    def parse(
        payload: Any, target: Target, keep: Keep, known: Collection[str]
    ) -> Iterator[Job]:
        for raw in payload.get("jobs") or []:
            light = Job(
                ats=target.ats,
                company=target.name,
                company_slug=target.slug,
                job_id=raw["id"],
                title=raw.get("name"),
                location=_location(raw),
                url=_url(raw),
                published_at=parse_date(raw.get("published_at")),
                extra=extra(raw, _CONSUMED, _IGNORED),
            )
            job = describe(light, keep, known, partial(md, _description(raw)))
            if job is not None:
                yield job

    async def fetch(self, ctx: FetchContext) -> list[Job]:
        payload = await get_json(ctx, ctx.target.url, self.params)
        return list(self.parse(payload, ctx.target, ctx.keep, ctx.known))

import asyncio
import logging
import re
from collections.abc import Collection, Mapping
from functools import partial
from typing import Any, ClassVar

from jobfinder.adapters.base import FetchContext, Keep, get_json, post_json
from jobfinder.adapters.helpers import describe, extra, md
from jobfinder.countries import Country
from jobfinder.models import Job, Target
from jobfinder.utils import parse_date

logger = logging.getLogger(__name__)

_PAGE_SIZE = 20  # the most Workday accepts, a larger limit is an error
_CONCURRENCY = 5
_RESULT_CAP = 2000
# Workday server-side caps at most 2000 per query, newest first
# To read further, the listing is narrowed to `search.countries`

_MULTIPLE_LOCATIONS = re.compile(r"\d+ locations?", re.IGNORECASE)

_CONSUMED = frozenset(
    {
        "externalPath",
        "title",
        "location",
        "additionalLocations",
        "locationsText",
        "startDate",
        "externalUrl",
        "jobDescription",
    }
)
_IGNORED = frozenset(
    {
        "id",
        "jobPostingId",
        "jobPostingSiteId",
        "jobReqId",
        "postedOn",
        "bulletFields",
        "canApply",
        "posted",
        "includeResumeParsing",
    }
)


def _job_id(payload: Any) -> str:
    """The posting id: what follows the last `_` of `externalPath`, so
    `/job/Reading/Engineering-Delivery-Manager_R0349028-1` gives `R0349028-1`.

    It is built from the listing, so the uid is known without a detail request
    (the `id` of the detail is a hash that only the detail has).
    """
    return str(payload["externalPath"]).rsplit("_", 1)[-1]


def _public_url(target: Target, path: str) -> str:
    return (
        target.url.replace(f"/wday/cxs/{target.slug}", "").removesuffix("/jobs") + path
    )


def _light(payload: Any, target: Target) -> Job:
    """The job from the listing alone, or from the listing merged with the detail."""
    if payload.get("location"):
        location = ", ".join(
            [payload["location"], *(payload.get("additionalLocations") or [])]
        )
    else:
        location = payload.get("locationsText", "")
    start = payload.get("startDate")
    return Job(
        ats=target.ats,
        company=target.name,
        company_slug=target.slug,
        job_id=_job_id(payload),
        title=payload.get("title"),
        location=location,
        url=payload.get("externalUrl") or _public_url(target, payload["externalPath"]),
        published_at=parse_date(start) if start else None,
        extra=extra(payload, _CONSUMED, _IGNORED),
    )


def _country_facet(facets: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The facet of the countries of a listing: the one whose descriptor says it
    (`Country`, `Location Country`, `Countries`), whatever its parameter
    (`locationCountry`, `Country`, `Location_Country`, `a`...) and wherever it is: at
    the top level or inside the group `locationMainGroup`, whose values are facets
    too. None when the tenant has none (Cisco, Deloitte, Snap): the descriptor of
    `Locations` or `Site` names places, not countries."""
    raise NotImplementedError


def _facet_value_id(facet: dict[str, Any], country: Country) -> str | None:
    """The id of the value of `facet` that is `country`: its descriptor, folded, is
    one of `country.names`. None when the tenant has no job there."""
    raise NotImplementedError


class WorkdayAdapter:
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
        label = f"{ctx.target.ats}/{ctx.target.slug}"

        async def page(offset: int) -> Any:
            body = {
                "appliedFacets": {},
                "limit": _PAGE_SIZE,
                "offset": offset,
                "searchText": "",
            }
            async with semaphore:
                return await post_json(ctx, ctx.target.url, body)

        async def build(item: Any) -> Job | None:
            light = _light(item, ctx.target)
            if not ctx.prefilter_title(light):  # whatever the place, even unknown
                return None
            location = item.get("locationsText", "")
            # "2 Locations" says nothing about where, and some tenants give no
            # location in the listing: only the detail can be filtered then
            if (
                location
                and not _MULTIPLE_LOCATIONS.fullmatch(location)
                and not ctx.keep(light)
            ):
                return None
            if light.uid in ctx.known:
                return light
            async with semaphore:
                detail = await get_json(
                    ctx, ctx.target.detail_url(item["externalPath"])
                )
            return self.parse(
                {**item, **detail["jobPostingInfo"]}, ctx.target, ctx.keep, ctx.known
            )

        first = await page(0)
        total = first["total"]  # only the first page has it, the others say 0
        if total >= _RESULT_CAP:
            logger.warning(
                "%s : listing capped at %d jobs, the oldest are not seen", label, total
            )
        rest = await asyncio.gather(
            *(page(o) for o in range(_PAGE_SIZE, total, _PAGE_SIZE))
        )
        # a job moves from a page to the next one when the listing changes: once only
        items = {
            i["externalPath"]: i for p in (first, *rest) for i in p["jobPostings"]
        }.values()

        built = await asyncio.gather(*(build(i) for i in items))
        return list({job.uid: job for job in built if job}.values())

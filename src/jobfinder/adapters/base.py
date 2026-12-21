import xml.etree.ElementTree as ET
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol

import httpx

from jobfinder.countries import Country
from jobfinder.models import Job, Target

Keep = Callable[[Job], bool]


@dataclass(frozen=True, slots=True)
class FetchContext:
    session: httpx.AsyncClient
    target: Target
    keep: Keep
    prefilter_title: Keep  # the title alone, for the jobs whose place is not known yet
    known: Collection[str]
    timeout_s: float
    countries: tuple[Country, ...] = ()  # none: no filter by country, one pass


class Adapter(Protocol):
    params: ClassVar[Mapping[str, str] | None]

    async def fetch(self, ctx: FetchContext) -> list[Job]: ...


async def _send(
    ctx: FetchContext,
    method: str,
    url: str,
    params: Mapping[str, str] | None,
    body: Any,
) -> httpx.Response:
    target = httpx.URL(url).copy_merge_params(params) if params else url
    response = await ctx.session.request(
        method, target, json=body, timeout=ctx.timeout_s
    )
    response.raise_for_status()
    return response


async def get_json(
    ctx: FetchContext, url: str, params: Mapping[str, str] | None = None
) -> Any:
    return (await _send(ctx, "GET", url, params, None)).json()


async def post_json(
    ctx: FetchContext, url: str, body: Any, params: Mapping[str, str] | None = None
) -> Any:
    return (await _send(ctx, "POST", url, params, body)).json()


async def get_xml(
    ctx: FetchContext, url: str, params: Mapping[str, str] | None = None
) -> ET.Element:
    response = await _send(ctx, "GET", url, params, None)
    try:
        return ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise ValueError(f"invalid XML from {url}: {exc}") from exc

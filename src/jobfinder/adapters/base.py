import xml.etree.ElementTree as ET
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol

import httpx

from jobfinder.models import Job, Target

Keep = Callable[[Job], bool]


@dataclass(frozen=True, slots=True)
class FetchContext:
    session: httpx.AsyncClient
    target: Target
    keep: Keep
    known: Collection[str]
    timeout_s: float


class Adapter(Protocol):
    params: ClassVar[Mapping[str, str] | None]

    async def fetch(self, ctx: FetchContext) -> list[Job]: ...


async def get_json(
    ctx: FetchContext, url: str, params: Mapping[str, str] | None = None
) -> Any:
    target = httpx.URL(url).copy_merge_params(params) if params else url
    response = await ctx.session.get(target, timeout=ctx.timeout_s)
    response.raise_for_status()
    return response.json()


async def get_xml(
    ctx: FetchContext, url: str, params: Mapping[str, str] | None = None
) -> ET.Element:
    target = httpx.URL(url).copy_merge_params(params) if params else url
    response = await ctx.session.get(target, timeout=ctx.timeout_s)
    response.raise_for_status()
    try:
        return ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise ValueError(f"invalid XML from {url}: {exc}") from exc

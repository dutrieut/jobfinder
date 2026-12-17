from collections.abc import Callable, Collection, Iterator, Mapping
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

    def parse(
        self, payload: Any, target: Target, keep: Keep, known: Collection[str]
    ) -> Iterator[Job]: ...

    async def fetch(self, ctx: FetchContext) -> list[Job]: ...


async def get_json(
    ctx: FetchContext, url: str, params: Mapping[str, str] | None
) -> Any:
    target = httpx.URL(url).copy_merge_params(params) if params else url
    response = await ctx.session.get(target, timeout=ctx.timeout_s)
    response.raise_for_status()
    return response.json()

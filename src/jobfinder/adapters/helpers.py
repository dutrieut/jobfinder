from collections.abc import Callable, Collection
from dataclasses import replace
from typing import Any

from jobfinder.adapters.base import Keep
from jobfinder.models import Job
from jobfinder.utils import html_to_markdown, sanitize_html


def describe(
    job: Job,
    keep: Keep,
    known: Collection[str],
    describe: Callable[[], str],
) -> Job | None:
    """The job with its markdown description, if it passes the filter and is new."""
    if not keep(job):
        return None
    if job.uid in known:  # already stored: add_jobs ignores it, quitting
        return job
    description_md = describe()
    return replace(job, description_md=description_md)


def _without(node: dict[str, Any], path: str) -> dict[str, Any]:
    """`node` without the key at `path`
    ('a.b' is the key b of the mapping a); a copy."""
    key, _, rest = path.partition(".")
    if not rest:
        return {k: v for k, v in node.items() if k != key}
    child = node.get(key)
    if isinstance(child, dict):
        return {**node, key: _without(child, rest)}
    return node


def extra(
    raw: dict[str, Any],
    consumed: Collection[str],
    ignored: Collection[str] = (),
) -> dict[str, Any]:
    dropped = [*consumed, *ignored]
    extra = {k: v for k, v in raw.items() if k not in dropped}
    for path in dropped:
        key, _, rest = path.partition(".")
        if rest and isinstance(extra.get(key), dict):
            extra[key] = _without(extra[key], rest)
    return extra


def md(raw: str | None, unescape: bool = False) -> str:
    return html_to_markdown(sanitize_html(raw, unescape=unescape))

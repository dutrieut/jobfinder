"""Markdown shown in the detail pane for one job."""

from collections.abc import Sequence
from datetime import datetime

from jobfinder.job_query import score_value
from jobfinder.storage import StoredJob
from jobfinder.utils import escape_markdown


def _day(date: datetime) -> str:
    return date.date().isoformat()


def _score_line(stored: StoredJob) -> str:
    if stored.score is None:
        return "Not scored"
    value = score_value(stored)
    return "Rejected (knockout)" if value is None else f"Score {value:.0f}/100"


def _score_details(score: dict | None) -> list[str]:
    if not score:
        return []
    lines = []
    for name, result in (score.get("criteria") or {}).items():
        lines.append(
            f"- **{escape_markdown(name)}**: {result.get('score')}"
            f" — {escape_markdown(str(result.get('justification', '')))}"
        )
    for name, result in (score.get("knockouts") or {}).items():
        if result.get("triggered"):
            lines.append(
                f"- **Knockout {escape_markdown(name)}**:"
                f" {escape_markdown(str(result.get('justification', '')))}"
            )
    return ["## Score", "", *lines, ""] if lines else []


def job_markdown(stored: StoredJob, tags: Sequence[str] = ()) -> str:
    """The title, the facts, the score details and the description of the job."""
    job = stored.job
    place = [job.company, job.location, job.published_at and _day(job.published_at)]
    marks = [_score_line(stored)]
    if tags:
        marks.append("Sectors: " + ", ".join(tags))
    if stored.liked_at:
        marks.append("♥ liked")
    if stored.applied_at:
        marks.append(f"applied {_day(stored.applied_at)}")
    if stored.expired_at:
        marks.append(f"expired {_day(stored.expired_at)}")
    lines = [
        f"# {escape_markdown(job.title or '(untitled)')}",
        "",
        escape_markdown(" · ".join(str(p) for p in place if p)),
        "",
        escape_markdown(" · ".join(marks)),
        "",
    ]
    if job.url:
        lines += [f"[Open the offer]({job.url})", ""]
    # what `jobfinder score --uid` takes
    lines += [f"Uid: `{job.uid}`", ""]
    lines += _score_details(stored.score)
    description = job.description_md
    lines += [
        "## Description",
        "",
        description or "(no description)",
    ]
    return "\n".join(lines)

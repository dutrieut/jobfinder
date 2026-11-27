"""The MCP server: read-only tools over the stored jobs and the user's files, for an
agent to browse the jobs and pick the ones that fit the user."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from jobfinder.config import CompaniesConfig
from jobfinder.errors import JobfinderError
from jobfinder.job_query import (
    JobFilter,
    Sort,
    TextMode,
    company_tags,
    select_jobs,
    text_excerpt,
)
from jobfinder.mcp.models import Company, JobDetail, JobPage, JobSummary
from jobfinder.scoring.message_builder import rubric_text
from jobfinder.scoring.rubric import load_rubric
from jobfinder.storage import StoreClient
from jobfinder.user_files import UserFiles

_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


@contextmanager
def _user_errors() -> Iterator[None]:
    """What the user can fix (a missing profile, an invalid file) becomes a tool
    error with its message, for the agent to relay; the server keeps running."""
    try:
        yield
    except JobfinderError as exc:
        raise ToolError(str(exc)) from exc


def _aware(date: datetime | None) -> datetime | None:
    """A date without a timezone is taken as UTC: the stored dates have one."""
    if date is None or date.tzinfo is not None:
        return date
    return date.replace(tzinfo=UTC)


def build_server(
    store: StoreClient, companies_config: CompaniesConfig, user_files: UserFiles
) -> MCPServer:
    """The server, on an opened store. The user's files are read at each call, so
    a change of the profile or the rubric is seen without a restart."""
    server: MCPServer = MCPServer(
        "jobfinder",
        description="The job postings found by jobfinder, with their scores, the "
        "user's profile and the scoring rubric.",
    )
    sectors = company_tags(companies_config)

    @server.tool(annotations=_READ_ONLY)
    async def list_jobs(
        text: Annotated[
            list[str] | None,
            Field(
                description="whole words or phrases (case ignored) searched in the "
                "title, the location and the description"
            ),
        ] = None,
        text_mode: Annotated[
            TextMode,
            Field(description='"any": one of the words is enough; "all": every one'),
        ] = "any",
        found_since: Annotated[
            datetime | None,
            Field(
                description="only the jobs first stored at or after this date "
                "(UTC if no timezone); leaves out the ones without a found_at"
            ),
        ] = None,
        scored: bool | None = None,
        min_score: Annotated[float | None, Field(ge=0, le=100)] = None,
        liked: bool | None = None,
        applied: bool | None = None,
        expired: Annotated[
            bool | None, Field(description="no longer listed by its company")
        ] = None,
        ats: str | None = None,
        company: Annotated[
            str | None, Field(description="a company slug, see list_companies")
        ] = None,
        tags: Annotated[
            list[str] | None,
            Field(description="sectors (see list_companies): the jobs of any of them"),
        ] = None,
        sort: Annotated[
            Sort,
            Field(description='"score": best first; "published": newest first'),
        ] = "score",
        limit: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> JobPage:
        """The stored jobs matching the filters, one page of short entries (use
        get_job for the description). A filter left out does not filter."""
        job_filter = JobFilter(
            ats=ats,
            company=company,
            scored=scored,
            applied=applied,
            liked=liked,
            expired=expired,
            tags=tags or (),
            min_score=min_score,
            text=text or (),
            text_mode=text_mode,
            found_since=_aware(found_since),
        )
        with _user_errors():
            entries = await store.list_jobs_with_scores()
        selected = select_jobs(entries, job_filter, sort=sort, tags=sectors)
        page = selected[offset : offset + limit]
        return JobPage(
            total=len(selected),
            offset=offset,
            jobs=[JobSummary.of(s, text_excerpt(s.job, text or ())) for s in page],
        )

    @server.tool(annotations=_READ_ONLY)
    async def get_job(
        uid: Annotated[str, Field(description="the uid given by list_jobs")],
    ) -> JobDetail:
        """A stored job: its description as Markdown, the user's marks and the
        details of its score."""
        with _user_errors():
            entries = await store.list_jobs_with_scores(uid)
        if not entries:
            raise ToolError(f"no stored job has the uid {uid!r}")
        return JobDetail.of(entries[0])

    @server.tool(annotations=_READ_ONLY)
    async def get_profile() -> str:
        """The user's profile (Markdown): who they are and what they look for."""
        with _user_errors():
            return user_files.read_profile()

    @server.tool(annotations=_READ_ONLY)
    async def get_rubric() -> str:
        """The rubric the jobs are scored with: the criteria, their scale and the
        knockouts, as the scoring model reads it."""
        with _user_errors():
            return rubric_text(load_rubric(user_files).for_prompt())

    @server.tool(annotations=_READ_ONLY)
    async def list_companies() -> list[Company]:
        """The companies jobfinder searches, with their sectors."""
        return [
            Company(ats=ats, name=c.name, slug=c.slug, tags=c.tags)
            for ats, companies in companies_config.ats.items()
            for c in companies
        ]

    return server

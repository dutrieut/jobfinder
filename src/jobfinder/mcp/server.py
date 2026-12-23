"""The MCP server: tools over the stored jobs and the user's files, for an agent to
browse the jobs, pick the ones that fit the user, score them, mark them as liked
or applied to, and write the user's CV for one."""

import functools
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated

from mcp.server.apps import Apps, client_supports_apps
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from jobfinder.config import CompaniesConfig, CvConfig, CvSection
from jobfinder.cv.document import MAX_PAGES, CvDocument
from jobfinder.cv.output import file_name, output_dir
from jobfinder.cv.resolve import CvDocumentError, extra_sections, left_out, resolve
from jobfinder.cv.source import load_cv_source
from jobfinder.errors import JobfinderError
from jobfinder.job_query import (
    JobFilter,
    Sort,
    TextMode,
    company_tags,
    select_jobs,
    text_excerpt,
)
from jobfinder.mcp.models import (
    Company,
    CvBrief,
    CvFile,
    JobDetail,
    JobPage,
    JobSummary,
    ShownJobs,
)
from jobfinder.scoring.llm_answer import LLMAnswer
from jobfinder.scoring.message_builder import rubric_text
from jobfinder.scoring.recorder import AGENT_MODEL, ScoreRecorder
from jobfinder.scoring.rubric import load_rubric
from jobfinder.storage import StoreClient, StoredJob
from jobfinder.user_files import UserFiles

# every hint is explicit: some hosts and directories reject a tool missing one
_READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
# writes a mark of the user, which the same call with the other value removes
_MARKS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
# replaces the previous score of the job, the same answer giving the same score
_SCORES = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=True,
    open_world_hint=False,
)
# replaces the PDF written before for the same job
_CVS = _SCORES

type _Tool[**P, R] = Callable[P, Awaitable[R]]
# a setter of the store for one mark: set_liked, set_applied
type _SetMark = Callable[[str, datetime | None], Awaitable[None]]

_UID = Field(description="the uid given by list_jobs")

# the page of `show_jobs`, in ui/: the host renders it, it calls the other tools
_JOBS_UI_URI = "ui://jobfinder/index.html"

# what show_jobs tells the agent when the client cannot display the page
_NO_VIEW = (
    "This client cannot display the jobs view: the user sees none of these jobs. "
    "Present the ones that matter in your answer, as you would after list_jobs."
)


def _user_errors[**P, R](tool: _Tool[P, R]) -> _Tool[P, R]:
    """What the user can fix (a missing profile, an invalid file, the storage)
    becomes a tool error with its report, for the agent to relay; the server keeps
    running. Anything else is a bug: the SDK logs its traceback."""

    @functools.wraps(tool)
    async def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await tool(*args, **kwargs)
        except JobfinderError as exc:
            raise ToolError(exc.report()) from exc

    return guarded


def _aware(date: datetime | None) -> datetime | None:
    """A date without a timezone is taken as UTC: the stored dates have one."""
    if date is None or date.tzinfo is not None:
        return date
    return date.replace(tzinfo=UTC)


def build_server(
    store: StoreClient,
    companies_config: CompaniesConfig,
    user_files: UserFiles,
    cv_config: CvConfig,
    jobs_view: str,
) -> MCPServer:
    """The server, on an opened store, with the HTML page of the jobs view. The
    user's files are read at each call, so a change of the profile, the rubric or
    the CV is seen without a restart."""
    sectors = company_tags(companies_config)

    async def jobs_page(
        job_filter: JobFilter, sort: Sort, limit: int, offset: int = 0
    ) -> JobPage:
        entries = await store.list_jobs_with_scores()
        selected = select_jobs(entries, job_filter, sort=sort, tags=sectors)
        page = selected[offset : offset + limit]
        words = job_filter.text
        return JobPage(
            total=len(selected),
            offset=offset,
            jobs=[JobSummary.of(s, text_excerpt(s.job, words)) for s in page],
        )

    apps = Apps()

    @apps.tool(resource_uri=_JOBS_UI_URI, annotations=_READ_ONLY)
    @_user_errors
    async def show_jobs(
        uids: Annotated[
            list[str] | None,
            Field(
                description="only these jobs (their uids): to show the user exactly "
                "the ones you picked"
            ),
        ] = None,
        q: Annotated[
            str | None,
            Field(description="text (case ignored) in the title or the company name"),
        ] = None,
        text: Annotated[
            list[str] | None,
            Field(
                description="whole words or phrases (case ignored) searched in the "
                "title, the location and the description"
            ),
        ] = None,
        liked: bool | None = None,
        applied: bool | None = None,
        scored: bool | None = None,
        min_score: Annotated[float | None, Field(ge=0, le=100)] = None,
        company: Annotated[
            str | None, Field(description="a company slug, see list_companies")
        ] = None,
        sort: Annotated[
            Sort,
            Field(description='"score": best first; "published": newest first'),
        ] = "score",
        limit: Annotated[int, Field(ge=1, le=200)] = 50,
        *,
        ctx: Context,
    ) -> ShownJobs:
        """Show the user their stored jobs in an interactive view: a list to
        browse, then each job with its description and its score, and the likes and
        applications. Pass `uids` to show exactly the jobs you picked. The user sees
        the jobs in the view: do not copy or summarize them, answer in a sentence
        at most. Unless the result has a `notice`: the client cannot display the
        view, so follow the notice. Returns the first page of the
        jobs matching the filters, like list_jobs (use it to read the jobs
        yourself)."""
        job_filter = JobFilter(
            q=q,
            uids=uids or (),
            company=company,
            scored=scored,
            applied=applied,
            liked=liked,
            min_score=min_score,
            text=text or (),
        )
        page = await jobs_page(job_filter, sort, limit)
        return ShownJobs(
            total=page.total,
            offset=page.offset,
            jobs=page.jobs,
            notice=None if client_supports_apps(ctx) else _NO_VIEW,
        )

    apps.add_html_resource(
        _JOBS_UI_URI,
        jobs_view,
        name="jobs",
        title="Jobs",
        description="The stored jobs, to browse, like and mark as applied",
    )

    server: MCPServer = MCPServer(
        "jobfinder",
        description="The job postings found by jobfinder, with their scores, the "
        "user's profile and the scoring rubric; the user's likes and applications, "
        "and the scores an agent gives; the user's CV, from which an agent writes "
        "one for a job.",
        extensions=[apps],
    )

    def tool[**P, R](
        annotations: ToolAnnotations,
    ) -> Callable[[_Tool[P, R]], _Tool[P, R]]:
        """Register a tool, guarded by `_user_errors`: the only way to add one."""

        def register(fn: _Tool[P, R]) -> _Tool[P, R]:
            guarded = _user_errors(fn)
            server.add_tool(guarded, annotations=annotations)
            return guarded

        return register

    async def stored_job(uid: str) -> StoredJob:
        entries = await store.list_jobs_with_scores(uid)
        if not entries:
            raise ToolError(f"no stored job has the uid {uid!r}")
        return entries[0]

    async def mark(
        uid: str,
        on: bool,
        current: Callable[[StoredJob], datetime | None],
        set_mark: _SetMark,
    ) -> JobSummary:
        """Set or remove a mark. A mark already there keeps its date."""
        stored = await stored_job(uid)
        if on != (current(stored) is not None):
            try:
                await set_mark(uid, datetime.now(UTC) if on else None)
            except KeyError:  # deleted meanwhile, e.g. by a search
                raise ToolError(f"no stored job has the uid {uid!r}") from None
            stored = await stored_job(uid)
        return JobSummary.of(stored)

    @tool(_READ_ONLY)
    async def list_jobs(
        uids: Annotated[
            list[str] | None,
            Field(
                description="only these jobs (their uids): to show the user exactly "
                "the ones you picked"
            ),
        ] = None,
        q: Annotated[
            str | None,
            Field(description="text (case ignored) in the title or the company name"),
        ] = None,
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
        """The stored jobs matching the filters, one page of short entries. To show
        jobs to the user, call show_jobs (with their uids), not this tool: the user
        does not see this result. Use get_job for a job's `extra` data (the remote
        policy and the salary, among others) and its description. A filter left out
        does not filter."""
        job_filter = JobFilter(
            q=q,
            uids=uids or (),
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
        return await jobs_page(job_filter, sort, limit, offset)

    @tool(_READ_ONLY)
    async def get_job(uid: Annotated[str, _UID]) -> JobDetail:
        """A stored job: its description as Markdown, its `extra` data, the user's
        marks and the details of its score. Always read `extra` (with the location):
        it holds the remote policy, the salary, the team and other facts a board
        sends, so the description is rarely needed to know whether a job is remote
        or what it pays."""
        return JobDetail.of(await stored_job(uid))

    @tool(_READ_ONLY)
    async def get_profile() -> str:
        """The user's profile (Markdown): who they are and what they look for."""
        return user_files.read_profile()

    @tool(_READ_ONLY)
    async def get_rubric() -> str:
        """The rubric the jobs are scored with: the criteria, their scale and the
        knockouts, as the scoring model reads it."""
        return rubric_text(load_rubric(user_files).for_prompt())

    @tool(_READ_ONLY)
    async def get_cv() -> CvBrief:
        """The user's CV (its entries have an id) and the format of the CVs
        write_cv makes. To write a CV for a job, read the job (get_job) and this,
        then pick the entries that fit the job by their id and word them, stating
        nothing that the CV does not."""
        return CvBrief(
            cv=load_cv_source(user_files),
            allowed_sections=cv_config.sections,
            max_pages=MAX_PAGES,
            language=cv_config.language,
        )

    @tool(_READ_ONLY)
    async def list_companies() -> list[Company]:
        """The companies jobfinder searches, with their sectors."""
        return [
            Company(ats=ats, name=c.name, slug=c.slug, tags=c.tags)
            for ats, companies in companies_config.ats.items()
            for c in companies
        ]

    @tool(_MARKS)
    async def set_liked(uid: Annotated[str, _UID], liked: bool) -> JobSummary:
        """Like a stored job (liked: true), or remove the like (false). The user
        sees it in the dashboard too, and a liked job is kept when it leaves its
        job board. Liking a liked job keeps the date of the first like."""
        return await mark(uid, liked, lambda s: s.liked_at, store.set_liked)

    @tool(_MARKS)
    async def set_applied(uid: Annotated[str, _UID], applied: bool) -> JobSummary:
        """Record that the user applied to a stored job (applied: true), or remove
        that mark (false). Like a like, it keeps the job when it leaves its job
        board, and marking it again keeps the first date."""
        return await mark(uid, applied, lambda s: s.applied_at, store.set_applied)

    @tool(_SCORES)
    async def score_job(
        uid: Annotated[str, _UID],
        answer: Annotated[
            LLMAnswer,
            Field(
                description="for each criterion of the rubric, a justification "
                "then a level (null when the posting says too little); for each "
                "knockout, a justification then whether it is triggered"
            ),
        ],
    ) -> JobSummary:
        """Score a stored job: answer the rubric (get_rubric) for the user's
        profile (get_profile) and the job's description (get_job). The 0-100 score
        is computed from the rubric weights; a triggered knockout rejects the job
        (null score). Replaces the job's previous score; `jobfinder score` keeps
        this one as long as the profile, the rubric and the job do not change."""
        stored = await stored_job(uid)
        recorder = ScoreRecorder(
            store, load_rubric(user_files), user_files.read_profile()
        )
        meta = recorder.new_meta(stored.job, AGENT_MODEL)
        meta.model_used = AGENT_MODEL
        try:
            await recorder.record(stored.job, answer, meta)
        except KeyError:  # deleted meanwhile, e.g. by a search
            raise ToolError(f"no stored job has the uid {uid!r}") from None
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return JobSummary.of(await stored_job(uid))

    @tool(_CVS)
    async def write_cv(
        cv: Annotated[
            CvDocument,
            Field(description="the content of the CV; jobfinder lays it out"),
        ],
        uid: Annotated[
            str | None,
            Field(description="the uid given by list_jobs, for a stored job"),
        ] = None,
        company: Annotated[
            str | None,
            Field(description="for a posting that is not stored: its company"),
        ] = None,
        title: Annotated[
            str | None,
            Field(description="for a posting that is not stored: its title"),
        ] = None,
    ) -> CvFile:
        """Write the user's CV for a job as a PDF: pick from the user's CV
        (get_cv) the entries that fit the job (get_job), by their id, and word
        them for the job, stating nothing that the CV does not; the dates,
        employers and degrees are the user's, jobfinder puts them in. Give the
        uid of a stored job, or, for a posting the user gave (not stored: it may
        not match the search), its company and title. Write only the sections
        get_cv lists, in its language, and leave out a section the user's CV has
        nothing for. A CV is one page, and the aim is a full one: the answer
        gives page_fill (in percent, 90 to 100 is right) and left_out (what the
        user's CV has and this one does not tell): if the page has room, add back
        what fits and call again. One that does not fit is refused with how much
        to cut: cut the bullets of the older jobs first, and keep the education,
        the languages and the interests, which take a line each. Replaces the PDF
        written before for the same job, and gives its path, to tell the user."""
        if uid is not None:
            if company is not None or title is not None:
                raise ToolError("give the uid of a stored job, or a company and title")
            stored = await stored_job(uid)
            name = file_name(stored.job.company_slug, stored.job.job_id)
        elif company and title:
            name = file_name(company, title)
        else:
            raise ToolError("give the uid of a stored job, or a company and title")
        try:
            source = load_cv_source(user_files)
            resolved = resolve(source, cv)
        except CvDocumentError as exc:
            raise ToolError(str(exc)) from exc
        if extra := extra_sections(resolved, cv_config.sections):
            raise ToolError(
                f"sections not in the format, leave them out: {', '.join(extra)}"
            )
        # imported here: Jinja2 and Playwright are slow to load
        from jobfinder.cv.layout import DENSITIES, render_html
        from jobfinder.cv.pdf import render_pdf

        # the layout tightens itself before the CV is refused
        pages = [
            render_html(
                resolved,
                cv_config.sections,
                cv_config.language,
                cv_config.layout,
                density=density,
            )
            for density in range(DENSITIES)
        ]
        rendered = await render_pdf(pages, MAX_PAGES)
        if rendered.pages > MAX_PAGES:
            raise ToolError(
                f"the CV takes {rendered.fill:.0%} of the page even at the tightest "
                f"layout ({rendered.pages} pages, for {MAX_PAGES} at most): cut "
                f"about {1 - 1 / rendered.fill:.0%} of it and call again, the "
                "bullets of the older jobs first, and keep the education, the "
                "languages and the interests, which take a line each"
            )
        path = output_dir(cv_config.output_dir) / name
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(rendered.data)
        except OSError as exc:
            raise ToolError(f"cannot write {path}: {exc.strerror or exc}") from exc
        left = {
            section: names
            for section, names in left_out(source, resolved).items()
            if section in cv_config.sections
        }
        return CvFile(
            path=str(path),
            pages=rendered.pages,
            page_fill=round(rendered.fill * 100),
            left_out=left,
            advice=_fill_advice(rendered.fill, left),
        )

    return server


_ROOMY = 0.85  # below it, a CV has room for more


def _fill_advice(fill: float, left: dict[CvSection, list[str]]) -> str | None:
    """What to tell the agent about a CV that leaves room on its page."""
    if fill >= _ROOMY or not left:
        return None
    return (
        f"the page is only {fill:.0%} full and the user's CV has more: add back "
        "(see left_out) the education, the languages and the interests first, "
        "they take a line each, then more bullets for the recent jobs, and call "
        "again"
    )

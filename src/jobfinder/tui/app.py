"""The terminal dashboard: the jobs of the store, filtered and read in place.

It reads and writes the store directly (no HTTP server). The filtering and the
sorting are in `jobfinder.job_query`, the scoring runs in the background through
a `jobfinder.runner.Runner`.
"""

import functools
import webbrowser
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Concatenate, Protocol, cast

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.notifications import SeverityLevel
from textual.widgets import (
    DataTable,
    Footer,
    Input,
    Markdown,
    Select,
    SelectionList,
    Static,
)

from jobfinder.job_query import (
    CompanyTags,
    JobFilter,
    Sort,
    score_value,
    select_jobs,
    tags_of,
)
from jobfinder.logo import LOGO_SMALL_LINES, TAGLINE
from jobfinder.runner import (
    Cancelled,
    Failed,
    ProgressCallback,
    Runner,
    RunnerBusyError,
    Succeeded,
)
from jobfinder.scoring.service import ScoreReport
from jobfinder.storage import StoreClient, StoredJob
from jobfinder.tui.detail import job_markdown

_YES_NO = [("Yes", True), ("No", False)]
_SORTS = [("Best score first", "score"), ("Most recent first", "published")]
# below this width of terminal the sidebar starts hidden (`f` shows it)
NARROW = 110
# one colour per line of the small logo
_LOGO_WIDTH = max(map(len, LOGO_SMALL_LINES)) + 3
_LOGO_COLOURS = ("#ffaf5f", "#ff8700", "#d75f00")
# the filters that are a yes/no/any choice, in the order of the sidebar
_FLAGS = ("scored", "liked", "applied", "expired")


class Scorer(Protocol):
    """What the TUI needs of a ScoreService."""

    async def score(
        self, uid: str | None = None, on_progress: ProgressCallback | None = None
    ) -> ScoreReport: ...


def _scoring_outcome(report: ScoreReport, log_path: Path) -> tuple[str, SeverityLevel]:
    """What to tell, and how, once a run has succeeded."""
    if report.to_score == 0:
        return "Already up to date: nothing to score.", "information"
    if report.not_scored == 0:
        return f"Scoring finished: {report.scored} scored.", "information"
    return (
        f"{report.scored} scored, {report.not_scored} not scored: see {log_path}",
        "warning",
    )


def _mark(flag: bool, symbol: str) -> str:
    return symbol if flag else ""


def _score_cell(stored: StoredJob) -> str:
    if stored.score is None:
        return "–"
    value = score_value(stored)
    return "×" if value is None else str(round(value))


def _day(stored: StoredJob) -> str:
    date = stored.job.published_at or stored.job.updated_at
    return date.date().isoformat() if date else ""


def _until_closed[S: App[Any], **P](
    method: Callable[Concatenate[S, P], Coroutine[Any, Any, None]],
) -> Callable[Concatenate[S, P], Coroutine[Any, Any, None]]:
    """The widgets are gone once the app shuts down: a callback still running
    then is not an error. Anything else that misses a widget still raises."""

    @functools.wraps(method)
    async def wrapper(self: S, *args: P.args, **kwargs: P.kwargs) -> None:
        try:
            await method(self, *args, **kwargs)
        except NoMatches:
            if self.is_running:
                raise

    return wrapper


class JobFinderApp(App[None]):
    TITLE = "jobfinder"
    CSS = """
    #banner { height: 3; padding: 0 1; }
    #sidebar { width: 30; padding: 0 1; border-right: solid $primary-background; }
    #tags { height: 12; border-title-color: $foreground; }
    #list { width: 3fr; }
    #jobs { height: 1fr; }
    #scoring { height: 1; padding: 0 1; color: $warning; }
    #count { height: 1; padding: 0 1; color: $text-muted; }
    #detail-pane { width: 2fr; border-left: solid $primary-background; padding: 0 1; }
    """
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("l", "like", "Like"),
        ("a", "applied", "Applied"),
        ("o", "open", "Open"),
        ("s", "score", "Score"),
        ("x", "cancel_scoring", "Cancel"),
        ("r", "reload", "Reload"),
        ("f", "toggle_filters", "Filters"),
        ("/", "search", "Search"),
    ]

    def __init__(
        self,
        store: StoreClient,
        company_tags: CompanyTags | None = None,
        scorer_factory: Callable[[], Scorer] | None = None,
        *,
        log_path: Path,
    ):
        super().__init__()
        self._store = store
        # without a scorer factory the scoring keys only say it is unavailable
        self._scorer_factory = scorer_factory
        self._runner: Runner[ScoreReport] | None = Runner() if scorer_factory else None
        self._log_path = log_path  # where to look when a job could not be scored
        self._seen_finish: datetime | None = None  # end of the last reported run
        self._company_tags = company_tags or {}
        self._entries: list[StoredJob] = []
        self._shown: dict[str, StoredJob] = {}
        self._current: str | None = None
        self._loaded = False  # the table exists and the entries are loaded

    # -- layout --------------------------------------------------------

    @staticmethod
    def _logo() -> Text:
        """The small logo in orange tones, with the tagline on its right."""
        logo = Text()
        for line, colour in zip(LOGO_SMALL_LINES, _LOGO_COLOURS, strict=True):
            logo.append(line.ljust(_LOGO_WIDTH), style=f"bold {colour}")
            logo.append(
                f"{TAGLINE}\n" if colour == _LOGO_COLOURS[1] else "\n", style="dim"
            )
        return logo

    def compose(self) -> ComposeResult:
        sectors = sorted({t for tags in self._company_tags.values() for t in tags})
        yield Static(self._logo(), id="banner")
        with Horizontal():
            with VerticalScroll(id="sidebar"):
                yield Input(placeholder="Title or company", id="q")
                for flag in _FLAGS:
                    yield Select(_YES_NO, prompt=flag.capitalize(), id=flag)
                yield Input(placeholder="Min score", type="integer", id="min_score")
                yield Select(_SORTS, allow_blank=False, value="score", id="sort")
                yield SelectionList(*[(tag, tag) for tag in sectors], id="tags")
            with Vertical(id="list"):
                yield DataTable(id="jobs", cursor_type="row", zebra_stripes=True)
                yield Markdown("", id="count")
                yield Static("", id="scoring")
            with VerticalScroll(id="detail-pane"):
                yield Markdown("*Select a job.*", id="detail")
        yield Footer()

    async def on_mount(self) -> None:
        table = self.query_one("#jobs", DataTable)
        table.add_columns("♥", "✓", "Score", "Title", "Company", "Date")
        self.query_one("#tags", SelectionList).border_title = "Sectors"
        await self.action_reload()
        self._loaded = True
        if self.size.width < NARROW:  # leave the room to the list and the detail
            self.query_one("#sidebar").display = False
        table.focus()
        self.set_interval(0.5, self._poll_scoring)

    async def on_unmount(self) -> None:
        if self._runner is not None:
            await self._runner.cancel()

    # -- data ----------------------------------------------------------

    def _filter(self) -> JobFilter:
        minimum = self.query_one("#min_score", Input).value.strip()
        return JobFilter(
            q=self.query_one("#q", Input).value.strip() or None,
            tags=self.query_one("#tags", SelectionList).selected,
            min_score=float(minimum) if minimum else None,
            scored=self._flag("scored"),
            liked=self._flag("liked"),
            applied=self._flag("applied"),
            expired=self._flag("expired"),
        )

    def _flag(self, name: str) -> bool | None:
        select = self.query_one(f"#{name}", Select)
        return None if select.is_blank() else bool(select.value)

    async def _refresh(self) -> None:
        sort = cast(Sort, self.query_one("#sort", Select).value)
        shown = select_jobs(
            self._entries, self._filter(), sort=sort, tags=self._company_tags
        )
        self._shown = {s.job.uid: s for s in shown}
        table = self.query_one("#jobs", DataTable)
        table.clear()
        for stored in shown:
            style = "dim" if stored.expired_at else ""
            cells = [
                _mark(stored.liked_at is not None, "♥"),
                _mark(stored.applied_at is not None, "✓"),
                _score_cell(stored),
                stored.job.title or "(untitled)",
                stored.job.company,
                _day(stored),
            ]
            table.add_row(*(Text(c, style=style) for c in cells), key=stored.job.uid)
        if self._current in self._shown:
            table.move_cursor(row=table.get_row_index(self._current))
        elif shown:
            self._current = shown[0].job.uid
        else:
            self._current = None
        await self.query_one("#count", Markdown).update(
            f"{len(shown)} of {len(self._entries)} job(s)"
        )
        await self._show_detail()

    async def _show_detail(self) -> None:
        stored = self._shown.get(self._current or "")
        text = (
            "*No job.*"
            if stored is None
            else job_markdown(stored, tags_of(self._company_tags, stored.job))
        )
        await self.query_one("#detail", Markdown).update(text)
        self.query_one("#detail-pane", VerticalScroll).scroll_home(animate=False)

    async def _reload_one(self, uid: str) -> None:
        [fresh] = await self._store.list_jobs_with_scores(uid)
        self._entries = [fresh if e.job.uid == uid else e for e in self._entries]
        await self._refresh()

    # -- events --------------------------------------------------------

    @_until_closed
    async def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        key = event.row_key.value
        if key != self._current:
            self._current = key
            await self._show_detail()

    @_until_closed
    async def on_input_changed(self, event: Input.Changed) -> None:
        if self._loaded:
            await self._refresh()

    @_until_closed
    async def on_select_changed(self, event: Select.Changed) -> None:
        if self._loaded:
            await self._refresh()

    @_until_closed
    async def on_selection_list_selected_changed(self) -> None:
        if self._loaded:
            await self._refresh()

    # -- actions -------------------------------------------------------

    async def action_reload(self) -> None:
        self._entries = await self._store.list_jobs_with_scores()
        await self._refresh()

    async def action_like(self) -> None:
        stored = self._shown.get(self._current or "")
        if stored is not None:
            when = None if stored.liked_at else datetime.now(UTC)
            await self._store.set_liked(stored.job.uid, when)
            await self._reload_one(stored.job.uid)

    async def action_applied(self) -> None:
        stored = self._shown.get(self._current or "")
        if stored is not None:
            when = None if stored.applied_at else datetime.now(UTC)
            await self._store.set_applied(stored.job.uid, when)
            await self._reload_one(stored.job.uid)

    def _start_scoring(self, uid: str | None) -> None:
        if self._runner is None or self._scorer_factory is None:
            self.notify("Scoring is not available here.", severity="warning")
            return
        new_scorer = self._scorer_factory

        async def score(on_progress: ProgressCallback) -> ScoreReport:
            # The scorer is built for each run, so that an edited profile or
            # rubric, or a key set in the meantime, is taken into account.
            return await new_scorer().score(uid, on_progress=on_progress)

        try:
            self._runner.start(score, label=f"scoring of {uid or 'every job'}")
        except RunnerBusyError:
            self.notify("A scoring run is already in progress.", severity="warning")

    def action_score(self) -> None:
        if self._current is None:
            self.notify("No job to score.", severity="warning")
        else:
            self._start_scoring(self._current)

    async def action_cancel_scoring(self) -> None:
        if self._runner is not None and self._runner.running:
            await self._runner.cancel()

    @_until_closed
    async def _poll_scoring(self) -> None:
        """Shows the progress of the run; reloads the jobs when it ends."""
        if self._runner is None:
            return
        status = self._runner.status()
        line = ""
        if status.running:
            progress = "" if status.total is None else f" {status.done}/{status.total}"
            line = f"Scoring…{progress}  (x to cancel)"
        self.query_one("#scoring", Static).update(line)
        if status.finished_at is not None and status.finished_at != self._seen_finish:
            self._seen_finish = status.finished_at
            match status.outcome:
                case Cancelled():
                    self.notify("Scoring cancelled.", severity="warning")
                case Failed(error=error):
                    self.notify(f"Scoring failed: {error}", severity="error")
                case Succeeded(result=report):
                    message, severity = _scoring_outcome(report, self._log_path)
                    self.notify(message, severity=severity)
            await self.action_reload()

    def action_open(self) -> None:
        stored = self._shown.get(self._current or "")
        if stored is not None and stored.job.url:
            webbrowser.open(stored.job.url)

    def action_toggle_filters(self) -> None:
        sidebar = self.query_one("#sidebar")
        sidebar.display = not sidebar.display

    def action_search(self) -> None:
        self.query_one("#sidebar").display = True
        self.query_one("#q", Input).focus()

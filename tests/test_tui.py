import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fakes import FakeClient, answer_text
from textual.css.query import NoMatches
from textual.widgets import DataTable, Input, Markdown, Select, SelectionList

from jobfinder import LLMServiceConfig, cli, load_companies_config, load_config
from jobfinder.commands import tui
from jobfinder.commands.context import Context
from jobfinder.errors import JobfinderError
from jobfinder.runner import Cancelled, Failed
from jobfinder.scoring import ScoreReport, ScorerSetupError, ScoreService
from jobfinder.scoring.rubric import load_rubric
from jobfinder.storage import StoredJob
from jobfinder.storage.providers import SqliteStore
from jobfinder.tui import JobFinderApp
from jobfinder.tui.detail import job_markdown

TAGS = {("greenhouse", "acme"): ["fintech"], ("greenhouse", "globex"): ["ai"]}


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


@pytest.fixture
def tui_store(tmp_path, make_job):
    """A store with a scored Acme job, a scored Globex job and an unscored one."""
    store = SqliteStore(tmp_path / "jobfinder.db")
    asyncio.run(store.__aenter__())
    jobs = [
        make_job(
            job_id="1",
            title="Python Developer",
            published_at=utc(2026, 8, 14),
            description_md="## Role\n\n- Write **Python**",
        ),
        make_job(
            job_id="2",
            company="Globex",
            company_slug="globex",
            title="Go Engineer",
            published_at=utc(2026, 9, 1),
        ),
        make_job(job_id="3", title="Rust Engineer", published_at=utc(2026, 7, 1)),
    ]
    asyncio.run(store.add_jobs(jobs))
    payload = {"criteria": {"role_fit": {"justification": "good", "score": 2}}}
    asyncio.run(store.put_score(jobs[0].uid, payload, value=80.0))
    asyncio.run(store.put_score(jobs[1].uid, payload, value=40.0))
    yield store
    asyncio.run(store.__aexit__(None, None, None))


def titles(app: JobFinderApp) -> list[str]:
    table = app.query_one("#jobs", DataTable)
    return [str(table.get_row_at(i)[3]) for i in range(table.row_count)]


# where the app says to look when a job could not be scored
LOG_PATH = Path("data", "jobfinder.log")


def run_app(store, scenario, scorer_factory=None):
    async def main():
        app = JobFinderApp(store, TAGS, scorer_factory, log_path=LOG_PATH)
        async with app.run_test(size=(160, 40)) as pilot:
            await pilot.pause()
            await scenario(app, pilot)

    asyncio.run(main())


def test_lists_the_jobs_best_score_first(tui_store):
    async def scenario(app, pilot):
        assert titles(app) == ["Python Developer", "Go Engineer", "Rust Engineer"]
        assert "3 of 3" in app.query_one("#count", Markdown).source

    run_app(tui_store, scenario)


def test_the_detail_shows_the_description_as_markdown(tui_store):
    async def scenario(app, pilot):
        source = app.query_one("#detail", Markdown).source
        assert source.startswith("# Python Developer")
        assert "Score 80/100" in source
        assert r"- **role\_fit**: 2 — good" in source
        assert "## Role" in source
        assert "- Write **Python**" in source

    run_app(tui_store, scenario)


def test_moving_the_cursor_changes_the_detail(tui_store):
    async def scenario(app, pilot):
        await pilot.press("down")
        await pilot.pause()
        assert app.query_one("#detail", Markdown).source.startswith("# Go Engineer")

    run_app(tui_store, scenario)


def test_the_search_box_filters_the_jobs(tui_store):
    async def scenario(app, pilot):
        await pilot.press("/", *"engineer")
        await pilot.pause()
        assert titles(app) == ["Go Engineer", "Rust Engineer"]

    run_app(tui_store, scenario)


def test_the_filters_and_the_sectors_narrow_the_list(tui_store):
    async def scenario(app, pilot):
        app.query_one("#scored", Select).value = False
        await pilot.pause()
        assert titles(app) == ["Rust Engineer"]

        app.query_one("#scored", Select).clear()
        app.query_one("#tags", SelectionList).select("ai")
        await pilot.pause()
        assert titles(app) == ["Go Engineer"]

        app.query_one("#tags", SelectionList).deselect_all()
        app.query_one("#min_score", Input).value = "50"
        await pilot.pause()
        assert titles(app) == ["Python Developer"]

        app.query_one("#min_score", Input).value = ""
        app.query_one("#sort", Select).value = "published"
        await pilot.pause()
        assert titles(app) == ["Go Engineer", "Python Developer", "Rust Engineer"]

    run_app(tui_store, scenario)


def test_like_and_applied_are_stored_and_toggled(tui_store):
    async def scenario(app, pilot):
        await pilot.press("l", "a")
        await pilot.pause()
        [first] = await tui_store.list_jobs_with_scores("greenhouse:acme:1")
        assert first.liked_at and first.applied_at
        table = app.query_one("#jobs", DataTable)
        assert (str(table.get_row_at(0)[0]), str(table.get_row_at(0)[1])) == ("♥", "✓")

        await pilot.press("l")
        await pilot.pause()
        [first] = await tui_store.list_jobs_with_scores("greenhouse:acme:1")
        assert first.liked_at is None and first.applied_at

    run_app(tui_store, scenario)


def test_open_launches_the_browser(tui_store, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)

    async def scenario(app, pilot):
        await pilot.press("o")
        assert opened == ["https://example.com/jobs/1"]

    run_app(tui_store, scenario)


def test_job_markdown_shows_the_description_as_it_is_stored(make_job):
    stored = StoredJob(job=make_job(description_md="Plain *text*"), score=None)

    text = job_markdown(stored, ["fintech"])

    assert "Not scored" in text
    assert "Sectors: fintech" in text
    assert text.endswith("## Description\n\nPlain *text*")


def test_job_markdown_gives_the_uid_of_the_job(make_job):
    stored = StoredJob(job=make_job(job_id="12345"), score=None)

    assert "Uid: `greenhouse:acme:12345`" in job_markdown(stored)


def test_job_markdown_of_a_job_without_description(make_job):
    stored = StoredJob(job=make_job(description_md=None), score=None)

    assert job_markdown(stored).endswith("## Description\n\n(no description)")


def context(args, user_files, store) -> Context:
    """What cli.main gives the handler of a command."""
    return Context(
        args,
        load_config(user_files),
        load_companies_config(user_files),
        store,
        user_files,
    )


def test_the_tui_command_is_registered_and_builds_the_app(
    monkeypatch, config_file, user_files
):
    built = []

    class FakeApp:
        def __init__(self, store, company_tags, scorer_factory=None, *, log_path):
            built.append((store, company_tags, scorer_factory, log_path))

        async def run_async(self):
            built.append("ran")

    monkeypatch.setattr("jobfinder.tui.JobFinderApp", FakeApp)
    args = cli.build_parser().parse_args(["tui"])

    asyncio.run(args.handler(context(args, user_files, "the-store")))

    assert args.handler is tui.run
    assert built[0][0] == "the-store"
    assert built[0][1][("greenhouse", "acme")] == []
    assert callable(built[0][2])
    assert built[0][3] == user_files.log_path  # named when a job is not scored
    assert built[1] == "ran"


def test_without_the_extra_the_command_says_what_to_install(monkeypatch):
    # an import of a module set to None in sys.modules raises ModuleNotFoundError
    for name in [n for n in sys.modules if n.partition(".")[0] in ("textual", "rich")]:
        monkeypatch.setitem(sys.modules, name, None)
    for name in [n for n in sys.modules if n.startswith("jobfinder.tui")]:
        monkeypatch.delitem(sys.modules, name)

    with pytest.raises(JobfinderError, match=r"jobfinder\[tui\]"):
        asyncio.run(tui.run(None))


def test_the_tui_command_builds_a_scorer_from_the_user_files(
    monkeypatch, config_file, user_files
):
    built = []

    class FakeApp:
        def __init__(self, store, company_tags, scorer_factory=None, *, log_path):
            built.append(scorer_factory)

        async def run_async(self):
            pass

    monkeypatch.setattr("jobfinder.tui.JobFinderApp", FakeApp)
    monkeypatch.setattr("jobfinder.commands.tui.build_scorer", lambda **kwargs: kwargs)
    args = cli.build_parser().parse_args(["tui"])
    ctx = context(args, user_files, "the-store")
    asyncio.run(args.handler(ctx))

    scorer = built[0]()  # one scorer per run

    assert scorer == {
        "config": ctx.config,
        "store": "the-store",
        "user_files": user_files,
    }


def test_the_logo_is_shown_at_the_top(tui_store):
    async def scenario(app, pilot):
        banner = app.query_one("#banner")
        assert banner.size.height == 3
        assert "watch the job boards" in str(banner.render())

    run_app(tui_store, scenario)


# ---------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------


@pytest.fixture
def scorer_factory(tui_store, user_files, profile_path):
    def factory() -> ScoreService:
        return ScoreService(
            config=LLMServiceConfig(max_async_requests=2),
            client=FakeClient(answer_text({"role_fit": 1})),
            store=tui_store,
            rubric=load_rubric(user_files),
            user_profile=user_files.read_profile(),
        )

    return factory


async def wait_for_scoring(app, pilot) -> None:
    """Waits for the run to end and for the poll to notice it."""
    for _ in range(100):
        await pilot.pause(0.1)
        finished = app._runner.status().finished_at
        if finished is not None and finished == app._seen_finish:
            return
    raise AssertionError("the scoring did not end")


async def score_of(store, uid: str):
    [stored] = await store.list_jobs_with_scores(uid)
    return stored.score


def test_s_scores_the_selected_job_only(tui_store, scorer_factory):
    async def scenario(app, pilot):
        await pilot.press("down", "down")  # the unscored Rust job
        await pilot.press("s")
        await pilot.pause(0.1)
        await wait_for_scoring(app, pilot)

        assert await score_of(tui_store, "greenhouse:acme:3") is not None
        assert (
            await score_of(tui_store, "greenhouse:globex:2") is not None
        )  # already was
        table = app.query_one("#jobs", DataTable)
        assert str(table.get_row_at(2)[2]) not in ("–", "")  # now shows a score

    run_app(tui_store, scenario, scorer_factory)


def test_a_new_scorer_is_built_for_each_run(tui_store):
    built = []

    class Instant:
        def __init__(self):
            built.append(self)

        async def score(self, uid=None, on_progress=None):
            self.uid = uid
            return ScoreReport(to_score=1, up_to_date=0, scored=1)

    async def scenario(app, pilot):
        await pilot.press("s")
        await wait_for_scoring(app, pilot)
        await pilot.press("s")
        await wait_for_scoring(app, pilot)

    run_app(tui_store, scenario, Instant)

    first, second = built  # one scorer per run, not one for the app
    assert first is not second
    assert first.uid == second.uid == "greenhouse:acme:1"


def test_capital_s_is_no_longer_bound(tui_store, scorer_factory):
    async def scenario(app, pilot):
        await pilot.press("S")
        await pilot.pause(0.1)

        assert not app._runner.running
        assert await score_of(tui_store, "greenhouse:acme:3") is None

    run_app(tui_store, scenario, scorer_factory)


def test_the_progress_is_shown_while_scoring(tui_store):
    class Gate:
        def __init__(self):
            self.release = asyncio.Event()

        async def score(self, uid=None, on_progress=None):
            on_progress(2, 5)
            await self.release.wait()
            return ScoreReport(to_score=5, up_to_date=0, scored=5)

    gate = Gate()

    async def scenario(app, pilot):
        await pilot.press("s")
        await pilot.pause(0.7)  # one poll
        assert "Scoring… 2/5" in str(app.query_one("#scoring").render())

        await pilot.press("s")  # a second run is refused
        gate.release.set()
        await wait_for_scoring(app, pilot)
        assert str(app.query_one("#scoring").render()).strip() == ""

    run_app(tui_store, scenario, lambda: gate)


def test_x_cancels_the_run(tui_store):
    class Forever:
        async def score(self, uid=None, on_progress=None):
            await asyncio.Event().wait()

    async def scenario(app, pilot):
        await pilot.press("s")
        await pilot.pause(0.1)
        assert app._runner.running

        await pilot.press("x")
        await pilot.pause(0.1)

        assert not app._runner.running
        assert app._runner.status().outcome == Cancelled()

    run_app(tui_store, scenario, Forever)


def test_a_scorer_that_cannot_be_built_reports_what_to_fix(tui_store):
    def factory():
        raise ScorerSetupError("- profile not found: /x/profile.md")

    async def scenario(app, pilot):
        await pilot.press("s")
        await wait_for_scoring(app, pilot)

        assert app._runner.status().outcome == Failed(
            "- profile not found: /x/profile.md"
        )
        assert titles(app)

    run_app(tui_store, scenario, factory)


def test_a_failed_run_does_not_crash_the_app(tui_store):
    class Broken:
        async def score(self, uid=None, on_progress=None):
            raise RuntimeError("no key")

    async def scenario(app, pilot):
        await pilot.press("s")
        await wait_for_scoring(app, pilot)

        assert app._runner.status().outcome == Failed("RuntimeError: no key")
        assert titles(app)  # the list is still there

    run_app(tui_store, scenario, Broken)


def record_notifications(app) -> list[tuple[str, str]]:
    """What the app notifies from now on, as (message, severity)."""
    notes = []

    def notify(message, *, severity="information", **kwargs):
        notes.append((message, severity))

    app.notify = notify
    return notes


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        pytest.param(
            ScoreReport(to_score=2, up_to_date=1, scored=2),
            ("Scoring finished: 2 scored.", "information"),
            id="all-scored",
        ),
        pytest.param(
            ScoreReport(to_score=0, up_to_date=3, scored=0),
            ("Already up to date: nothing to score.", "information"),
            id="up-to-date",
        ),
        pytest.param(
            ScoreReport(to_score=3, up_to_date=0, scored=1),
            (f"1 scored, 2 not scored: see {LOG_PATH}", "warning"),
            id="some-not-scored",
        ),
    ],
)
def test_the_end_of_a_run_tells_what_it_did(tui_store, report, expected):
    class Done:
        async def score(self, uid=None, on_progress=None):
            return report

    async def scenario(app, pilot):
        notes = record_notifications(app)
        await pilot.press("s")
        await wait_for_scoring(app, pilot)

        assert notes == [expected]

    run_app(tui_store, scenario, Done)


def test_a_job_the_llm_failed_to_score_is_reported(tui_store, user_files, profile_path):
    client = FakeClient()
    client.error = RuntimeError("401 Unauthorized")

    def factory() -> ScoreService:
        return ScoreService(
            config=LLMServiceConfig(max_async_requests=2),
            client=client,
            store=tui_store,
            rubric=load_rubric(user_files),
            user_profile=user_files.read_profile(),
        )

    async def scenario(app, pilot):
        notes = record_notifications(app)
        await pilot.press("down", "down")  # the unscored Rust job
        await pilot.press("s")
        await wait_for_scoring(app, pilot)

        assert notes == [(f"0 scored, 1 not scored: see {LOG_PATH}", "warning")]

    run_app(tui_store, scenario, factory)


def test_without_a_scorer_the_keys_only_say_it_is_unavailable(tui_store):
    async def scenario(app, pilot):
        await pilot.press("s", "x")
        await pilot.pause()

        assert titles(app)

    run_app(tui_store, scenario)


# ---------------------------------------------------------------------
# Closing: Textual removes the widgets before it stops the timers and the
# handlers, so a callback can still run once they are gone
# ---------------------------------------------------------------------


def highlight(uid: str) -> SimpleNamespace:
    """What `on_data_table_row_highlighted` reads of a RowHighlighted."""
    return SimpleNamespace(row_key=SimpleNamespace(value=uid))


LATE_CALLBACKS = {
    "poll": lambda app: app._poll_scoring(),
    "row highlighted": lambda app: app.on_data_table_row_highlighted(
        highlight("greenhouse:globex:2")
    ),
    "input changed": lambda app: app.on_input_changed(None),
    "select changed": lambda app: app.on_select_changed(None),
    "selection changed": lambda app: app.on_selection_list_selected_changed(),
}


@pytest.mark.parametrize("call", LATE_CALLBACKS.values(), ids=LATE_CALLBACKS)
def test_a_callback_that_runs_once_the_app_is_closed_is_ignored(
    tui_store, scorer_factory, call
):
    async def main():
        app = JobFinderApp(tui_store, TAGS, scorer_factory, log_path=LOG_PATH)
        async with app.run_test(size=(160, 40)) as pilot:
            await pilot.pause()
        assert not app.is_running

        await call(app)  # the widgets are gone: NoMatches without the guard

    asyncio.run(main())


class SlowReload:
    """The store, except that once armed, a full reload waits for the widgets
    of the app to be gone, as when the app closes during the reload."""

    def __init__(self, store):
        self._store = store
        self.app = None
        self.armed = False
        self.waiting = asyncio.Event()

    def __getattr__(self, name):
        return getattr(self._store, name)

    async def list_jobs_with_scores(self, uid=None):
        jobs = await self._store.list_jobs_with_scores(uid)
        if self.armed and uid is None:
            self.waiting.set()
            # no await between the widgets being gone and the reload going on,
            # or Textual stops the timer first and the reload is just cancelled
            while self.app.is_running or self.app.query("#sort"):
                await asyncio.sleep(0)
        return jobs


def test_closing_the_app_during_the_reload_after_a_run_is_not_an_error(tui_store):
    class Broken:
        async def score(self, uid=None, on_progress=None):
            raise RuntimeError("no key")

    store = SlowReload(tui_store)

    async def main():
        app = JobFinderApp(store, TAGS, Broken, log_path=LOG_PATH)
        store.app = app
        async with app.run_test(size=(160, 40)) as pilot:
            await pilot.pause()
            store.armed = True
            await pilot.press("s")
            await asyncio.wait_for(store.waiting.wait(), timeout=5)
        assert not app.is_running

    asyncio.run(main())


def test_a_missing_widget_still_raises_while_the_app_runs(tui_store):
    async def scenario(app, pilot):
        await app.query_one("#count").remove()

        with pytest.raises(NoMatches):
            await app.on_input_changed(None)

    run_app(tui_store, scenario)

import asyncio
import logging
import runpy
import tomllib
from importlib.metadata import version
from pathlib import Path

import httpx
import pytest
from httpx_retries import RetryTransport

from jobfinder import HttpConfig, cli
from jobfinder.adapters import ADAPTERS
from jobfinder.scoring.rubric import build_rubric
from jobfinder.search.session import build_session
from jobfinder.storage import StoreError, build_store
from jobfinder.storage.providers import SqliteStore


@pytest.fixture
def parser():
    return cli.build_parser()


# ---------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------


def test_config_and_data_default_to_none(parser):
    args = parser.parse_args(["search"])

    assert (args.config, args.data) == (None, None)


def test_config_and_data_go_before_the_subcommand(parser):
    args = parser.parse_args(["--config", "cfg", "--data", "dt", "search"])

    assert (args.config, args.data) == ("cfg", "dt")


def test_config_after_the_subcommand_is_rejected(parser):
    with pytest.raises(SystemExit):
        parser.parse_args(["search", "--config", "other"])


def test_search_defaults(parser):
    args = parser.parse_args(["search"])

    assert (args.ats, args.company, args.dry_run) == (None, None, False)


def test_search_options(parser):
    args = parser.parse_args(
        ["search", "--ats", "greenhouse", "--company", "acme", "--dry-run"]
    )

    assert (args.ats, args.company, args.dry_run) == ("greenhouse", "acme", True)


def test_search_rejects_an_unknown_ats(parser):
    with pytest.raises(SystemExit):
        parser.parse_args(["search", "--ats", "unknown"])


def test_score_defaults(parser):
    assert parser.parse_args(["score"]).uid is None


def test_score_uid(parser):
    assert parser.parse_args(["score", "--uid", "greenhouse:acme:1"]).uid == (
        "greenhouse:acme:1"
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["score", "--user-config", "me.md"],
        ["score", "--scoring-config", "rubric.yaml"],
        ["tui", "--user-config", "me.md"],
        ["tui", "--scoring-config", "rubric.yaml"],
    ],
)
def test_the_profile_and_rubric_paths_are_no_longer_options(parser, argv):
    # they are matching.yaml and profile.md of the config directory
    with pytest.raises(SystemExit):
        parser.parse_args(argv)


def test_init_is_a_subcommand(parser):
    assert parser.parse_args(["init"]).command == "init"


# ---------------------------------------------------------------------
# main
# ---------------------------------------------------------------------


def test_main_without_subcommand_prints_help(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["jobfinder"])

    cli.main()

    assert "usage: jobfinder" in capsys.readouterr().out


@pytest.fixture
def bare_root_logger(monkeypatch):
    """Empties the root logger when called, so that main sets its handlers: call it
    in the test, pytest adds its own when the test starts. They are closed after."""
    root = logging.getLogger()

    def empty() -> None:
        monkeypatch.setattr(root, "handlers", [])
        monkeypatch.setattr(root, "level", root.level)

    yield empty
    for handler in root.handlers:
        handler.close()


def test_the_logs_of_a_command_go_to_stderr(
    monkeypatch, config_file, bare_root_logger, capsys
):
    bare_root_logger()

    class FakeSearchService:
        def __init__(self, **kwargs):
            pass

        async def search(self):
            logging.getLogger("jobfinder.search").warning("while searching")

    monkeypatch.setattr("jobfinder.commands.search.SearchService", FakeSearchService)

    run_main(monkeypatch, "--config", str(config_file.parent), "search")

    assert "WARNING [jobfinder.search] while searching" in capsys.readouterr().err


def test_the_logs_of_the_dashboard_go_to_its_log_file(
    monkeypatch, config_file, tmp_path, bare_root_logger, capsys
):
    bare_root_logger()

    class FakeApp:
        def __init__(self, *args, **kwargs):
            pass

        async def run_async(self):
            logging.getLogger("jobfinder.tui").warning("while the app runs")

    monkeypatch.setattr("jobfinder.tui.JobFinderApp", FakeApp)
    data = tmp_path / "data"
    data.mkdir()
    (data / "jobfinder.log").write_text("the previous run\n", encoding="utf-8")

    run_main(
        monkeypatch, "--config", str(config_file.parent), "--data", str(data), "tui"
    )

    assert "while the app runs" not in capsys.readouterr().err
    log = (data / "jobfinder.log").read_text(encoding="utf-8")
    assert log.startswith("the previous run\n")  # appended to
    assert "WARNING [jobfinder.tui] while the app runs" in log


def test_a_search_without_a_search_section_exits_with_what_to_write(
    monkeypatch, write_user_file, capsys
):
    write_user_file("config.yaml", {"http": {"timeout_s": 30}})  # no search

    with pytest.raises(SystemExit) as exited:
        run_main(monkeypatch, "search", "--dry-run")

    assert "write the `search` section of your config.yaml" in str(exited.value.code)


def test_main_runs_the_search_handler(monkeypatch, config_file, tmp_path):
    monkeypatch.chdir(tmp_path)
    calls = []

    class FakeSearchService:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        async def search(self):
            calls.append("searched")

    monkeypatch.setattr("jobfinder.commands.search.SearchService", FakeSearchService)
    monkeypatch.setattr(
        "sys.argv",
        ["jobfinder", "--config", str(config_file.parent), "search", "--dry-run"],
    )

    cli.main()

    options, searched = calls
    assert searched == "searched"
    assert options["dry_run"] is True
    assert options["ats_name"] is None
    assert options["company_slug"] is None


def test_main_runs_the_score_handler(
    monkeypatch, config_file, tmp_path, rubric_path, profile_path
):
    monkeypatch.chdir(tmp_path)
    calls = []

    class FakeScoreService:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        async def score(self, uid, on_progress=None):
            calls.append(uid)

    monkeypatch.setattr("jobfinder.scoring.factory.ScoreService", FakeScoreService)
    monkeypatch.setattr("jobfinder.scoring.factory.build_client", lambda config: config)
    monkeypatch.setattr(
        "sys.argv",
        [
            "jobfinder",
            "--config",
            str(config_file.parent),
            "score",
            "--uid",
            "greenhouse:acme:1",
        ],
    )

    cli.main()

    options, uid = calls
    assert uid == "greenhouse:acme:1"
    assert options["user_profile"] == "# Candidate\n\n- Python, Go"
    assert options["rubric"] == build_rubric()  # the user's copy overrides nothing
    assert options["client"].model == "some/model"
    assert options["config"].max_async_requests == 5


class FakeStore:
    def __init__(self, events: list) -> None:
        self.events = events

    async def __aenter__(self):
        self.events.append("open")
        return self

    async def __aexit__(self, *exc_info) -> None:
        self.events.append("close")


@pytest.fixture
def events(monkeypatch) -> list:
    """Events recorded by a fake store and a fake search service."""
    events: list = []
    store = FakeStore(events)

    class FakeSearchService:
        def __init__(self, **kwargs):
            events.append(("service", kwargs["store"] is store))

        async def search(self):
            events.append("search")
            if events.count("fail"):
                raise RuntimeError("search failed")

    monkeypatch.setattr("jobfinder.cli.build_store", lambda config, db_path: store)
    monkeypatch.setattr("jobfinder.commands.search.SearchService", FakeSearchService)
    return events


def test_main_opens_the_store_before_the_handler_and_closes_it_after(
    monkeypatch, config_file, events
):
    monkeypatch.setattr(
        "sys.argv", ["jobfinder", "--config", str(config_file.parent), "search"]
    )

    cli.main()

    assert events == ["open", ("service", True), "search", "close"]


def test_main_closes_the_store_when_the_handler_fails(monkeypatch, config_file, events):
    events.append("fail")
    monkeypatch.setattr(
        "sys.argv", ["jobfinder", "--config", str(config_file.parent), "search"]
    )

    with pytest.raises(RuntimeError, match="search failed"):
        cli.main()

    assert events[-1] == "close"
    assert events.count("open") == 1


def test_running_the_package_as_a_module_calls_main(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["jobfinder"])

    runpy.run_module("jobfinder", run_name="__main__")

    assert "usage: jobfinder" in capsys.readouterr().out


# ---------------------------------------------------------------------
# Adapters registry
# ---------------------------------------------------------------------


def test_every_supported_ats_is_registered():
    assert set(ADAPTERS) == {
        "greenhouse",
        "ashbyhq",
        "eightfold",
        "homerun",
        "lever",
        "smartrecruiters",
        "teamtailor",
        "welcomekit",
        "workable",
        "workday",
    }


@pytest.mark.parametrize(
    ("ats", "params"),
    [
        ("greenhouse", {"content": "true"}),
        ("lever", {"mode": "json"}),
        ("ashbyhq", None),
    ],
)
def test_adapter_request_params(ats, params):
    assert ADAPTERS[ats].params == params


# ---------------------------------------------------------------------
# HTTP session
# ---------------------------------------------------------------------


@pytest.fixture
def http_config(valid_config_data) -> HttpConfig:
    return HttpConfig.model_validate(valid_config_data["http"])


def test_build_session_sends_the_project_user_agent(http_config):
    pyproject = Path(__file__).parent.parent / "pyproject.toml"
    name = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["name"]

    session = build_session(http_config)

    # the version is computed from git when the package is built
    assert session.headers["User-Agent"] == f"{name}/{version(name)}"
    asyncio.run(session.aclose())


def test_user_agent_uses_the_installed_package_version(http_config, monkeypatch):
    # an installed package ships no pyproject.toml: the version comes from metadata
    monkeypatch.setattr("jobfinder.search.session.version", lambda name: "9.9.9")

    session = build_session(http_config)

    assert session.headers["User-Agent"] == "jobfinder/9.9.9"
    asyncio.run(session.aclose())


def test_build_session_retries_through_the_retry_transport(http_config):
    session = build_session(http_config)

    assert isinstance(session, httpx.AsyncClient)
    assert isinstance(session._transport, RetryTransport)
    asyncio.run(session.aclose())


# ---------------------------------------------------------------------
# --version and the errors the user can fix
# ---------------------------------------------------------------------


def run_main(monkeypatch, *argv: str) -> None:
    monkeypatch.setattr("sys.argv", ["jobfinder", *argv])
    cli.main()


def test_version_prints_the_installed_version(monkeypatch, capsys):
    monkeypatch.setattr("jobfinder.cli.version", lambda name: "1.2.3")
    with pytest.raises(SystemExit) as stop:
        cli.build_parser().parse_args(["--version"])

    assert stop.value.code == 0
    assert capsys.readouterr().out.strip() == "jobfinder 1.2.3"


def test_version_is_unknown_when_the_package_is_not_installed(monkeypatch):
    def missing(name):
        raise cli.PackageNotFoundError(name)

    monkeypatch.setattr("jobfinder.cli.version", missing)

    assert cli._version() == "unknown"


def test_an_invalid_config_is_reported_without_a_traceback(
    monkeypatch, write_user_file, user_config_dir
):
    write_user_file("config.yaml", {"search": {"locations": []}, "bogus": 1})

    with pytest.raises(SystemExit) as stop:
        run_main(monkeypatch, "search", "--dry-run")

    message = str(stop.value)
    assert str(user_config_dir) in message
    assert "bogus: Extra inputs are not permitted" in message
    assert "search.locations" in message


def test_an_invalid_yaml_file_is_reported_without_a_traceback(
    monkeypatch, write_user_file
):
    write_user_file("config.yaml", "a: [")

    with pytest.raises(SystemExit, match="not valid YAML"):
        run_main(monkeypatch, "search", "--dry-run")


def test_an_unreadable_encoding_is_reported_without_a_traceback(
    monkeypatch, user_config_dir
):
    (user_config_dir / "config.yaml").write_bytes(b"\xff\xfe\x00 not utf")
    monkeypatch.setattr("jobfinder.file_io.locale.getencoding", lambda: "ascii")

    with pytest.raises(SystemExit, match="cannot be read"):
        run_main(monkeypatch, "search", "--dry-run")


def test_a_missing_api_key_says_which_variable_to_export(
    monkeypatch, config_file, rubric_path, profile_path
):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    with pytest.raises(SystemExit, match="(?s)Cannot score:.*OPENROUTER_API_KEY"):
        run_main(monkeypatch, "score")


def test_missing_scoring_files_are_all_reported_with_the_fix(
    monkeypatch, config_file, user_config_dir
):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    with pytest.raises(SystemExit) as stop:
        run_main(monkeypatch, "score")

    message = str(stop.value)
    assert "matching.yaml" not in message  # the built-in rubric is used
    assert str(user_config_dir / "profile.md") in message
    assert "jobfinder init" in message


def test_a_storage_error_is_reported_without_a_traceback(monkeypatch, config_file):
    class BrokenStore:
        async def __aenter__(self):
            raise StoreError("database is locked")

        async def __aexit__(self, *exc):
            return None

    monkeypatch.setattr("jobfinder.cli.build_store", lambda *a, **k: BrokenStore())

    with pytest.raises(SystemExit, match="Storage error: database is locked"):
        run_main(monkeypatch, "search", "--dry-run")


def test_ctrl_c_exits_quietly(monkeypatch, config_file):
    class Interrupted:
        async def __aenter__(self):
            raise KeyboardInterrupt

        async def __aexit__(self, *exc):
            return None

    monkeypatch.setattr("jobfinder.cli.build_store", lambda *a, **k: Interrupted())

    with pytest.raises(SystemExit) as stop:
        run_main(monkeypatch, "search", "--dry-run")

    assert stop.value.code == 130


def test_the_data_option_chooses_the_database_directory(
    monkeypatch, tmp_path, config_file, events
):
    db_paths = []

    def build(config, db_path):
        db_paths.append(db_path)
        return FakeStore(events)

    monkeypatch.setattr("jobfinder.cli.build_store", build)
    monkeypatch.setattr(
        "sys.argv", ["jobfinder", "--data", str(tmp_path / "elsewhere"), "search"]
    )

    cli.main()

    assert db_paths == [tmp_path / "elsewhere" / "jobfinder.db"]


def test_build_store_puts_the_sqlite_database_at_the_given_path(tmp_path, user_files):
    path = tmp_path / "elsewhere" / "jobfinder.db"

    store = build_store(cli.load_config(user_files).storage, path)

    assert isinstance(store, SqliteStore)
    assert store._path == path

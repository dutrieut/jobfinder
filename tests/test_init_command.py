import asyncio
from collections.abc import Sequence
from importlib.resources import files

import pytest

from jobfinder import cli, load_companies_config, load_config
from jobfinder.user_files import CONFIG_PATH_ENV, DATA_PATH_ENV, UserFiles

TEMPLATES = ["companies.yaml", "config.yaml", "cv.yaml", "matching.yaml", "profile.md"]


def run_init(*init_args: str, options: Sequence[str] = ()) -> None:
    """`jobfinder [options] init [init_args]`, as cli.main runs it."""
    args = cli.build_parser().parse_args([*options, "init", *init_args])
    asyncio.run(args.handler(args, UserFiles.locate(args.config, args.data)))


@pytest.fixture
def fresh_dirs(tmp_path, monkeypatch):
    """Config and data directories that do not exist yet."""
    config, data = tmp_path / "new_config", tmp_path / "new_data"
    monkeypatch.setenv(CONFIG_PATH_ENV, str(config))
    monkeypatch.setenv(DATA_PATH_ENV, str(data))
    return config, data


def test_the_templates_are_packaged():
    templates = files("jobfinder.templates")

    assert sorted(f.name for f in templates.iterdir() if f.is_file()) == TEMPLATES


def test_init_writes_the_templates_and_creates_the_directories(fresh_dirs):
    config, data = fresh_dirs

    run_init()

    assert sorted(p.name for p in config.iterdir()) == TEMPLATES
    assert data.is_dir()
    for name in TEMPLATES:
        template = files("jobfinder.templates").joinpath(name)
        assert (config / name).read_bytes() == template.read_bytes()


def test_init_points_to_the_agent_next(fresh_dirs, capsys):
    run_init()

    next_step = capsys.readouterr().out.split("Next, fill in")[1]
    assert "jobfinder search" in next_step
    assert "jobfinder mcp" in next_step
    assert "jobfinder tui" not in next_step


def test_init_names_the_files_to_fill_in_and_how_to_open_them(fresh_dirs, capsys):
    config, _ = fresh_dirs

    run_init()

    next_step = capsys.readouterr().out.split("Next, fill in")[1]
    assert str(config / "profile.md") in next_step
    assert str(config / "cv.yaml") in next_step
    assert "jobfinder edit profile" in next_step
    assert "jobfinder edit cv" in next_step


def test_init_uses_the_directories_given_on_the_command_line(tmp_path):
    config, data = tmp_path / "cli_config", tmp_path / "cli_data"

    run_init(options=["--config", str(config), "--data", str(data)])

    assert sorted(p.name for p in config.iterdir()) == TEMPLATES
    assert data.is_dir()


def test_init_does_not_overwrite_an_existing_file(fresh_dirs, capsys):
    config, _ = fresh_dirs
    config.mkdir()
    (config / "profile.md").write_text("my own profile", encoding="utf-8")

    run_init()

    assert (config / "profile.md").read_text(encoding="utf-8") == "my own profile"
    assert (config / "config.yaml").exists()
    assert "profile.md already exists" in capsys.readouterr().out


def test_init_force_overwrites_the_existing_files(fresh_dirs, capsys):
    config, _ = fresh_dirs
    run_init()
    (config / "profile.md").write_text("my own profile", encoding="utf-8")

    run_init("--force")

    template = files("jobfinder.templates").joinpath("profile.md")
    assert (config / "profile.md").read_bytes() == template.read_bytes()


def test_init_says_how_to_overwrite(fresh_dirs, capsys):
    run_init()
    capsys.readouterr()

    run_init()

    assert "--force" in capsys.readouterr().out


def test_init_twice_changes_nothing(fresh_dirs):
    config, _ = fresh_dirs
    run_init()
    (config / "config.yaml").write_text("search: {}", encoding="utf-8")

    run_init()

    assert (config / "config.yaml").read_text(encoding="utf-8") == "search: {}"


def test_init_tells_where_the_directories_are_and_how_to_change_them(
    fresh_dirs, capsys
):
    config, data = fresh_dirs

    run_init()

    out = capsys.readouterr().out
    assert str(config) in out
    assert str(data) in out
    assert CONFIG_PATH_ENV in out
    assert DATA_PATH_ENV in out


def test_main_runs_init_without_loading_the_config_nor_opening_the_store(
    fresh_dirs, monkeypatch
):
    def forbidden(*args, **kwargs):
        raise AssertionError("must not be called by init")

    monkeypatch.setattr("jobfinder.cli.load_config", forbidden)
    monkeypatch.setattr("jobfinder.cli.load_companies_config", forbidden)
    monkeypatch.setattr("jobfinder.cli.build_store", forbidden)
    monkeypatch.setattr("sys.argv", ["jobfinder", "init"])

    cli.main()

    config, _ = fresh_dirs
    assert (config / "config.yaml").exists()


def test_a_config_made_by_init_is_loadable(fresh_dirs):
    run_init()
    user_files = UserFiles.locate()  # the directories init just wrote

    assert load_config(user_files).ats  # valid, with or without a search
    assert load_companies_config(
        user_files
    ).ats  # the defaults: the user's list is empty

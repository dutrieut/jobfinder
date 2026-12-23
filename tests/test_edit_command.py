import asyncio
import os

import pytest

from jobfinder import cli
from jobfinder.commands import edit
from jobfinder.errors import JobfinderError
from jobfinder.user_files import UserFiles


@pytest.fixture
def opened(monkeypatch):
    """The commands run to open a file, instead of running them."""
    commands = []
    monkeypatch.setattr(
        "jobfinder.commands.edit.subprocess.run",
        lambda command, check: commands.append(command),
    )
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    return commands


def run_edit(name: str) -> None:
    """`jobfinder edit <name>`, as cli.main runs it."""
    args = cli.build_parser().parse_args(["edit", name])
    asyncio.run(args.handler(args, UserFiles.locate()))


@pytest.mark.parametrize(
    ("name", "file"),
    [
        ("profile", "profile.md"),
        ("cv", "cv.yaml"),
        ("config", "config.yaml"),
        ("companies", "companies.yaml"),
        ("matching", "matching.yaml"),
    ],
)
def test_each_user_file_opens_in_the_editor(
    monkeypatch, opened, user_config_dir, name, file
):
    (user_config_dir / file).write_text("", encoding="utf-8")
    monkeypatch.setenv("EDITOR", "myeditor")

    run_edit(name)

    assert opened == [["myeditor", str(user_config_dir / file)]]


def test_the_editor_may_have_options(monkeypatch, opened, cv_file):
    monkeypatch.setenv("EDITOR", "code --wait")

    run_edit("cv")

    assert opened == [["code", "--wait", str(cv_file)]]


def test_visual_wins_over_editor(monkeypatch, opened, cv_file):
    monkeypatch.setenv("VISUAL", "gui-editor")
    monkeypatch.setenv("EDITOR", "vi")

    run_edit("cv")

    assert opened == [["gui-editor", str(cv_file)]]


@pytest.mark.parametrize(
    ("platform", "opener"), [("darwin", "open"), ("linux", "xdg-open")]
)
def test_without_an_editor_the_system_opens_it(
    monkeypatch, opened, cv_file, platform, opener
):
    monkeypatch.setattr("sys.platform", platform)

    run_edit("cv")

    assert opened == [[opener, str(cv_file)]]


def test_on_windows_without_an_editor_the_application_of_the_file_opens_it(
    monkeypatch, opened, cv_file
):
    started = []
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr(os, "startfile", started.append, raising=False)

    run_edit("cv")

    assert started == [cv_file]
    assert opened == []


def test_the_path_is_printed(monkeypatch, opened, cv_file, capsys):
    monkeypatch.setenv("EDITOR", "myeditor")

    run_edit("cv")

    assert str(cv_file) in capsys.readouterr().out


def test_a_missing_file_says_to_run_init(opened, user_config_dir):
    with pytest.raises(
        JobfinderError, match=r"cv\.yaml does not exist.*jobfinder init"
    ):
        run_edit("cv")

    assert opened == []


def test_an_editor_that_cannot_be_run_says_what_to_do(monkeypatch, cv_file):
    def missing(command, check):
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr("jobfinder.commands.edit.subprocess.run", missing)
    monkeypatch.setenv("EDITOR", "not-an-editor")

    with pytest.raises(JobfinderError, match="cannot open .*set the EDITOR"):
        run_edit("cv")


def test_an_unknown_file_is_refused():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["edit", "secrets"])


def test_edit_needs_no_config(monkeypatch, opened, write_user_file, cv_file):
    # an invalid config is no reason not to open it: it is the one to fix
    write_user_file("config.yaml", "search: [")
    monkeypatch.setenv("EDITOR", "myeditor")
    monkeypatch.setattr("sys.argv", ["jobfinder", "edit", "config"])

    cli.main()

    assert opened[0][-1].endswith("config.yaml")


def test_the_command_is_registered():
    assert cli.build_parser().parse_args(["edit", "cv"]).handler is edit.run

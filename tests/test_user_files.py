from pathlib import Path

from jobfinder import user_path
from jobfinder.user_path import (
    JOBFINDER_CONFIG_ENV,
    JOBFINDER_DATA_ENV,
    config_dir,
    data_dir,
    db_path,
)


def test_the_cli_path_wins_over_the_environment():
    assert config_dir("from-cli") == Path("from-cli")
    assert data_dir("from-cli") == Path("from-cli")


def test_the_environment_gives_the_directories(user_config_dir, user_data_dir):
    assert config_dir() == user_config_dir
    assert data_dir() == user_data_dir


def test_the_standard_directories_are_used_without_cli_path_nor_environment(
    monkeypatch,
):
    monkeypatch.delenv(JOBFINDER_CONFIG_ENV)
    monkeypatch.delenv(JOBFINDER_DATA_ENV)
    monkeypatch.setattr(user_path, "user_config_path", lambda *a, **k: Path("std-cfg"))
    monkeypatch.setattr(user_path, "user_data_path", lambda *a, **k: Path("std-data"))

    assert config_dir() == Path("std-cfg")
    assert data_dir() == Path("std-data")


def test_an_empty_environment_variable_is_ignored(monkeypatch):
    monkeypatch.setenv(JOBFINDER_CONFIG_ENV, "")
    monkeypatch.setattr(user_path, "user_config_path", lambda *a, **k: Path("std-cfg"))

    assert config_dir() == Path("std-cfg")


def test_the_standard_directories_are_named_after_the_application(monkeypatch):
    monkeypatch.delenv(JOBFINDER_CONFIG_ENV)
    monkeypatch.delenv(JOBFINDER_DATA_ENV)

    assert config_dir().name == "jobfinder"
    assert data_dir().parts[-1] == "jobfinder"


def test_the_database_is_in_the_data_directory(user_data_dir):
    assert db_path() == user_data_dir / "jobfinder.db"

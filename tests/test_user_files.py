import logging
from pathlib import Path

import pytest
from fakes import cv_source

from jobfinder import user_files as user_files_module
from jobfinder.errors import ConfigError
from jobfinder.user_files import CONFIG_PATH_ENV, DATA_PATH_ENV, UserFiles

# ---------------------------------------------------------------------
# Directories
# ---------------------------------------------------------------------


def test_the_cli_path_wins_over_the_environment():
    files = UserFiles.locate("cfg-from-cli", "data-from-cli")

    assert files.config_dir == Path("cfg-from-cli")
    assert files.data_dir == Path("data-from-cli")


def test_the_environment_gives_the_directories(user_config_dir, user_data_dir):
    files = UserFiles.locate()

    assert files.config_dir == user_config_dir
    assert files.data_dir == user_data_dir


def test_the_standard_directories_are_used_without_cli_path_nor_environment(
    monkeypatch,
):
    monkeypatch.delenv(CONFIG_PATH_ENV)
    monkeypatch.delenv(DATA_PATH_ENV)
    monkeypatch.setattr(
        user_files_module, "user_config_path", lambda *a, **k: Path("std-cfg")
    )
    monkeypatch.setattr(
        user_files_module, "user_data_path", lambda *a, **k: Path("std-data")
    )

    files = UserFiles.locate()

    assert files.config_dir == Path("std-cfg")
    assert files.data_dir == Path("std-data")


def test_an_empty_environment_variable_is_ignored(monkeypatch):
    monkeypatch.setenv(CONFIG_PATH_ENV, "")
    monkeypatch.setattr(
        user_files_module, "user_config_path", lambda *a, **k: Path("std-cfg")
    )

    assert UserFiles.locate().config_dir == Path("std-cfg")


def test_the_standard_directories_are_named_after_the_application(monkeypatch):
    monkeypatch.delenv(CONFIG_PATH_ENV)
    monkeypatch.delenv(DATA_PATH_ENV)

    files = UserFiles.locate()

    assert files.config_dir.name == "jobfinder"
    assert files.data_dir.parts[-1] == "jobfinder"


def test_the_files_are_in_their_directories(tmp_path):
    files = UserFiles(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data")

    assert files.config_path == tmp_path / "cfg" / "config.yaml"
    assert files.companies_path == tmp_path / "cfg" / "companies.yaml"
    assert files.rubric_path == tmp_path / "cfg" / "matching.yaml"
    assert files.profile_path == tmp_path / "cfg" / "profile.md"
    assert files.cv_path == tmp_path / "cfg" / "cv.yaml"
    assert files.db_path == tmp_path / "data" / "jobfinder.db"


# ---------------------------------------------------------------------
# The YAML files: optional
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "read"),
    [
        ("config.yaml", UserFiles.read_config),
        ("companies.yaml", UserFiles.read_companies),
        ("matching.yaml", UserFiles.read_rubric),
    ],
)
def test_each_yaml_file_is_read_as_a_mapping(user_files, write_user_file, name, read):
    write_user_file(name, {"key": "value"})

    assert read(user_files) == {"key": "value"}


def test_a_missing_yaml_file_is_none(user_files):
    assert user_files.read_config() is None


def test_an_empty_yaml_file_is_none(user_files, write_user_file):
    write_user_file("config.yaml", "# only comments\n")

    assert user_files.read_config() is None


def test_a_yaml_file_that_is_not_a_mapping_is_a_config_error(
    user_files, write_user_file
):
    path = write_user_file("config.yaml", "- a\n- list\n")

    with pytest.raises(ConfigError, match="expected 'key: value' pairs") as raised:
        user_files.read_config()

    assert str(path) in str(raised.value)
    assert "got a list" in str(raised.value)


# ---------------------------------------------------------------------
# The profile: required
# ---------------------------------------------------------------------


def test_the_profile_is_read(user_files, profile_path):
    assert user_files.read_profile() == "# Candidate\n\n- Python, Go"


def test_the_profile_is_the_same_text_whatever_its_line_endings(
    user_files, user_config_dir
):
    (user_config_dir / "profile.md").write_bytes(b"# Candidate\r\n\r\n- Go")

    assert user_files.read_profile() == "# Candidate\n\n- Go"


def test_the_profile_is_read_whatever_its_encoding(user_files, user_config_dir):
    (user_config_dir / "profile.md").write_bytes("# Zoé".encode("utf-16"))

    assert user_files.read_profile() == "# Zoé"


def test_a_missing_profile_says_how_to_get_one(user_files):
    with pytest.raises(ConfigError, match="profile not found.*jobfinder init"):
        user_files.read_profile()


def test_an_empty_profile_is_a_config_error(user_files, profile_path):
    profile_path.write_text("  \n", encoding="utf-8")

    with pytest.raises(ConfigError, match="is empty"):
        user_files.read_profile()


def test_an_unreadable_profile_is_a_config_error(user_files, profile_path, monkeypatch):
    profile_path.write_bytes("Zoé".encode("cp1252"))
    monkeypatch.setattr("jobfinder.file_io.locale.getencoding", lambda: "ascii")

    with pytest.raises(ConfigError, match="cannot be read.*re-save") as raised:
        user_files.read_profile()

    assert str(profile_path) in str(raised.value)


def test_a_profile_with_todo_placeholders_is_reported(user_files, profile_path, caplog):
    profile_path.write_text("- Target roles: TODO", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        user_files.read_profile()

    assert "TODO placeholders" in caplog.text
    assert str(profile_path) in caplog.text


def test_a_filled_profile_gives_no_warning(user_files, profile_path, caplog):
    with caplog.at_level(logging.WARNING):
        user_files.read_profile()

    assert caplog.records == []


# ---------------------------------------------------------------------
# The CV: required to write one, read like the profile
# ---------------------------------------------------------------------


def test_the_cv_is_read(user_files, cv_file):
    assert user_files.read_cv() == cv_source()


def test_a_cv_that_is_not_a_mapping_is_a_config_error(user_files, cv_file):
    cv_file.write_text("- a\n- b\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="expected 'key: value' pairs.*got a list"):
        user_files.read_cv()


def test_a_cv_that_is_not_yaml_is_a_config_error_naming_the_file(user_files, cv_file):
    cv_file.write_text("header: [", encoding="utf-8")

    with pytest.raises(ConfigError, match=r"cv\.yaml is not valid YAML"):
        user_files.read_cv()


def test_the_old_markdown_cv_is_no_longer_read_and_the_error_says_so(
    user_files, user_config_dir
):
    (user_config_dir / "cv.md").write_text("# My CV", encoding="utf-8")

    with pytest.raises(ConfigError, match=r"cv\.md is no longer read.*cv\.yaml"):
        user_files.read_cv()


def test_a_missing_cv_says_how_to_get_one(user_files):
    with pytest.raises(ConfigError, match="CV not found.*jobfinder init"):
        user_files.read_cv()


def test_an_empty_cv_is_a_config_error(user_files, cv_file):
    cv_file.write_text("\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="is empty: write your experience"):
        user_files.read_cv()


def test_a_cv_with_todo_placeholders_is_reported(user_files, cv_file, caplog):
    cv_file.write_text("# TODO: replace\nheader: {name: Sam}\n", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        user_files.read_cv()

    assert "fill in your CV" in caplog.text
    assert str(cv_file) in caplog.text


# ---------------------------------------------------------------------
# Missing user files
# ---------------------------------------------------------------------

SEARCH = {"locations": ["Paris"], "title_keywords": ["Engineer"]}


def test_one_warning_names_every_missing_user_file(user_files, caplog):
    with caplog.at_level("WARNING"):
        user_files.warn_if_not_initialized()

    [record] = caplog.records
    assert "config.yaml, companies.yaml, matching.yaml" in record.getMessage()
    assert str(user_files.config_dir) in record.getMessage()
    assert "jobfinder init" in record.getMessage()


def test_only_the_missing_file_is_named(user_files, write_user_file, caplog):
    write_user_file("config.yaml", {"search": SEARCH})

    with caplog.at_level("WARNING"):
        user_files.warn_if_not_initialized()

    [record] = caplog.records
    assert "companies.yaml, matching.yaml missing" in record.getMessage()


def test_no_warning_when_the_user_files_exist(user_files, write_user_file, caplog):
    write_user_file("config.yaml", {"search": SEARCH})
    write_user_file("companies.yaml", {"ats": {}})
    write_user_file("matching.yaml", "# nothing to override")

    with caplog.at_level("WARNING"):
        user_files.warn_if_not_initialized()

    assert caplog.records == []

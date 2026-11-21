import logging

import pytest

from jobfinder import load_config
from jobfinder.scoring import ScorerSetupError, build_scorer


@pytest.fixture
def build(config_file, rubric_path, profile_path, monkeypatch, user_files):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    def _build():
        return build_scorer(
            config=load_config(user_files), store=None, user_files=user_files
        )

    return _build


def test_a_filled_profile_gives_no_warning(build, caplog):
    with caplog.at_level(logging.WARNING):
        build()

    assert "TODO" not in caplog.text


def test_a_profile_with_todo_placeholders_is_reported(build, profile_path, caplog):
    profile_path.write_text("- Target roles: TODO", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        build()

    assert "TODO placeholders" in caplog.text
    assert str(profile_path) in caplog.text


def test_a_missing_profile_is_reported_with_the_way_to_fix_it(build, profile_path):
    profile_path.unlink()

    with pytest.raises(ScorerSetupError, match="profile not found.*jobfinder init"):
        build()


def test_a_missing_user_rubric_means_the_built_in_one(build, rubric_path):
    rubric_path.unlink()

    assert build() is not None


def test_an_invalid_rubric_is_reported_with_its_path(build, rubric_path):
    rubric_path.write_text("a: [", encoding="utf-8")

    with pytest.raises(ScorerSetupError, match="matching.yaml is not valid YAML"):
        build()


def test_an_empty_profile_is_reported(build, profile_path):
    profile_path.write_text("  \n", encoding="utf-8")

    with pytest.raises(ScorerSetupError, match="is empty"):
        build()


def test_an_unreadable_profile_is_reported(build, profile_path, monkeypatch):
    profile_path.write_bytes("Zoé".encode("cp1252"))
    monkeypatch.setattr("jobfinder.file_io.locale.getencoding", lambda: "ascii")

    with pytest.raises(ScorerSetupError, match="profile.md cannot be read"):
        build()


def test_a_missing_api_key_is_reported_with_its_name(build, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")

    with pytest.raises(ScorerSetupError, match="OPENROUTER_API_KEY.*api_key_name"):
        build()


def test_every_problem_is_reported_at_once(
    build, rubric_path, profile_path, monkeypatch
):
    rubric_path.write_text("a: [", encoding="utf-8")
    profile_path.unlink()
    monkeypatch.delenv("OPENROUTER_API_KEY")

    with pytest.raises(ScorerSetupError) as raised:
        build()

    bullets = [line for line in str(raised.value).splitlines() if line[:2] == "- "]
    assert len(bullets) == 3
    assert "matching.yaml" in bullets[0]
    assert "profile not found" in bullets[1]
    assert "OPENROUTER_API_KEY" in bullets[2]


def test_the_factory_never_exits_nor_prints(build, profile_path, capsys):
    profile_path.unlink()

    with pytest.raises(ScorerSetupError):
        build()

    assert capsys.readouterr() == ("", "")

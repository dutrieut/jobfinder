import pytest

from jobfinder import cli
from jobfinder.errors import ConfigError, JobfinderError
from jobfinder.scoring import ScorerSetupError
from jobfinder.scoring.providers.base import ApiKeyError
from jobfinder.scoring.rubric import InvalidRubricError
from jobfinder.storage import StoreError


@pytest.mark.parametrize(
    "error",
    [
        ConfigError,
        ScorerSetupError,
        ApiKeyError,
        InvalidRubricError,
        StoreError,
    ],
)
def test_the_errors_the_user_can_fix_share_one_base(error):
    assert issubclass(error, JobfinderError)


def test_report_is_the_message_by_default():
    assert JobfinderError("something to fix").report() == "something to fix"
    assert ConfigError("bad file").report() == "bad file"


def test_the_scorer_and_store_errors_say_what_failed():
    assert ScorerSetupError("- a\n- b").report() == "Cannot score:\n- a\n- b"
    assert StoreError("locked").report() == "Storage error: locked"


def test_main_reports_any_jobfinder_error_without_a_traceback(monkeypatch, config_file):
    class Boom(JobfinderError):
        def report(self) -> str:
            return "boom, here is how to fix it"

    def fail(*args, **kwargs):
        raise Boom

    monkeypatch.setattr("jobfinder.cli.build_store", fail)
    monkeypatch.setattr("sys.argv", ["jobfinder", "search", "--dry-run"])

    with pytest.raises(SystemExit, match="boom, here is how to fix it"):
        cli.main()


def test_main_does_not_hide_a_bug(monkeypatch, config_file):
    def fail(*args, **kwargs):
        raise RuntimeError("a bug")

    monkeypatch.setattr("jobfinder.cli.build_store", fail)
    monkeypatch.setattr("sys.argv", ["jobfinder", "search", "--dry-run"])

    with pytest.raises(RuntimeError, match="a bug"):
        cli.main()


def test_main_reports_the_errors_of_init_too(monkeypatch):
    def fail(args):
        raise JobfinderError("cannot create the directory")

    monkeypatch.setattr("jobfinder.cli._run_init", fail)
    monkeypatch.setattr("sys.argv", ["jobfinder", "init"])

    with pytest.raises(SystemExit, match="cannot create the directory"):
        cli.main()

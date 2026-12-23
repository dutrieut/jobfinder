import asyncio
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from fakes import cv_source

from jobfinder.models import Job
from jobfinder.storage.providers import SqliteStore
from jobfinder.user_files import CONFIG_PATH_ENV, DATA_PATH_ENV, UserFiles

FIXTURES_DIR = Path(__file__).parent / "fixtures"
# the tests' description of the built-in files of src/jobfinder/defaults/
DEFAULTS_DIR = FIXTURES_DIR / "defaults"


@pytest.fixture(autouse=True)
def builtin_files(request, monkeypatch) -> None:
    """The built-in files are the ones of tests/fixtures/defaults/, so that a
    change of a built-in value breaks no test. The tests marked `real_defaults`
    check the files shipped with the application instead."""
    if request.node.get_closest_marker("real_defaults") is None:
        monkeypatch.setattr("jobfinder.file_io.DEFAULTS", DEFAULTS_DIR)


def _chromium_installed() -> bool:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        return Path(playwright.chromium.executable_path).exists()


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """The tests marked `chromium` need Chromium: skipped when it is missing on
    a machine, a failure in the CI, which installs it."""
    chromium = [item for item in items if item.get_closest_marker("chromium")]
    if not chromium or os.environ.get("CI") or _chromium_installed():
        return
    skip = pytest.mark.skip(
        reason="Chromium is not installed: playwright install chromium"
    )
    for item in chromium:
        item.add_marker(skip)


# ---------------------------------------------------------------------
# Config testing responses
# ---------------------------------------------------------------------
@pytest.fixture
def valid_config_data():
    """A full config: what the defaults and the user's file give once merged."""
    return {
        "ats": [
            {
                "name": "greenhouse",
                "endpoint": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
            }
        ],
        "http": {
            "timeout_s": 20,
            "max_async_requests": 5,
            "retry": {
                "number": 5,
                "backoff_factor": 1.0,
                "respect_retry_after_header": True,
                "status_forcelist": [429, 500, 502, 503, 504],
            },
        },
        "search": {
            "locations": ["Paris", "London"],
            "title_keywords": ["Engineer", "Python"],
        },
        "storage": {"type": "sqlite"},
        "llm": {
            "client": {"provider": "openrouter", "model": "some/model"},
            "service": {"max_async_requests": 5},
        },
        "cv": {
            "sections": ["summary", "experience", "skills"],
            "language": "en",
            "layout": "classic",
        },
    }


@pytest.fixture
def valid_companies_data():
    return {
        "ats": {
            "greenhouse": [
                {"name": "A-TEK", "slug": "atek"},
                {"name": "Acme", "slug": "acme"},
            ]
        }
    }


@pytest.fixture(autouse=True)
def user_config_dir(tmp_path, monkeypatch) -> Path:
    """The user's config directory, so that no test reads the real one."""
    path = tmp_path / "user_config"
    path.mkdir()
    monkeypatch.setenv(CONFIG_PATH_ENV, str(path))
    return path


@pytest.fixture(autouse=True)
def downloads_dir(tmp_path, monkeypatch) -> Path:
    """The user's Downloads, where a CV goes by default: never the real one."""
    path = tmp_path / "downloads"
    monkeypatch.setattr("jobfinder.cv.output.user_downloads_path", lambda: path)
    return path


@pytest.fixture(autouse=True)
def user_data_dir(tmp_path, monkeypatch) -> Path:
    """The user's data directory, so that no test writes in the real one."""
    path = tmp_path / "user_data"
    monkeypatch.setenv(DATA_PATH_ENV, str(path))
    return path


@pytest.fixture
def user_files(user_config_dir, user_data_dir) -> UserFiles:
    return UserFiles(config_dir=user_config_dir, data_dir=user_data_dir)


@pytest.fixture
def write_user_file(user_config_dir) -> Callable[[str, Any], Path]:
    """Write a file of the user's config directory; mappings are dumped as YAML."""

    def _write(name: str, content: Any) -> Path:
        path = user_config_dir / name
        text = content if isinstance(content, str) else yaml.safe_dump(content)
        path.write_text(text, encoding="utf-8")
        return path

    return _write


@pytest.fixture
def config_file(write_user_file, valid_config_data, valid_companies_data) -> Path:
    """The user's config.yaml (a full one) and companies.yaml."""
    write_user_file("companies.yaml", valid_companies_data)
    return write_user_file("config.yaml", valid_config_data)


# ---------------------------------------------------------------------
# API response fixtures
# ---------------------------------------------------------------------
@pytest.fixture
def load_fixture() -> Callable[[str], Any]:
    """Load a JSON API response stored under tests/fixtures/responses/."""

    def _load(relative_path: str) -> Any:
        return json.loads(
            (FIXTURES_DIR / "responses" / relative_path).read_text(encoding="utf-8")
        )

    return _load


@pytest.fixture
def load_fixture_text() -> Callable[[str], str]:
    """Load a text API response (XML...) stored under tests/fixtures/responses/."""

    def _load(relative_path: str) -> str:
        return (FIXTURES_DIR / "responses" / relative_path).read_text(encoding="utf-8")

    return _load


# ---------------------------------------------------------------------
# Domain fixtures
# ---------------------------------------------------------------------
@pytest.fixture
def make_job() -> Callable[..., Job]:
    """Build a Job, overriding any of the default fields."""

    def _make(**overrides: Any) -> Job:
        defaults = {
            "ats": "greenhouse",
            "company": "Acme",
            "company_slug": "acme",
            "job_id": "1",
            "title": "Python Developer",
            "location": "Paris",
            "url": "https://example.com/jobs/1",
            "published_at": None,
            "description_md": "Build things",
        }
        return Job(**{**defaults, **overrides})

    return _make


@pytest.fixture
def store(tmp_path):
    """An opened SQLite store, closed at teardown."""
    store = SqliteStore(tmp_path / "jobfinder.db")
    asyncio.run(store.__aenter__())
    yield store
    asyncio.run(store.__aexit__(None, None, None))


class RecordingStore:
    """Wraps a store, delegates every call to it and records the calls."""

    def __init__(self, store) -> None:
        self._store = store
        self.calls: list[tuple[str, tuple, dict]] = []

    def __getattr__(self, name: str):
        attribute = getattr(self._store, name)

        async def recorded(*args: Any, **kwargs: Any):
            self.calls.append((name, args, kwargs))
            return await attribute(*args, **kwargs)

        return recorded

    def names(self) -> list[str]:
        """Names of the methods called, in order."""
        return [name for name, _, _ in self.calls]

    def calls_to(self, name: str) -> list[tuple[tuple, dict]]:
        """(args, kwargs) of each call to the given method."""
        return [(args, kwargs) for n, args, kwargs in self.calls if n == name]


@pytest.fixture
def recording_store(store) -> RecordingStore:
    return RecordingStore(store)


@pytest.fixture
def default_rubric_path() -> Path:
    """The tests' built-in rubric."""
    return DEFAULTS_DIR / "matching.yaml"


@pytest.fixture
def rubric_path(user_config_dir, default_rubric_path) -> Path:
    """The user's matching.yaml: a full copy of the built-in one, free to modify."""
    path = user_config_dir / "matching.yaml"
    path.write_text(default_rubric_path.read_text(encoding="utf-8"), encoding="utf-8")
    return path


@pytest.fixture
def profile_path(user_config_dir) -> Path:
    """The user's profile.md."""
    path = user_config_dir / "profile.md"
    path.write_text("# Candidate\n\n- Python, Go", encoding="utf-8")
    return path


@pytest.fixture
def cv_file(write_user_file) -> Path:
    """The user's cv.yaml."""
    return write_user_file("cv.yaml", cv_source())

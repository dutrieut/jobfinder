"""Where the user's files are, and how to read them.

The directories come from `--config` / `--data`, else from the environment
variables, else from platformdirs. The YAML files are optional (the application
has its own, in `jobfinder/defaults/`, with the same names); the profile and the
CV are not.
"""

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

import yaml
from platformdirs import user_config_path, user_data_path

from jobfinder.errors import ConfigError, readable_errors
from jobfinder.file_io import read_text, read_yaml

APP_NAME = "jobfinder"
CONFIG_PATH_ENV = "JOBFINDER_CONFIG_PATH"
DATA_PATH_ENV = "JOBFINDER_DATA_PATH"

CONFIG_FILE = "config.yaml"
COMPANIES_FILE = "companies.yaml"
RUBRIC_FILE = "matching.yaml"
PROFILE_FILE = "profile.md"
CV_FILE = "cv.yaml"
LEGACY_CV_FILE = "cv.md"  # until 0.5.0: the CV was Markdown
DB_FILE = "jobfinder.db"
LOG_FILE = "jobfinder.log"

# the files that are optional: the application has its own
_OPTIONAL_FILES = (CONFIG_FILE, COMPANIES_FILE, RUBRIC_FILE)

logger = logging.getLogger(__name__)


def _dir(cli_path: str | None, env_name: str, default: Path) -> Path:
    if cli_path is not None:
        return Path(cli_path)
    if env := os.environ.get(env_name):
        return Path(env)
    return default


@dataclass(frozen=True, slots=True)
class UserFiles:
    config_dir: Path
    data_dir: Path

    @classmethod
    def locate(
        cls, cli_config_path: str | None = None, cli_data_path: str | None = None
    ) -> Self:
        """The directories given on the command line, else by the environment,
        else the usual ones of the platform."""
        return cls(
            config_dir=_dir(
                cli_config_path,
                CONFIG_PATH_ENV,
                user_config_path(APP_NAME, appauthor=False, roaming=True),
            ),
            data_dir=_dir(
                cli_data_path, DATA_PATH_ENV, user_data_path(APP_NAME, appauthor=False)
            ),
        )

    @property
    def config_path(self) -> Path:
        return self.config_dir / CONFIG_FILE

    @property
    def companies_path(self) -> Path:
        return self.config_dir / COMPANIES_FILE

    @property
    def rubric_path(self) -> Path:
        return self.config_dir / RUBRIC_FILE

    @property
    def profile_path(self) -> Path:
        return self.config_dir / PROFILE_FILE

    @property
    def cv_path(self) -> Path:
        return self.config_dir / CV_FILE

    @property
    def db_path(self) -> Path:
        return self.data_dir / DB_FILE

    @property
    def log_path(self) -> Path:
        """Where the dashboard writes its logs: the terminal is its screen."""
        return self.data_dir / LOG_FILE

    def warn_if_not_initialized(self) -> None:
        """One warning naming the user files that are missing: the defaults are used."""
        missing = [n for n in _OPTIONAL_FILES if not (self.config_dir / n).is_file()]
        if missing:
            logger.warning(
                "using the default config: %s missing in %s (run `jobfinder init`)",
                ", ".join(missing),
                self.config_dir,
            )

    def read_config(self) -> dict[str, Any] | None:
        return _read_optional_yaml(self.config_path)

    def read_companies(self) -> dict[str, Any] | None:
        return _read_optional_yaml(self.companies_path)

    def read_rubric(self) -> dict[str, Any] | None:
        return _read_optional_yaml(self.rubric_path)

    def read_profile(self) -> str:
        """The candidate profile. It has no default: missing or empty, it is a
        ConfigError."""
        return _read_markdown(
            self.profile_path,
            "profile",
            empty="describe yourself in it",
            todo="fill in your profile before scoring",
        )

    def read_cv(self) -> dict[str, Any]:
        """The user's CV, the facts from which the agent writes one for a job. It
        has no default: missing or empty, it is a ConfigError."""
        path = self.cv_path
        with readable_errors(path):
            try:
                text = read_text(path)
            except FileNotFoundError:
                raise ConfigError(self._missing_cv()) from None
            if not text.strip():
                raise ConfigError(
                    f"CV {path} is empty: write your experience in it"
                    " (see the template written by `jobfinder init`)"
                )
            if "TODO" in text:
                logger.warning(
                    "%s still has TODO placeholders: fill in your CV before the "
                    "agent writes one",
                    path,
                )
            data = yaml.safe_load(text)
        if not isinstance(data, dict):
            raise ConfigError(
                f"{path}: expected 'key: value' pairs at the top level,"
                f" got a {type(data).__name__}"
            )
        return data

    def _missing_cv(self) -> str:
        message = (
            f"CV not found: {self.cv_path}"
            " (run `jobfinder init` to write the templates)"
        )
        if (self.config_dir / LEGACY_CV_FILE).is_file():
            message += (
                f"; {LEGACY_CV_FILE} is no longer read: move your CV into "
                f"{CV_FILE}, your agent can do it from {LEGACY_CV_FILE}"
            )
        return message


def _read_markdown(path: Path, what: str, *, empty: str, todo: str) -> str:
    """A Markdown file the user must write. Read by the callers directly, not by a
    loader, so its errors are made readable here."""
    with readable_errors(path):
        try:
            text = read_text(path)
        except FileNotFoundError:
            raise ConfigError(
                f"{what} not found: {path}"
                " (run `jobfinder init` to write the templates)"
            ) from None
    if not text.strip():
        raise ConfigError(f"{what} {path} is empty: {empty}")
    if "TODO" in text:
        logger.warning("%s still has TODO placeholders: %s", path, todo)
    return text


def _read_optional_yaml(path: Path) -> dict[str, Any] | None:
    """The mapping in the YAML file at `path`; None if absent or empty.

    Raises the reading errors as they are: the loader that validates the content
    makes them readable, together with the validation errors.
    """
    try:
        data = read_yaml(path)
    except FileNotFoundError:
        return None
    if data is not None and not isinstance(data, dict):
        raise ConfigError(
            f"{path}: expected 'key: value' pairs at the top level,"
            f" got a {type(data).__name__}"
        )
    return data

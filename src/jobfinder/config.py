import logging
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from jobfinder import user_path
from jobfinder.dict_merge import deep_merge
from jobfinder.errors import ConfigError, validation_message
from jobfinder.yaml_io import read_yaml

_CONFIG = "config.yaml"
_COMPANIES_CONFIG = "companies.yaml"
_MATCHING_CONFIG = "matching.yaml"
_USER_PROFILE = "profile.md"
# the files that are optional: the application has its own
_USER_FILES = (_CONFIG, _COMPANIES_CONFIG, _MATCHING_CONFIG)


logger = logging.getLogger(__name__)


def _user_dir(cli_user_config_path: str | None) -> Path:
    return user_path.config_dir(cli_user_config_path)


def read_default(name: str) -> Any:
    """A file embedded in the application."""
    return read_yaml(files("jobfinder.defaults").joinpath(name).read_bytes())


def _read_user(name: str, cli_user_config_path: str | None) -> Any | None:
    """A file of the user's config directory; None if absent or empty."""
    path = _user_dir(cli_user_config_path) / name
    try:
        data = read_yaml(path.read_bytes())
    except FileNotFoundError:
        return None
    if data is not None and not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a YAML mapping at the top level")
    return data


def warn_if_not_initialized(cli_user_config_path: str | None = None) -> None:
    """One warning naming the user files that are missing: the defaults are used."""
    where = _user_dir(cli_user_config_path)
    missing = [n for n in _USER_FILES if not (where / n).is_file()]
    if missing:
        logger.warning(
            "using the default config: %s missing in %s (run `jobfinder init`)",
            ", ".join(missing),
            where,
        )


def user_matching_config_path(cli_user_config_path: str | None) -> Path:
    return _user_dir(cli_user_config_path) / _MATCHING_CONFIG


def user_profile_path(cli_user_config_path: str | None = None) -> Path:
    return _user_dir(cli_user_config_path) / _USER_PROFILE


class _StrictConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _AtsConfig(_StrictConfig):
    name: str
    endpoint: str


class SearchConfig(_StrictConfig):
    locations: list[str] = Field(min_length=1)
    title_keywords: list[str] = Field(min_length=1)
    exclude_keywords: list[str] = Field(default_factory=list)


class _RetryConfig(_StrictConfig):
    number: int = Field(ge=0)
    backoff_factor: float = Field(ge=0)
    respect_retry_after_header: bool
    status_forcelist: list[int]


class HttpConfig(_StrictConfig):
    timeout_s: float = Field(gt=0)
    # outage-like failures in a row after which the rest of an ATS is skipped
    ats_max_failures: int = Field(default=3, gt=0)
    max_async_requests: int = Field(default=5, gt=0)
    retry: _RetryConfig


class StorageConfig(_StrictConfig):
    storage_type: Literal["sqlite"] = Field(alias="type")


class LLMClientConfig(_StrictConfig):
    provider: Literal["openrouter"]
    model: str
    api_key_name: str | None = None
    url: str | None = None


class LLMServiceConfig(_StrictConfig):
    max_async_requests: int = Field(default=5, gt=0)


class LLMConfig(_StrictConfig):
    client: LLMClientConfig
    service: LLMServiceConfig


class Config(_StrictConfig):
    ats: list[_AtsConfig]
    http: HttpConfig
    search: SearchConfig
    storage: StorageConfig
    llm: LLMConfig


@contextmanager
def _readable_errors(cli_user_config_path: str | None) -> Iterator[None]:
    """Reports what is wrong in the config files as a ConfigError naming their dir."""
    where = _user_dir(cli_user_config_path)
    try:
        yield
    except ValidationError as exc:
        message = f"Invalid configuration in {where}:\n{validation_message(exc)}"
        raise ConfigError(message) from exc
    except yaml.YAMLError as exc:
        message = f"A configuration file in {where} is not valid YAML:\n{exc}"
        raise ConfigError(message) from exc
    except UnicodeDecodeError as exc:
        message = f"A configuration file in {where} cannot be read: {exc}"
        raise ConfigError(message) from exc


def load_config(cli_user_config_path: str | None) -> Config:
    with _readable_errors(cli_user_config_path):
        return _load_config(cli_user_config_path)


def _load_config(cli_user_config_path: str | None) -> Config:
    default_config = read_default(_CONFIG)
    user_config = _read_user(_CONFIG, cli_user_config_path)
    return Config.model_validate(deep_merge(default_config, user_config or {}))


class _CompanyConfig(_StrictConfig):
    name: str
    slug: str
    tags: list[str] = Field(default_factory=list)  # optional sectors, e.g. fintech


_AtsName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CompaniesConfig(_StrictConfig):
    ats: dict[_AtsName, list[_CompanyConfig]]

    @classmethod
    def concat(cls, c1: Self, c2: Self) -> Self:
        """Concatenates two CompaniesConfig
        Priority to c2.
        """
        ats: dict[str, list[_CompanyConfig]] = {}
        for name in c1.ats | c2.ats:
            by_slug = {c.slug: c for c in c1.ats.get(name, [])} | {
                c.slug: c for c in c2.ats.get(name, [])
            }
            ats[name] = list(by_slug.values())
        return cls(ats=ats)


def load_companies_config(cli_user_config_path: str | None) -> CompaniesConfig:
    with _readable_errors(cli_user_config_path):
        return _load_companies_config(cli_user_config_path)


def _load_companies_config(cli_user_config_path: str | None) -> CompaniesConfig:
    default = CompaniesConfig.model_validate(read_default(_COMPANIES_CONFIG))
    user_config = _read_user(_COMPANIES_CONFIG, cli_user_config_path)
    user = CompaniesConfig.model_validate(user_config or {"ats": {}})
    return CompaniesConfig.concat(default, user)

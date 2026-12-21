"""The models of config.yaml and companies.yaml.

`build_*` merge the built-in file with overrides given as a mapping and validate
the result (pydantic's ValidationError); `load_*` read the overrides from the
user's file and raise a ConfigError naming it.
"""

import logging
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from jobfinder.dict_merge import deep_merge
from jobfinder.errors import readable_errors
from jobfinder.file_io import read_default
from jobfinder.user_files import COMPANIES_FILE, CONFIG_FILE, UserFiles

logger = logging.getLogger(__name__)


class _StrictConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _AtsConfig(_StrictConfig):
    name: str
    endpoint: str
    detail_endpoint: str | None = None


class SearchConfig(_StrictConfig):
    locations: list[str] = Field(min_length=1)
    title_keywords: list[str] = Field(min_length=1)
    exclude_keywords: list[str] = Field(default_factory=list)
    # English names of countries: the ATS that can filter by country (SmartRecruiters,
    # Eightfold, Workday) are asked these only, one request per country. Empty: all.
    countries: list[str] = Field(default_factory=list)

    @field_validator("countries")
    @classmethod
    def _known_countries(cls, names: list[str]) -> list[str]:
        from jobfinder.countries import resolve_countries  # pycountry is slow

        resolve_countries(names)  # a ValueError names the unknown ones
        return names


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
    provider: Literal["openrouter", "ollama"]
    model: str
    api_key_name: str | None = None
    url: str | None = None


class LLMServiceConfig(_StrictConfig):
    max_async_requests: int = Field(default=5, gt=0)


class LLMConfig(_StrictConfig):
    client: LLMClientConfig
    service: LLMServiceConfig


# the sections a CV can have; `cv.sections` chooses some and their order
CvSection = Literal[
    "summary",
    "experience",
    "projects",
    "skills",
    "education",
    "certifications",
    "languages",
    "interests",
]


class CvConfig(_StrictConfig):
    """The format of the CVs the agent writes (`write_cv` of the MCP server)."""

    max_pages: int = Field(gt=0)
    sections: list[CvSection] = Field(min_length=1)  # in the order of the PDF
    language: Literal["en", "fr"]  # of the titles and the dates
    output_dir: Path | None = None  # where the PDF goes; None: the Downloads

    @field_validator("sections")
    @classmethod
    def _each_section_once(cls, sections: list[CvSection]) -> list[CvSection]:
        if twice := sorted({s for s in sections if sections.count(s) > 1}):
            raise ValueError(f"listed more than once: {', '.join(twice)}")
        return sections


class Config(_StrictConfig):
    ats: list[_AtsConfig]
    http: HttpConfig
    # what to look for is the user's to say: no default, only `search` needs it
    search: SearchConfig | None = None
    storage: StorageConfig
    llm: LLMConfig
    cv: CvConfig


def build_config(overrides: dict[str, Any] | None = None) -> Config:
    """The built-in config, overridden key by key by `overrides`."""
    return Config.model_validate(deep_merge(read_default(CONFIG_FILE), overrides or {}))


def load_config(user_files: UserFiles) -> Config:
    """The built-in config, overridden by the user's config.yaml if it exists."""
    with readable_errors(user_files.config_path):
        return build_config(user_files.read_config())


class _CompanyConfig(_StrictConfig):
    name: str
    slug: str
    tags: list[str] = Field(default_factory=list)  # optional sectors, e.g. fintech
    domain: str | None = None
    dc: str | None = None
    site: str | None = None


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


def build_companies_config(
    overrides: dict[str, Any] | None = None,
) -> CompaniesConfig:
    """The built-in companies, plus those of `overrides` (same slug: replaced)."""
    default = CompaniesConfig.model_validate(read_default(COMPANIES_FILE))
    user = CompaniesConfig.model_validate(overrides or {"ats": {}})
    return CompaniesConfig.concat(default, user)


def load_companies_config(user_files: UserFiles) -> CompaniesConfig:
    """The built-in companies, plus those of the user's companies.yaml."""
    with readable_errors(user_files.companies_path):
        return build_companies_config(user_files.read_companies())

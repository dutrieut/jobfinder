import logging
from collections.abc import Callable
from pathlib import Path

from jobfinder.config import Config, LLMClientConfig
from jobfinder.scoring.errors import ScorerSetupError
from jobfinder.scoring.providers.base import ApiKeyError, LLMClient
from jobfinder.scoring.providers.openai_compatible import OpenRouter
from jobfinder.scoring.rubric import (
    InvalidRubricError,
    Rubric,
    load_rubric,
)
from jobfinder.scoring.service import ScoreService
from jobfinder.storage import StoreClient

logger = logging.getLogger(__name__)

_INIT_HINT = "run `jobfinder init` to write the templates"


def _build_openrouter(config: LLMClientConfig) -> LLMClient:
    return OpenRouter(
        model=config.model, url=config.url, api_key_name=config.api_key_name
    )


_BUILDERS: dict[str, Callable[[LLMClientConfig], LLMClient]] = {
    "openrouter": _build_openrouter,
}


def build_client(config: LLMClientConfig) -> LLMClient:
    try:
        builder = _BUILDERS[config.provider]
    except KeyError:
        supported = ", ".join(sorted(_BUILDERS))
        raise ValueError(
            f"Unsupported llm provider {config.provider!r} (supported: {supported})"
        ) from None
    return builder(config)


def _load_rubric(path: Path, problems: list[str]) -> Rubric | None:
    try:
        return load_rubric(path)
    except InvalidRubricError as exc:
        problems.append(f"invalid rubric {path}:\n{exc}")
    return None


def _load_profile(path: Path, problems: list[str]) -> str | None:
    try:
        profile = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        problems.append(f"profile not found: {path} ({_INIT_HINT})")
    except UnicodeDecodeError:
        problems.append(f"profile {path} is not UTF-8: re-save it as UTF-8")
    else:
        if not profile.strip():
            problems.append(f"profile {path} is empty")
            return None
        if "TODO" in profile:
            logger.warning(
                "%s still has TODO placeholders: fill in your profile before scoring",
                path,
            )
        return profile
    return None


def _build_client(config: LLMClientConfig, problems: list[str]) -> LLMClient | None:
    try:
        return build_client(config)
    except ApiKeyError as exc:
        problems.append(f"{exc} Export it, or change llm.client.api_key_name.")
    return None


def build_scorer(
    config: Config, store: StoreClient, rubric_path: Path, user_profile_path: Path
) -> ScoreService:
    """A scoring service for the configured LLM; the files and the key are read here.

    Raises ScorerSetupError, listing every problem found, so that they can all be
    fixed at once. It never exits nor prints: the caller decides how to report it.
    """
    problems: list[str] = []
    rubric = _load_rubric(rubric_path, problems)
    user_profile = _load_profile(user_profile_path, problems)
    client = _build_client(config.llm.client, problems)
    if problems:
        raise ScorerSetupError("\n".join(f"- {p}" for p in problems))
    assert rubric is not None and user_profile is not None and client is not None

    return ScoreService(
        config=config.llm.service,
        client=client,
        store=store,
        rubric=rubric,
        user_profile=user_profile,
    )

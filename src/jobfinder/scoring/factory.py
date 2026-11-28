import logging
from collections.abc import Callable

from jobfinder.config import Config, LLMClientConfig
from jobfinder.errors import JobfinderError
from jobfinder.scoring.errors import ScorerSetupError
from jobfinder.scoring.providers.base import LLMClient
from jobfinder.scoring.rubric import load_rubric
from jobfinder.scoring.service import ScoreService
from jobfinder.storage import StoreClient
from jobfinder.user_files import UserFiles

logger = logging.getLogger(__name__)


def _build_openrouter(config: LLMClientConfig) -> LLMClient:
    # imported here: the OpenAI SDK is slow to load, and every command imports
    # this module while only the scoring needs the SDK
    from jobfinder.scoring.providers.openai_compatible import OpenRouter

    return OpenRouter(
        model=config.model, url=config.url, api_key_name=config.api_key_name
    )


def _build_ollama(config: LLMClientConfig) -> LLMClient:
    from jobfinder.scoring.providers.openai_compatible import Ollama

    return Ollama(model=config.model, url=config.url, api_key_name=config.api_key_name)


_BUILDERS: dict[str, Callable[[LLMClientConfig], LLMClient]] = {
    "openrouter": _build_openrouter,
    "ollama": _build_ollama,
}


def build_client(config: LLMClientConfig) -> LLMClient:
    try:
        builder = _BUILDERS[config.provider]
    except KeyError:
        supported = ", ".join(sorted(_BUILDERS))
        raise ScorerSetupError(
            f"unsupported llm provider {config.provider!r} (supported: {supported})"
        ) from None
    return builder(config)


def _collect[T](problems: list[str], load: Callable[[], T]) -> T | None:
    """What `load` returns; None if it raised an error the user can fix, whose
    message is then added to `problems`."""
    try:
        return load()
    except JobfinderError as exc:
        problems.append(str(exc))
    return None


def build_scorer(
    config: Config, store: StoreClient, user_files: UserFiles
) -> ScoreService:
    """A scoring service for the configured LLM; the files and the key are read here.

    Raises ScorerSetupError, listing every problem found, so that they can all be
    fixed at once. It never exits nor prints: the caller decides how to report it.
    """
    problems: list[str] = []
    rubric = _collect(problems, lambda: load_rubric(user_files))
    user_profile = _collect(problems, user_files.read_profile)
    client = _collect(problems, lambda: build_client(config.llm.client))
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

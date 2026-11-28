import asyncio
from types import SimpleNamespace

import pytest

from jobfinder import LLMClientConfig
from jobfinder.scoring import ScorerSetupError, build_client
from jobfinder.scoring.llm_answer import LLMAnswer
from jobfinder.scoring.message_builder import _LLMMessage
from jobfinder.scoring.providers.base import Response
from jobfinder.scoring.providers.errors import ApiKeyError
from jobfinder.scoring.providers.openai_compatible import (
    Ollama,
    OpenAiCompatible,
    OpenRouter,
)


class FakeCompletions:
    def __init__(self, model: str, content: str | None):
        self.model = model
        self.content = content
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=self.content)
        return SimpleNamespace(
            model=self.model, choices=[SimpleNamespace(message=message)]
        )


@pytest.fixture
def api_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "secret")


@pytest.fixture
def completions(monkeypatch, api_key) -> FakeCompletions:
    """Replace the OpenAI client of OpenRouter with a fake."""
    fake = FakeCompletions(model="some/model", content='{"answer": 1}')
    client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    monkeypatch.setattr(OpenRouter, "_client", property(lambda self: client))
    return fake


@pytest.fixture
def message() -> _LLMMessage:
    return _LLMMessage(system="system prompt", user="user prompt")


def send(client: OpenRouter, message: _LLMMessage) -> Response:
    return asyncio.run(client.send_message(message))


# ---------------------------------------------------------------------
# OpenRouter client
# ---------------------------------------------------------------------


def test_missing_api_key_raises_api_key_error(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    with pytest.raises(ApiKeyError, match="OPENROUTER_API_KEY"):
        OpenRouter(model="some/model", url=None, api_key_name=None)


def test_custom_api_key_name_is_used(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("MY_KEY", "secret")

    client = OpenRouter(model="some/model", url=None, api_key_name="MY_KEY")

    assert client.model == "some/model"


def test_custom_api_key_name_missing_raises_api_key_error(api_key, monkeypatch):
    monkeypatch.delenv("MY_KEY", raising=False)

    with pytest.raises(ApiKeyError, match="MY_KEY"):
        OpenRouter(model="some/model", url=None, api_key_name="MY_KEY")


def test_default_url_is_openrouter(api_key):
    client = OpenRouter(model="some/model", url=None, api_key_name=None)

    assert client._url == "https://openrouter.ai/api/v1"


def test_custom_url_overrides_the_default(api_key):
    client = OpenRouter(
        model="some/model", url="http://localhost:1234", api_key_name=None
    )

    assert client._url == "http://localhost:1234"


def test_openai_client_uses_the_configured_url_and_api_key(api_key):
    client = OpenRouter(
        model="some/model", url="http://localhost:1234", api_key_name=None
    )

    openai_client = client._client

    assert str(openai_client.base_url).startswith("http://localhost:1234")
    assert openai_client.api_key == "secret"


def test_send_message_returns_the_text_and_the_model(completions, message):
    client = OpenRouter(model="some/model", url=None, api_key_name=None)

    response = send(client, message)

    assert response == Response(model="some/model", text='{"answer": 1}')


def test_send_message_reports_the_model_picked_by_a_router(completions, message):
    completions.model = "provider/actual-model"
    client = OpenRouter(model="openrouter/auto", url=None, api_key_name=None)

    assert send(client, message).model == "provider/actual-model"


def test_send_message_returns_empty_text_when_content_is_missing(completions, message):
    completions.content = None
    client = OpenRouter(model="some/model", url=None, api_key_name=None)

    assert send(client, message).text == ""


def test_send_message_sends_a_cacheable_system_prompt_and_the_user_prompt(
    completions, message
):
    client = OpenRouter(model="some/model", url=None, api_key_name=None)

    send(client, message)

    [call] = completions.calls
    system, user = call["messages"]
    assert call["model"] == "some/model"
    assert system["role"] == "system"
    assert system["content"] == [
        {
            "type": "text",
            "text": "system prompt",
            "cache_control": {"type": "ephemeral"},
        }
    ]
    assert user == {"role": "user", "content": "user prompt"}


# ---------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------


def test_build_client_returns_an_openrouter_client(api_key):
    config = LLMClientConfig(provider="openrouter", model="some/model")

    client = build_client(config)

    assert isinstance(client, OpenRouter)
    assert client.model == "some/model"


def test_build_client_forwards_url_and_api_key_name(monkeypatch):
    monkeypatch.setenv("MY_KEY", "secret")
    config = LLMClientConfig(
        provider="openrouter",
        model="some/model",
        url="http://localhost:1234",
        api_key_name="MY_KEY",
    )

    client = build_client(config)

    assert client._url == "http://localhost:1234"
    assert client._api_key_name == "MY_KEY"


def test_build_client_rejects_unsupported_provider():
    # model_construct skips the validation of the provider Literal
    config = LLMClientConfig.model_construct(provider="unknown", model="some/model")

    with pytest.raises(ScorerSetupError, match="unsupported llm provider 'unknown'"):
        build_client(config)


def test_openai_client_is_created_once_and_reused(api_key):
    client = OpenRouter(model="some/model", url=None, api_key_name=None)

    assert client._client is client._client


# ---------------------------------------------------------------------
# A server that needs no key
# ---------------------------------------------------------------------


class Keyless(OpenAiCompatible):
    DEFAULT_URL = "http://localhost:1234/v1"
    DEFAULT_API_KEY_NAME = None


def test_a_server_without_key_needs_no_environment_variable(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    client = Keyless(model="some-model", url=None, api_key_name=None)

    # the OpenAI client refuses to be built without a key
    assert client._client.api_key == "unused"


def test_a_key_named_in_the_config_is_still_required(monkeypatch):
    monkeypatch.delenv("MY_KEY", raising=False)

    with pytest.raises(ApiKeyError, match="MY_KEY"):
        Keyless(model="some-model", url=None, api_key_name="MY_KEY")


def test_a_key_named_in_the_config_is_sent(monkeypatch):
    monkeypatch.setenv("MY_KEY", "secret")

    client = Keyless(model="some-model", url=None, api_key_name="MY_KEY")

    assert client._client.api_key == "secret"


def test_only_openrouter_gets_the_cache_marker(monkeypatch, message):
    fake = FakeCompletions(model="some-model", content="{}")
    client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    monkeypatch.setattr(Keyless, "_client", property(lambda self: client))

    asyncio.run(Keyless("some-model", None, None).send_message(message))

    [call] = fake.calls
    assert call["messages"][0] == {"role": "system", "content": "system prompt"}


# ---------------------------------------------------------------------
# Ollama
# ---------------------------------------------------------------------


@pytest.fixture
def ollama_completions(monkeypatch) -> FakeCompletions:
    fake = FakeCompletions(model="qwen3:8b", content="{}")
    client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    monkeypatch.setattr(Ollama, "_client", property(lambda self: client))
    return fake


def test_ollama_runs_on_this_machine_without_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    client = Ollama(model="qwen3:8b", url=None)

    assert client._url == "http://localhost:11434/v1"
    assert client._api_key_name is None


def test_ollama_constrains_the_answer_to_the_schema(ollama_completions, message):
    asyncio.run(Ollama("qwen3:8b", None).send_message(message))

    [call] = ollama_completions.calls
    assert call["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "llm_answer", "schema": LLMAnswer.model_json_schema()},
    }
    assert call["messages"][0] == {"role": "system", "content": "system prompt"}


def test_openrouter_does_not_constrain_the_answer(completions, message):
    # not every model of OpenRouter supports it
    send(OpenRouter(model="some/model", url=None, api_key_name=None), message)

    [call] = completions.calls
    assert "response_format" not in call


def test_build_client_returns_an_ollama_client(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    config = LLMClientConfig(
        provider="ollama", model="qwen3:8b", url="http://gpu-box:11434/v1"
    )

    client = build_client(config)

    assert isinstance(client, Ollama)
    assert client.model == "qwen3:8b"
    assert client._url == "http://gpu-box:11434/v1"


def test_ollama_ignores_an_api_key_name(monkeypatch):
    monkeypatch.delenv("MY_KEY", raising=False)
    config = LLMClientConfig(provider="ollama", model="qwen3:8b", api_key_name="MY_KEY")

    client = build_client(config)

    assert client._api_key_name is None

import os
from functools import cached_property
from typing import Any, cast

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from jobfinder.scoring.llm_answer import LLMAnswer
from jobfinder.scoring.message_builder import _LLMMessage
from jobfinder.scoring.providers.base import Response
from jobfinder.scoring.providers.errors import ApiKeyError

# what the OpenAI client sends when the server asks for no key: it requires one
_NO_KEY = "unused"


class OpenAiCompatible:
    DEFAULT_URL: str
    # None: the server needs no key, unless the configuration names one
    DEFAULT_API_KEY_NAME: str | None

    def __init__(self, model: str, url: str | None, api_key_name: str | None = None):
        self._model = model
        self._url = url or self.DEFAULT_URL
        self._api_key_name = api_key_name or self.DEFAULT_API_KEY_NAME
        if self._api_key_name is not None and os.getenv(self._api_key_name) is None:
            raise ApiKeyError(self._api_key_name)

    @cached_property
    def _client(self) -> AsyncOpenAI:
        if self._api_key_name is None:
            api_key = _NO_KEY
        else:
            api_key = os.environ[self._api_key_name]
        return AsyncOpenAI(base_url=self._url, api_key=api_key)

    @property
    def model(self) -> str:
        return self._model

    def _system_content(self, system: str) -> object:
        return system

    def _options(self) -> dict[str, Any]:
        """What the request adds to the model and the messages."""
        return {}

    async def send_message(self, message: _LLMMessage) -> Response:
        model = self._model
        messages: list[dict[str, object]] = [
            {"role": "system", "content": self._system_content(message.system)},
            {"role": "user", "content": message.user},
        ]
        r = await self._client.chat.completions.create(
            model=model,
            messages=cast(list[ChatCompletionMessageParam], messages),
            **self._options(),
        )
        if r.model != self._model:
            # occures when self._model is a router
            model = r.model

        text = r.choices[0].message.content or ""
        return Response(model, text)


class OpenRouter(OpenAiCompatible):
    DEFAULT_URL = "https://openrouter.ai/api/v1"
    DEFAULT_API_KEY_NAME = "OPENROUTER_API_KEY"

    def _system_content(self, system: str) -> object:
        # the system prompt (rubric + profile) is the same for every job: cached.
        # cache_control is not in the OpenAI types: OpenRouter reads it from the part
        return [
            {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
        ]


class Ollama(OpenAiCompatible):
    """A model served by Ollama, on this machine by default."""

    DEFAULT_URL = "http://localhost:11434/v1"
    DEFAULT_API_KEY_NAME = None

    def _options(self) -> dict[str, Any]:
        # Ollama makes the model write JSON valid against the schema: small local
        # models often break it otherwise, and the job would stay unscored
        return {
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "llm_answer",
                    "schema": LLMAnswer.model_json_schema(),
                },
            }
        }

import os
from functools import cached_property
from typing import cast

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from jobfinder.scoring.message_builder import _LLMMessage
from jobfinder.scoring.providers.base import Response
from jobfinder.scoring.providers.errors import ApiKeyError


class OpenAiCompatible:
    DEFAULT_URL: str
    DEFAULT_API_KEY_NAME: str

    def __init__(self, model: str, url: str | None, api_key_name: str | None):
        self._model = model
        self._url = url or self.DEFAULT_URL
        self._api_key_name = api_key_name or self.DEFAULT_API_KEY_NAME
        if os.getenv(self._api_key_name) is None:
            raise ApiKeyError(self._api_key_name)

    @cached_property
    def _client(self) -> AsyncOpenAI:
        return AsyncOpenAI(base_url=self._url, api_key=os.environ[self._api_key_name])

    @property
    def model(self) -> str:
        return self._model

    async def send_message(self, message: _LLMMessage) -> Response:
        model = self._model
        # cache_control is not in the OpenAI types: OpenRouter reads it from the part
        messages: list[dict[str, object]] = [
            {
                "role": "system",
                "content": [
                    {
                        "type": "text",
                        "text": message.system,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
            },
            {"role": "user", "content": message.user},
        ]
        r = await self._client.chat.completions.create(
            model=model, messages=cast(list[ChatCompletionMessageParam], messages)
        )
        if r.model != self._model:
            # occures when self._model is a router
            model = r.model

        text = r.choices[0].message.content or ""
        return Response(model, text)


class OpenRouter(OpenAiCompatible):
    DEFAULT_URL = "https://openrouter.ai/api/v1"
    DEFAULT_API_KEY_NAME = "OPENROUTER_API_KEY"

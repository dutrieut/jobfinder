from dataclasses import dataclass
from typing import Protocol

from jobfinder.scoring.message_builder import _LLMMessage


@dataclass
class Response:
    model: str
    text: str


class LLMClient(Protocol):
    @property
    def model(self) -> str:
        """The LLM model used"""
        ...

    async def send_message(self, message: _LLMMessage) -> Response:
        """Send message to the LLM and return its response."""
        ...

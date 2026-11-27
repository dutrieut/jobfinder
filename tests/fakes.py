"""Fakes shared by several test modules."""

import json

from jobfinder.scoring.providers.base import Response

CRITERIA = [
    "role_fit",
    "skills_match",
    "seniority_fit",
    "work_conditions",
    "compensation",
]
KNOCKOUTS = ["deal_breaker", "hard_requirement_unmet"]


def answer(scores=None, triggered=()) -> dict:
    """An answer to the rubric; every criterion defaults to the top score 3."""
    scores = scores or {}
    return {
        "criteria": {
            name: {"justification": "because", "score": scores.get(name, 3)}
            for name in CRITERIA
        },
        "knockouts": {
            name: {"justification": "why", "triggered": name in triggered}
            for name in KNOCKOUTS
        },
    }


def answer_text(scores=None, triggered=()) -> str:
    """JSON answer of the LLM; every criterion defaults to the top score 3."""
    return json.dumps(answer(scores, triggered))


class FakeClient:
    """LLM client answering with a fixed text and recording the messages."""

    def __init__(self, text: str | None = None, model: str = "fake/model"):
        self.model = model
        self.text = text if text is not None else answer_text()
        self.used_model = model
        self.messages = []
        self.error: Exception | None = None

    async def send_message(self, message):
        self.messages.append(message)
        if self.error is not None:
            raise self.error
        return Response(model=self.used_model, text=self.text)

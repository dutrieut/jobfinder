"""Fakes shared by several test modules."""

import asyncio
import json
from collections.abc import Callable, Collection
from typing import Any

import httpx

from jobfinder.adapters.base import Adapter, FetchContext, Keep
from jobfinder.models import Job, Target
from jobfinder.scoring.providers.base import Response
from jobfinder.search.filter import SearchFilter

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


def cv_source() -> dict:
    """The user's CV (the content of cv.yaml): every section filled, the dated
    entries out of order."""
    return {
        "header": {
            "name": "Alex Martin",
            "email": "alex.martin@example.com",
            "location": "75011 Paris",
            "links": ["github.com/alexmartin"],
        },
        "title": "Backend engineer",
        "summary": "Backend engineer with 5 years of experience.",
        "experience": [
            {
                "id": "tailspin",
                "organization": "Tailspin Toys",
                "location": "Lyon",
                "start": "2020-04",
                "end": "2020-09",
                "title": "Software engineering intern",
                "bullets": ["Wrote the stock service.", "Cut the build time."],
                "stack": ["Python", "FastAPI"],
            },
            {
                "id": "northwind",
                "organization": "Northwind Consulting",
                "location": "Paris",
                "start": "2020-10",
                "missions": [
                    {
                        "id": "fabrikam",
                        "organization": "Fabrikam Insurance",
                        "start": "2020-10",
                        "end": "2022-02",
                        "title": "Data engineer",
                        "bullets": ["Built the daily pricing pipeline."],
                    },
                    {
                        "id": "contoso",
                        "organization": "Contoso Bank",
                        "start": "2022-03",
                        "title": "Backend engineer",
                        "context": "The payment platform, a team of 6.",
                        "bullets": ["Split the monolith into 4 Go services."],
                        "stack": ["Go", "Kubernetes", "Kafka"],
                    },
                ],
            },
        ],
        "projects": [
            {
                "id": "taskrunner",
                "name": "taskrunner",
                "url": "github.com/alexmartin/taskrunner",
                "start": "2024-01",
                "context": "Runs the tasks of a project in parallel.",
                "stack": ["Go"],
            }
        ],
        "skills": [
            {"category": "Languages", "items": ["Python", "Go", "SQL"]},
            {"category": "Cloud and DevOps", "items": ["Kubernetes", "Docker"]},
        ],
        "education": [
            {
                "id": "prep",
                "degree": "Preparatory classes",
                "school": "Example High School",
                "date": "2017-06",
            },
            {
                "id": "engineer",
                "degree": "Engineering degree",
                "school": "Example School",
                "location": "Lyon",
                "date": "2020-09",
                "details": ["Major in distributed systems."],
            },
        ],
        "certifications": [
            {"id": "ckad", "name": "CKAD", "issuer": "CNCF", "date": "2023-05"}
        ],
        "languages": [
            {"language": "French", "level": "Native"},
            {"language": "English", "level": "Fluent", "detail": "TOEIC 950/990"},
        ],
        "interests": ["Climbing", "Cycling"],
    }


def cv_document() -> dict:
    """What an agent sends to write a CV: every section filled, the dated
    entries out of order."""
    return {
        "header": {
            "name": "Alex Martin",
            "title": "Backend engineer",
            "email": "alex.martin@example.com",
            "location": "75011 Paris",
            "links": ["github.com/alexmartin"],
        },
        "summary": "Backend engineer with 5 years of experience.",
        "experience": [
            {
                "organization": "Tailspin Toys",
                "location": "Lyon",
                "start": "2020-04",
                "end": "2020-09",
                "title": "Software engineering intern",
                "bullets": ["Wrote the stock service."],
                "stack": ["Python", "FastAPI"],
            },
            {
                "organization": "Northwind Consulting",
                "location": "Paris",
                "start": "2020-10",
                "missions": [
                    {
                        "organization": "Fabrikam Insurance",
                        "start": "2020-10",
                        "end": "2022-02",
                        "title": "Data engineer",
                        "bullets": ["Built the daily pricing pipeline."],
                    },
                    {
                        "organization": "Contoso Bank",
                        "start": "2022-03",
                        "title": "Backend engineer",
                        "context": "The payment platform, a team of 6.",
                        "bullets": ["Split the monolith into 4 Go services."],
                        "stack": ["Go", "Kubernetes"],
                    },
                ],
            },
        ],
        "projects": [
            {
                "name": "taskrunner",
                "url": "github.com/alexmartin/taskrunner",
                "start": "2024-01",
                "context": "Runs the tasks of a project in parallel.",
                "stack": ["Go"],
            }
        ],
        "skills": [
            {"category": "Languages", "items": ["Python", "Go"]},
            {"category": "Cloud and DevOps", "items": ["Kubernetes", "Docker"]},
        ],
        "education": [
            {
                "degree": "Preparatory classes",
                "school": "Example High School",
                "date": "2017-06",
            },
            {
                "degree": "Engineering degree",
                "school": "Example School",
                "location": "Lyon",
                "date": "2020-09",
                "details": ["Major in distributed systems."],
            },
        ],
        "certifications": [{"name": "CKAD", "issuer": "CNCF", "date": "2023-05"}],
        "languages": [
            {"language": "French", "level": "Native"},
            {"language": "English", "level": "Fluent", "detail": "TOEIC 950/990"},
        ],
        "interests": ["Climbing"],
    }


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


class FakeAts:
    """An ATS server for an adapter's `fetch`: `handler` gets each request and
    returns the JSON to answer (or a whole `httpx.Response`); the requests are kept."""

    def __init__(self, handler: Callable[[httpx.Request], Any]):
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.handler(request)
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json=answer)

    def fetch(
        self,
        adapter: Adapter,
        target: Target,
        keep: Keep = lambda job: True,
        known: Collection[str] = (),
        search: SearchFilter | None = None,
    ) -> list[Job]:
        """`search` filters the titles, as the search does: none means no keyword."""
        prefilter_title = (search or SearchFilter()).prefilter_title

        async def run() -> list[Job]:
            transport = httpx.MockTransport(self._answer)
            async with httpx.AsyncClient(transport=transport) as session:
                ctx = FetchContext(
                    session, target, keep, prefilter_title, known, timeout_s=5
                )
                return await adapter.fetch(ctx)

        return asyncio.run(run())

    def urls(self, method: str | None = None) -> list[str]:
        """The URLs requested, query included, in the order they arrived."""
        return [str(r.url) for r in self.requests if method in (None, r.method)]

"""From an answer to the rubric to a stored score, whoever answered: the LLM of
`ScoreService` or an agent through the MCP server. The 0-100 value is always
computed here, from the rubric weights, never by whoever answered."""

import hashlib
import logging
from typing import Any, Self

from pydantic import BaseModel

from jobfinder.models import Job
from jobfinder.scoring.llm_answer import LLMAnswer
from jobfinder.scoring.rubric import Rubric
from jobfinder.storage import StoreClient

logger = logging.getLogger(__name__)

# the `model_requested` of a score an agent gave: it stays current whatever the
# configured model, so `jobfinder score` does not pay to redo it
AGENT_MODEL = "agent"


class MetaConfig(BaseModel):
    model_requested: str
    prompt_version: int
    service_hash: str
    offer_hash: str


class Meta(BaseModel):
    config: MetaConfig
    model_used: str | None

    @classmethod
    def create(
        cls, model: str, prompt_version: int, service_hash: str, offer_hash: str
    ) -> Self:
        config = MetaConfig(
            model_requested=model,
            prompt_version=prompt_version,
            service_hash=service_hash,
            offer_hash=offer_hash,
        )
        return cls(
            config=config,
            model_used=None,
        )


class JobScore(LLMAnswer):
    value: float | None
    meta: Meta


class ScoreRecorder:
    """Scores the answers to a rubric for one profile and stores them."""

    def __init__(self, store: StoreClient, rubric: Rubric, user_profile: str):
        self._store = store
        self._rubric = rubric
        self._hash = self._service_hash(user_profile=user_profile)

    def _service_hash(self, user_profile: str) -> str:
        user_hash = hashlib.sha256(user_profile.encode("utf-8")).hexdigest()
        combined = f"{user_hash}:{self._rubric.content_hash()}"
        return hashlib.sha256(combined.encode("utf-8")).hexdigest()

    def new_meta(self, job: Job, model: str) -> Meta:
        return Meta.create(
            model=model,
            prompt_version=self._rubric.version,
            service_hash=self._hash,
            offer_hash=job.content_hash(),
        )

    @staticmethod
    def is_current(score: dict[str, Any] | None, config: MetaConfig) -> bool:
        """True when the stored score was produced with exactly this configuration,
        the model aside for a score an agent gave."""
        if score is None:
            return False
        try:
            stored = MetaConfig.model_validate(score["meta"]["config"])
        except (KeyError, TypeError, ValueError):  # ValidationError is a ValueError
            return False  # unreadable or old-format score: compute it again
        if stored.model_requested == AGENT_MODEL:
            stored = stored.model_copy(
                update={"model_requested": config.model_requested}
            )
        return stored == config

    def compute_score(self, uid: str, answer: LLMAnswer) -> float | None:
        triggered = False
        for knockout_id in type(answer.knockouts).model_fields:
            knockout_result = getattr(answer.knockouts, knockout_id)
            if not knockout_result.triggered:
                continue
            triggered = True
            logger.info(
                "%s : %s triggered (%s)",
                uid,
                knockout_id,
                knockout_result.justification,
            )
        if triggered:
            return None

        criteria = answer.criteria
        scored_criteria = [
            (result.score, self._rubric.weights[criterion_id])
            for criterion_id in type(criteria).model_fields
            if (result := getattr(criteria, criterion_id)).score is not None
        ]
        total_weight = sum(w for _, w in scored_criteria)
        if total_weight <= 0:
            return None
        return (
            100
            * sum(score * w for score, w in scored_criteria)
            / (self._rubric.max_level * total_weight)
        )

    async def record(self, job: Job, answer: LLMAnswer, meta: Meta) -> float | None:
        """Compute the score of `answer` and store it; returns its value.
        Raises ValueError if the value is out of 0-100, KeyError if the job is no
        longer stored."""
        value = self.compute_score(job.uid, answer)
        if value is not None and not 0 <= value <= 100:
            raise ValueError(f"score out of range ({value})")
        score = JobScore(value=value, meta=meta, **answer.model_dump())
        await self._store.put_score(
            job.uid,
            score.model_dump(mode="json", exclude={"value"}),
            value=score.value,
        )
        return value

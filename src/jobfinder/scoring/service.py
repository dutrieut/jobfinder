import asyncio
import hashlib
import logging
from typing import Any, Self

from pydantic import BaseModel

from jobfinder.config import LLMServiceConfig
from jobfinder.models import Job
from jobfinder.scoring.llm_answer import LLMAnswer, load_answer
from jobfinder.scoring.message_builder import message_builder
from jobfinder.scoring.providers import LLMClient
from jobfinder.scoring.rubric import Rubric
from jobfinder.scoring.runner import ProgressCallback
from jobfinder.storage import StoreClient

logger = logging.getLogger(__name__)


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


class ScoreService:
    def __init__(
        self,
        config: LLMServiceConfig,
        client: LLMClient,
        store: StoreClient,
        rubric: Rubric,
        user_profile: str,
    ):
        self._config = config
        self._client = client
        self._store = store
        self._rubric = rubric
        self._builder = message_builder(
            prompt_rubric=self._rubric.for_prompt(),
            user_profile=user_profile,
        )
        self._hash = self._service_hash(user_profile=user_profile)

    def _service_hash(self, user_profile: str) -> str:
        user_hash = hashlib.sha256(user_profile.encode("utf-8")).hexdigest()
        combined = f"{user_hash}:{self._rubric.content_hash()}"
        return hashlib.sha256(combined.encode("utf-8")).hexdigest()

    def _new_meta(self, job: Job) -> Meta:
        return Meta.create(
            model=self._client.model,
            prompt_version=self._rubric.version,
            service_hash=self._hash,
            offer_hash=job.content_hash(),
        )

    @staticmethod
    def _is_current(score: dict[str, Any] | None, config: MetaConfig) -> bool:
        """True when the stored score was produced with exactly this configuration."""
        if score is None:
            return False
        try:
            return MetaConfig.model_validate(score["meta"]["config"]) == config
        except (KeyError, TypeError, ValueError):  # ValidationError is a ValueError
            return False  # unreadable or old-format score: compute it again

    def _compute_score(self, uid: str, answer: LLMAnswer) -> float | None:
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

    async def _process(
        self,
        items: list[tuple[Job, Meta]],
        on_progress: ProgressCallback | None = None,
    ) -> int:
        """Score the given jobs; returns how many scores were stored.

        LLM calls run concurrently, bounded by the semaphore. Each score is stored
        as soon as it is computed, so an interruption keeps every score already
        paid for. A failure specific to one job is logged and leaves it unscored
        (retried by the next run); any other error aborts the run and cancels the
        LLM calls still pending.
        """
        if not items:
            return 0
        semaphore = asyncio.Semaphore(self._config.max_async_requests)

        async def process_one(job: Job, meta: Meta) -> bool:
            async with semaphore:  # bounds LLM calls only, not store writes
                try:
                    r = await self._client.send_message(self._builder.build_for(job))
                except Exception as exc:
                    logger.warning("%s : LLM failure (%s)", job.uid, exc)
                    return False
            meta.model_used = r.model
            try:
                answer = load_answer(r.text)
            except Exception as exc:
                logger.warning("%s : unusable LLM answer (%s)", job.uid, exc)
                return False
            value = self._compute_score(job.uid, answer)
            if value is not None and not 0 <= value <= 100:
                logger.warning("%s : score out of range (%s), ignored", job.uid, value)
                return False
            score = JobScore(value=value, meta=meta, **answer.model_dump())
            try:
                await self._store.put_score(
                    job.uid,
                    score.model_dump(mode="json", exclude={"value"}),
                    value=score.value,
                )
            except KeyError:
                logger.warning("%s : job deleted while scoring, score dropped", job.uid)
                return False
            logger.info("%s : scored at %s", job.uid, score.value)
            return True

        handled = 0

        async def tracked(job: Job, meta: Meta) -> bool:
            nonlocal handled
            try:
                return await process_one(job, meta)
            finally:  # scored or not, the job has been handled
                handled += 1
                if on_progress is not None:
                    on_progress(handled, len(items))

        tasks = [asyncio.create_task(tracked(job, meta)) for job, meta in items]
        try:
            return sum(await asyncio.gather(*tasks))
        finally:
            # On an unexpected error or Ctrl+C, stop spending LLM calls on the rest.
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def score(
        self, uid: str | None = None, on_progress: ProgressCallback | None = None
    ) -> None:
        entries = await self._store.list_jobs_with_scores(uid)
        if uid is not None and not entries:
            raise ValueError(f"Could not find any registered job as {uid}")

        if uid is None:  # expired jobs are scored only when asked for
            entries = [entry for entry in entries if not entry.expired_at]

        items: list[tuple[Job, Meta]] = []
        for entry in entries:
            meta = self._new_meta(entry.job)
            if not self._is_current(entry.score, meta.config):
                items.append((entry.job, meta))
        logger.info(
            "%d job(s) to score, %d already up to date",
            len(items),
            len(entries) - len(items),
        )

        if on_progress is not None:
            on_progress(0, len(items))
        scored = await self._process(items, on_progress)
        logger.info("Summary: %d scored, %d not scored", scored, len(items) - scored)

import asyncio
import logging
from dataclasses import dataclass

from jobfinder.config import LLMServiceConfig
from jobfinder.models import Job
from jobfinder.runner import ProgressCallback
from jobfinder.scoring.llm_answer import load_answer
from jobfinder.scoring.message_builder import message_builder
from jobfinder.scoring.providers import LLMClient
from jobfinder.scoring.recorder import Meta, ScoreRecorder
from jobfinder.scoring.rubric import Rubric
from jobfinder.storage import StoreClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ScoreReport:
    """What a scoring run did."""

    to_score: int  # jobs without a score, or whose score was out of date
    up_to_date: int  # jobs left alone: their score is current
    scored: int  # of `to_score`, those whose new score was stored

    @property
    def not_scored(self) -> int:
        """The ones that failed: each failure is logged, and the next run retries."""
        return self.to_score - self.scored

    def summary(self) -> str:
        return (
            f"{self.scored} scored, {self.not_scored} not scored,"
            f" {self.up_to_date} already up to date"
        )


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
        self._builder = message_builder(
            prompt_rubric=rubric.for_prompt(),
            user_profile=user_profile,
        )
        self._recorder = ScoreRecorder(store, rubric, user_profile)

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
            try:
                value = await self._recorder.record(job, answer, meta)
            except ValueError as exc:
                logger.warning("%s : %s, ignored", job.uid, exc)
                return False
            except KeyError:
                logger.warning("%s : job deleted while scoring, score dropped", job.uid)
                return False
            logger.info("%s : scored at %s", job.uid, value)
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
    ) -> ScoreReport:
        entries = await self._store.list_jobs_with_scores(uid)
        if uid is not None and not entries:
            raise ValueError(f"Could not find any registered job as {uid}")

        if uid is None:  # expired jobs are scored only when asked for
            entries = [entry for entry in entries if not entry.expired_at]

        items: list[tuple[Job, Meta]] = []
        for entry in entries:
            meta = self._recorder.new_meta(entry.job, self._client.model)
            if not self._recorder.is_current(entry.score, meta.config):
                items.append((entry.job, meta))
        logger.info(
            "%d job(s) to score, %d already up to date",
            len(items),
            len(entries) - len(items),
        )

        if on_progress is not None:
            on_progress(0, len(items))
        report = ScoreReport(
            to_score=len(items),
            up_to_date=len(entries) - len(items),
            scored=await self._process(items, on_progress),
        )
        logger.info("Summary: %s", report.summary())
        return report

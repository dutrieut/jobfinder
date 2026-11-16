"""Runs the scoring in the background, one run at a time.

Used by the terminal dashboard.
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from jobfinder.errors import JobfinderError

logger = logging.getLogger(__name__)

# called with (jobs handled, jobs to score) as the run advances
ProgressCallback = Callable[[int, int], None]


class Scorer(Protocol):
    async def score(
        self, uid: str | None = None, on_progress: ProgressCallback | None = None
    ) -> None: ...


class ScoringBusyError(Exception):
    """A scoring run is already in progress."""


@dataclass(frozen=True, slots=True)
class RunStatus:
    running: bool
    uid: str | None  # job of the current or last run, None for every job
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None  # why the last run failed, None if it did not
    done: int = 0  # jobs handled so far in the current or last run
    total: int | None = None  # jobs to score in it, None until known


class ScoringRunner:
    def __init__(self, scorer_factory: Callable[[], Scorer]) -> None:
        # The scorer is built for each run, so that an edited profile or rubric,
        # or a key set in the meantime, is taken into account.
        self._scorer_factory = scorer_factory
        self._task: asyncio.Task[None] | None = None
        self._uid: str | None = None
        self._started_at: datetime | None = None
        self._finished_at: datetime | None = None
        self._error: str | None = None
        self._done = 0
        self._total: int | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def status(self) -> RunStatus:
        return RunStatus(
            running=self.running,
            uid=self._uid,
            started_at=self._started_at,
            finished_at=self._finished_at,
            error=self._error,
            done=self._done,
            total=self._total,
        )

    def start(self, uid: str | None = None) -> RunStatus:
        """Starts a run in the background.

        Raises ScoringBusyError if a run is already in progress.
        """
        if self.running:
            raise ScoringBusyError
        self._uid = uid
        self._started_at = datetime.now(UTC)
        self._finished_at = None
        self._error = None
        self._done = 0
        self._total = None
        self._task = asyncio.create_task(self._run(uid))
        return self.status()

    def _on_progress(self, done: int, total: int) -> None:
        self._done, self._total = done, total

    async def _run(self, uid: str | None) -> None:
        try:
            await self._scorer_factory().score(uid, on_progress=self._on_progress)
        except asyncio.CancelledError:
            self._error = "cancelled"
            raise
        except JobfinderError as exc:  # the user can fix it: no traceback
            self._error = str(exc)
        except Exception as exc:
            logger.exception("scoring failed")
            self._error = f"{type(exc).__name__}: {exc}"
        finally:
            self._finished_at = datetime.now(UTC)

    async def cancel(self) -> None:
        """Stops the current run, if any."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

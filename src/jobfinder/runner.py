"""Runs one task at a time in the background, and keeps its outcome.

The terminal dashboard runs the scoring with it. A task is an async function
given a `ProgressCallback`: what it returns is kept in the status of the run.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from jobfinder.errors import JobfinderError

logger = logging.getLogger(__name__)

# called with (items handled, items to handle) as a task advances
ProgressCallback = Callable[[int, int], None]
# what a runner runs: given where to report its progress, returns its result
type Runnable[R] = Callable[[ProgressCallback], Awaitable[R]]


class RunnerBusyError(Exception):
    """A run is already in progress."""


@dataclass(frozen=True, slots=True)
class RunStatus[R]:
    running: bool
    label: str | None  # what the current or last run is about, as given to start
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None  # why the last run failed, None if it did not
    result: R | None = None  # what the last run returned, None unless it succeeded
    done: int = 0  # items handled so far in the current or last run
    total: int | None = None  # items to handle in it, None until known


class Runner[R]:
    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._label: str | None = None
        self._started_at: datetime | None = None
        self._finished_at: datetime | None = None
        self._error: str | None = None
        self._result: R | None = None
        self._done = 0
        self._total: int | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def status(self) -> RunStatus[R]:
        return RunStatus(
            running=self.running,
            label=self._label,
            started_at=self._started_at,
            finished_at=self._finished_at,
            error=self._error,
            result=self._result,
            done=self._done,
            total=self._total,
        )

    def start(self, task: Runnable[R], label: str | None = None) -> RunStatus[R]:
        """Starts `task` in the background.

        Raises RunnerBusyError if a run is already in progress.
        """
        if self.running:
            raise RunnerBusyError
        self._label = label
        self._started_at = datetime.now(UTC)
        self._finished_at = None
        self._error = None
        self._result = None
        self._done = 0
        self._total = None
        self._task = asyncio.create_task(self._run(task))
        return self.status()

    def _on_progress(self, done: int, total: int) -> None:
        self._done, self._total = done, total

    async def _run(self, task: Runnable[R]) -> None:
        try:
            self._result = await task(self._on_progress)
        except asyncio.CancelledError:
            self._error = "cancelled"
            raise
        except JobfinderError as exc:  # the user can fix it: no traceback
            self._error = str(exc)
        except Exception as exc:
            logger.exception("%s failed", self._label or "background run")
            self._error = f"{type(exc).__name__}: {exc}"
        finally:
            self._finished_at = datetime.now(UTC)

    async def wait(self) -> RunStatus[R]:
        """The status once the current run, if any, has ended. Cancelling the
        wait (by a timeout, for instance) does not cancel the run."""
        if self._task is not None and not self._task.done():
            await asyncio.wait({self._task})
        return self.status()

    async def cancel(self) -> None:
        """Stops the current run, if any."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

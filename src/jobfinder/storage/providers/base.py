from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, Self

from jobfinder.errors import JobfinderError
from jobfinder.models import Job


@dataclass(frozen=True, slots=True)
class StoredJob:
    job: Job
    score: dict[str, Any] | None  # payload of the score, None if not scored
    applied_at: datetime | None = None  # when the user applied, None if not
    liked_at: datetime | None = None  # when the user liked it, None if not
    expired_at: datetime | None = None  # when it left the ATS, None if listed
    # when the store got it first, None if stored before this date was recorded
    found_at: datetime | None = None


class StoreError(JobfinderError):
    """Backend error."""

    def report(self) -> str:
        return f"Storage error: {self}"


class StoreClient(Protocol):
    async def __aenter__(self) -> Self:
        """Opens the backend (creating schema or tables if needed)."""
        ...

    async def __aexit__(self, *exc_info: object) -> None:
        """Closes the backend."""
        ...

    async def add_jobs(self, jobs: Sequence[Job]) -> list[Job]:
        """Stores the jobs whose uid is unknown and returns those new jobs, in the
        order received, recording now (UTC) as their `found_at`. Jobs that are
        already stored are skipped without error and left unchanged, their
        `found_at` included. Atomic for the whole batch."""
        ...

    async def get_job(self, uid: str) -> Job | None: ...

    async def list_job_uids(self) -> set[str]: ...

    async def delete_jobs(self, uids: Collection[str]) -> int:
        """Deletes the jobs AND their scores (cascade). Unknown uids are ignored.
        Returns the number of jobs deleted."""
        ...

    async def put_score(
        self, uid: str, payload: dict[str, Any], *, value: float | None
    ) -> None:
        """Creates or replaces the job's score. `value` is the 0-100 score
        (None if rejected or not evaluable), exposed separately if possible
        so results can be sorted without reading the payload.
        Raises KeyError if the job does not exist."""
        ...

    async def set_applied(self, uid: str, applied_at: datetime | None) -> None:
        """Records that the user applied to the job at `applied_at` (timezone-aware),
        or clears it with None. Replaces the previous value. The mark is deleted
        with the job.
        Raises KeyError if the job does not exist, ValueError if `applied_at` has
        no timezone."""
        ...

    async def set_liked(self, uid: str, liked_at: datetime | None) -> None:
        """Records that the user liked the job at `liked_at` (timezone-aware), or
        clears it with None. Replaces the previous value. The mark is deleted
        with the job.
        Raises KeyError if the job does not exist, ValueError if `liked_at` has
        no timezone."""
        ...

    async def set_expired(self, uid: str, expired_at: datetime | None) -> None:
        """Records that the job is no longer listed by its ATS since `expired_at`
        (timezone-aware), or clears it with None. Replaces the previous value. The
        mark is deleted with the job.
        Raises KeyError if the job does not exist, ValueError if `expired_at` has
        no timezone."""
        ...

    async def list_jobs_with_scores(self, uid: str | None = None) -> list[StoredJob]:
        """All jobs with their score, if any, in a single query. With `uid`, at most
        one entry. Empty list if nothing matches."""
        ...

    async def top_scored(
        self, *, min_value: float = 0, limit: int | None = None
    ) -> list[StoredJob]:
        """Scored jobs with value >= min_value, sorted by value in descending order.
        Ties are ordered by uid. Jobs whose score has no value (rejected or not
        evaluable) are excluded. `limit` caps the result (None: no cap).
        Raises ValueError if `limit` is negative."""
        ...

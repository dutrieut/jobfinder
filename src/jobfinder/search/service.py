import asyncio
import logging
import re
from collections import Counter
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from jobfinder.adapters import ADAPTERS, Adapter
from jobfinder.config import CompaniesConfig, Config
from jobfinder.models import Job, Target
from jobfinder.search.session import AtsUnavailable, build_session
from jobfinder.storage import StoreClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FetchResult:
    target: Target
    # Filtered jobs of the company, or None if the request failed: a failed
    # request says nothing about which jobs still exist.
    jobs: list[Job] | None


def _terms_pattern(terms: Iterable[str]) -> re.Pattern[str] | None:
    """Whole-word, case-insensitive pattern matching any of `terms`.
    Returns None when there is no term: an empty alternation would match everything."""
    alternatives = [
        rf"(?<!\w){re.escape(term)}(?!\w)" for term in map(str.strip, terms) if term
    ]
    return re.compile("|".join(alternatives), re.IGNORECASE) if alternatives else None


class SearchService:
    def __init__(
        self,
        config: Config,
        companies_config: CompaniesConfig,
        store: StoreClient,
        ats_name: str | None,
        company_slug: str | None,
        dry_run: bool,
    ):
        self._config = config
        self._companies = companies_config.ats
        self._store = store
        self._ats_name = ats_name
        self._company_slug = company_slug
        self._target_focus = any((ats_name, company_slug))
        self._dry_run = dry_run
        self._location_pattern = _terms_pattern(self._config.search.locations)
        self._title_pattern = _terms_pattern(self._config.search.title_keywords)
        self._exclude_pattern = _terms_pattern(self._config.search.exclude_keywords)

    def _targets(self) -> Iterator[Target]:
        for ats in self._config.ats:
            if self._ats_name and ats.name != self._ats_name:
                continue
            if ats.name not in ADAPTERS:
                logger.warning("non supported ATS, ignores : %s", ats.name)
                continue
            for company in self._companies[ats.name]:
                if self._company_slug and company.slug != self._company_slug:
                    continue
                yield Target(
                    ats=ats.name,
                    name=company.name,
                    slug=company.slug,
                    endpoint=ats.endpoint,
                )

    def _keep(self, job: Job) -> bool:
        if not (job.location and job.title):
            return False
        if self._location_pattern and not self._location_pattern.search(job.location):
            return False
        if self._title_pattern and not self._title_pattern.search(job.title):
            return False
        return not (self._exclude_pattern and self._exclude_pattern.search(job.title))

    async def _fetch(
        self, session: httpx.AsyncClient, target: Target, adapter: Adapter
    ) -> httpx.Response:
        response = await session.get(
            target.url, params=adapter.params, timeout=self._config.http.timeout_s
        )
        response.raise_for_status()
        return response

    async def _fetch_all(
        self, session: httpx.AsyncClient, known: Collection[str]
    ) -> list[FetchResult]:
        """Fetch every target concurrently. Never touches the store."""
        http = self._config.http
        semaphore = asyncio.Semaphore(http.max_async_requests)
        skipped = Counter[str]()

        async def fetch_one(target: Target) -> FetchResult:
            adapter = ADAPTERS[target.ats]
            async with semaphore:
                try:
                    r = await self._fetch(session, target, adapter)
                    jobs = list(adapter.parse(r.json(), target, self._keep, known))
                except AtsUnavailable:  # the session stopped querying this ATS
                    skipped[target.ats] += 1
                    logger.info(
                        "%s/%s : skipped, ATS seems down", target.ats, target.slug
                    )
                    return FetchResult(target, None)
                except (
                    httpx.HTTPError,
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    TimeoutError,
                ) as exc:
                    detail = str(exc) or type(exc).__name__
                    logger.warning(
                        "%s/%s : failure (%s)", target.ats, target.slug, detail
                    )
                    return FetchResult(target, None)
            return FetchResult(target, jobs)

        return await asyncio.gather(*(fetch_one(t) for t in self._targets()))

    async def _store_new(
        self, results: list[FetchResult], known: Collection[str]
    ) -> list[Job]:
        """Store the jobs that are not stored yet and return them.

        Writes are sequential, company by company: the store does not support
        concurrent writes. With dry_run nothing is written; returns what would be.
        """
        new_jobs: list[Job] = []
        for result in results:
            if not result.jobs:
                continue
            target = result.target
            if self._dry_run:
                new = [job for job in result.jobs if job.uid not in known]
            else:
                new = await self._store.add_jobs(result.jobs)
            logger.info("%s/%s : %d new offer(s)", target.ats, target.slug, len(new))
            new_jobs.extend(new)
        return new_jobs

    async def _clean(self, results: list[FetchResult]) -> None:
        """Reconcile the stored jobs with the postings of their company.

        Only companies whose request succeeded are considered: a failed request
        leaves that company's stored jobs untouched. A stored job that is no
        longer listed is deleted, unless the user liked it or applied to it: it
        is then marked as expired and kept. An expired job that is listed again is
        restored. A search restricted to some companies only restores. With
        dry_run, only logs.
        """
        succeeded = [(r.target, r.jobs) for r in results if r.jobs is not None]
        companies = {f"{t.ats}:{t.slug}" for t, _ in succeeded}
        current = {job.uid for _, jobs in succeeded for job in jobs}
        entries = [
            entry
            for entry in await self._store.list_jobs_with_scores()
            if entry.job.uid.rsplit(":", 1)[0] in companies
        ]
        restored = sorted(
            e.job.uid for e in entries if e.job.uid in current and e.expired_at
        )
        await self._restore(restored)
        if not self._dry_run and self._target_focus:
            return
        gone = [e for e in entries if e.job.uid not in current]
        deleted = sorted(e.job.uid for e in gone if not (e.liked_at or e.applied_at))
        expiring = sorted(
            e.job.uid for e in gone if (e.liked_at or e.applied_at) and not e.expired_at
        )
        await self._delete(deleted)
        await self._expire(expiring)

    async def _restore(self, uids: list[str]) -> None:
        if not uids:
            return
        listing = "\n".join(uids)
        if self._dry_run:
            logger.info(
                "dry run: %d offer(s) listed again would be restored:\n%s",
                len(uids),
                listing,
            )
            return
        for uid in uids:
            await self._set_expired(uid, None)
        logger.info("Restored %d offer(s) listed again:\n%s", len(uids), listing)

    async def _expire(self, uids: list[str]) -> None:
        if not uids:
            return
        listing = "\n".join(uids)
        if self._dry_run:
            logger.info(
                "dry run: %d liked or applied offer(s) would be marked as expired:\n%s",
                len(uids),
                listing,
            )
            return
        now = datetime.now(UTC)
        for uid in uids:
            await self._set_expired(uid, now)
        logger.info(
            "Marked %d liked or applied offer(s) as expired:\n%s", len(uids), listing
        )

    async def _set_expired(self, uid: str, expired_at: datetime | None) -> None:
        try:
            await self._store.set_expired(uid, expired_at)
        except KeyError:  # deleted meanwhile, e.g. by a delete-jobs run
            logger.warning("%s : job deleted meanwhile", uid)

    async def _delete(self, uids: list[str]) -> None:
        if not uids:
            return
        listing = "\n".join(uids)
        if self._dry_run:
            logger.info(
                "dry run: %d expired offer(s) would be deleted:\n%s",
                len(uids),
                listing,
            )
            return
        deleted = await self._store.delete_jobs(uids)
        logger.info("Deleted %d/%d expired offer(s):\n%s", deleted, len(uids), listing)

    async def search(self) -> list[Job]:
        async with build_session(self._config.http) as session:
            known = await self._store.list_job_uids()
            results = await self._fetch_all(session, known)

        new_jobs = await self._store_new(results, known)
        await self._clean(results)
        failed = sum(r.jobs is None for r in results)
        logger.info(
            "Summary: %d new offer(s), %d target(s) failed", len(new_jobs), failed
        )
        return new_jobs

import asyncio
import logging
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from string import Formatter

import httpx

from jobfinder.adapters import ADAPTERS
from jobfinder.adapters.base import FetchContext
from jobfinder.config import CompaniesConfig, Config
from jobfinder.errors import ConfigError
from jobfinder.models import Job, Target
from jobfinder.runner import ProgressCallback
from jobfinder.search.session import AtsUnavailable, build_session
from jobfinder.storage import StoreClient
from jobfinder.text_match import terms_pattern

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Fetched:
    """The company answered: its filtered jobs, possibly none."""

    target: Target
    jobs: list[Job]


@dataclass(frozen=True, slots=True)
class _Failed:
    """The request or the parsing of its answer failed."""

    target: Target


@dataclass(frozen=True, slots=True)
class _Skipped:
    """Not requested at all: its ATS looks down."""

    target: Target


# Only a company that answered says which of its jobs still exist. A failed or a
# skipped one says nothing: its stored jobs are left alone.
type _FetchResult = _Fetched | _Failed | _Skipped


@dataclass(frozen=True, slots=True)
class SearchReport:
    """What a search did."""

    new_jobs: list[Job]  # stored by this search (with dry_run: would have been)
    failed: list[Target]  # requested, but no usable answer
    skipped: list[Target]  # not requested: their ATS looked down
    total: int  # companies searched

    def summary(self) -> str:
        return (
            f"{len(self.new_jobs)} new offer(s), {len(self.failed)} target(s) failed,"
            f" {len(self.skipped)} target(s) skipped"
        )


_COMPANY_KEYS = frozenset({"domain", "dc", "site"})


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
        search = config.search
        if search is None:  # no default: a search nobody asked for is no use
            raise ConfigError(
                "say what to look for: write the `search` section of your "
                "config.yaml (locations and title_keywords), which "
                "`jobfinder edit config` opens"
            )
        self._check_companies()
        self._location_pattern = terms_pattern(search.locations)
        self._title_pattern = terms_pattern(search.title_keywords)
        self._exclude_pattern = terms_pattern(search.exclude_keywords)

    def _check_companies(self) -> None:
        """Fail before any request if a company lacks a key its endpoint needs
        (`domain`, `dc`, `site`): it would be requested as `None`."""
        problems = []
        for ats in self._config.ats:
            endpoints = [e for e in (ats.endpoint, ats.detail_endpoint) if e]
            needed = {
                field
                for endpoint in endpoints
                for _, field, _, _ in Formatter().parse(endpoint)
                if field in _COMPANY_KEYS
            }
            for company in self._companies.get(ats.name, []):
                missing = sorted(k for k in needed if not getattr(company, k))
                if missing:
                    problems.append(
                        f"{ats.name} company '{company.slug}': missing "
                        + ", ".join(f"`{k}`" for k in missing)
                    )
        if problems:
            raise ConfigError(
                "a company lacks a key its ATS needs, add it in your "
                "companies.yaml:\n  " + "\n  ".join(problems)
            )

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
                    detail_endpoint=ats.detail_endpoint,
                    domain=company.domain,
                    dc=company.dc,
                    site=company.site,
                )

    def _keep(self, job: Job) -> bool:
        if not (job.location and job.title):
            return False
        if self._location_pattern and not self._location_pattern.search(job.location):
            return False
        if self._title_pattern and not self._title_pattern.search(job.title):
            return False
        return not (self._exclude_pattern and self._exclude_pattern.search(job.title))

    async def _fetch_all(
        self,
        session: httpx.AsyncClient,
        targets: list[Target],
        known: Collection[str],
        on_progress: ProgressCallback | None,
    ) -> list[_FetchResult]:
        """Fetch every target concurrently, telling `on_progress` as each one ends.
        Never touches the store."""
        http = self._config.http
        semaphore = asyncio.Semaphore(http.max_async_requests)
        done = 0

        async def fetch_one(target: Target) -> _FetchResult:
            adapter = ADAPTERS[target.ats]
            async with semaphore:
                try:
                    ctx = FetchContext(
                        session=session,
                        timeout_s=self._config.http.timeout_s,
                        target=target,
                        keep=self._keep,
                        known=known,
                    )
                    jobs = await adapter.fetch(ctx)
                except AtsUnavailable:  # the session stopped querying this ATS
                    logger.info(
                        "%s/%s : skipped, ATS looks down", target.ats, target.slug
                    )
                    return _Skipped(target)
                except (
                    httpx.HTTPError,
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                ) as exc:
                    detail = str(exc) or type(exc).__name__
                    logger.warning(
                        "%s/%s : failure (%s)", target.ats, target.slug, detail
                    )
                    return _Failed(target)
            return _Fetched(target, jobs)

        async def fetch_and_count(target: Target) -> _FetchResult:
            nonlocal done
            result = await fetch_one(target)
            done += 1
            if on_progress is not None:
                on_progress(done, len(targets))
            return result

        return await asyncio.gather(*(fetch_and_count(t) for t in targets))

    async def _store_new(
        self, results: list[_FetchResult], known: Collection[str]
    ) -> list[Job]:
        """Store the jobs that are not stored yet and return them.

        Writes are sequential, company by company: the store does not support
        concurrent writes. With dry_run nothing is written; returns what would be.
        """
        new_jobs: list[Job] = []
        for result in results:
            if not isinstance(result, _Fetched) or not result.jobs:
                continue
            target = result.target
            if self._dry_run:
                new = [job for job in result.jobs if job.uid not in known]
            else:
                new = await self._store.add_jobs(result.jobs)
            logger.info("%s/%s : %d new offer(s)", target.ats, target.slug, len(new))
            new_jobs.extend(new)
        return new_jobs

    async def _clean(self, results: list[_FetchResult], known: Collection[str]) -> None:
        """Reconcile the stored jobs with the postings of their company.

        Only companies that answered are considered: a failed or skipped
        one leaves its stored jobs untouched. A stored job that is no longer
        listed is deleted, unless the user liked it or applied to it: it is
        then marked as expired and kept. An expired job that is listed again is
        restored. A search restricted to some companies only restores. With
        dry_run, only logs.

        The stored jobs that cannot be read (`known` minus the ones the store
        lists) are deleted whatever their company: nothing else could ever
        remove them, and `known` would keep the next search from storing them again.
        """
        fetched = [r for r in results if isinstance(r, _Fetched)]
        companies = {f"{r.target.ats}:{r.target.slug}" for r in fetched}
        current = {job.uid for r in fetched for job in r.jobs}
        stored = await self._store.list_jobs_with_scores()
        await self._purge(sorted(set(known) - {e.job.uid for e in stored}))
        entries = [
            entry for entry in stored if entry.job.uid.rsplit(":", 1)[0] in companies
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

    async def _purge(self, uids: list[str]) -> None:
        if not uids:
            return
        listing = "\n".join(uids)
        if self._dry_run:
            logger.info(
                "dry run: %d unreadable offer(s) would be deleted:\n%s",
                len(uids),
                listing,
            )
            return
        deleted = await self._store.delete_jobs(uids)
        logger.warning(
            "Deleted %d/%d unreadable offer(s), with their marks; the next search "
            "stores them again if they are still listed:\n%s",
            deleted,
            len(uids),
            listing,
        )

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

    async def search(self, on_progress: ProgressCallback | None = None) -> SearchReport:
        """Fetch, store and clean. `on_progress` gets (companies answered or given
        up, companies to search), from (0, total); the store is written after the
        last company, so the search ends shortly after (total, total)."""
        targets = list(self._targets())
        if on_progress is not None:
            on_progress(0, len(targets))
        async with build_session(self._config.http) as session:
            known = await self._store.list_job_uids() if not self._dry_run else {}
            results = await self._fetch_all(session, targets, known, on_progress)

        new_jobs = await self._store_new(results, known)
        await self._clean(results, known)
        report = SearchReport(
            new_jobs=new_jobs,
            failed=[r.target for r in results if isinstance(r, _Failed)],
            skipped=[r.target for r in results if isinstance(r, _Skipped)],
            total=len(targets),
        )
        logger.info("Summary: %s", report.summary())
        return report

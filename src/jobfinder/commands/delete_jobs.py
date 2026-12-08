import logging

from jobfinder.commands.context import Context, Subparsers
from jobfinder.errors import JobfinderError

logger = logging.getLogger(__name__)


def register_parser(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "delete-jobs",
        help="Delete the stored jobs and their scores, except the ones the user "
        "liked or applied to",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Delete the liked and applied jobs too, with their marks",
    )
    parser.add_argument(
        "--yes", action="store_true", help="Do not ask for confirmation"
    )
    parser.set_defaults(handler=run)


async def run(ctx: Context) -> None:
    args, store = ctx.args, ctx.store
    stored = await store.list_jobs_with_scores()
    kept = [] if args.all else [s for s in stored if s.liked_at or s.applied_at]
    kept_uids = {s.job.uid for s in kept}
    readable = {s.job.uid for s in stored}
    # unreadable ones are not listed above, and nothing else could ever remove them
    unreadable = await store.list_job_uids() - readable
    uids = (readable - kept_uids) | unreadable
    if not uids:
        logger.info("nothing to delete (%d liked or applied job(s) kept)", len(kept))
        return
    if not args.yes:
        try:
            answer = input(
                f"Delete {len(uids)} job(s) and their scores, "
                f"keep {len(kept)} liked or applied? [y/N] "
            )
        except EOFError:
            raise JobfinderError(
                "cannot ask for a confirmation here: use --yes to delete without one"
            ) from None
        if answer.strip().lower() not in ("y", "yes"):
            logger.info("aborted, nothing deleted")
            return
    deleted = await store.delete_jobs(uids)
    logger.info("deleted %d job(s), kept %d", deleted, len(kept))

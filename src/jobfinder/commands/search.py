from jobfinder.adapters import ADAPTERS
from jobfinder.commands.context import Context, Subparsers
from jobfinder.search import SearchService


def register_parser(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "search",
        help="Search jobs from configured ATS platforms",
    )

    parser.add_argument(
        "--ats", choices=sorted(ADAPTERS), help="Search only for a specific ats"
    )
    parser.add_argument(
        "--company", help="Search only for a specific company if providing slug"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without applying changes",
    )

    parser.set_defaults(handler=run)


async def run(ctx: Context) -> None:
    searcher = SearchService(
        config=ctx.config,
        companies_config=ctx.companies_config,
        store=ctx.store,
        ats_name=ctx.args.ats,
        company_slug=ctx.args.company,
        dry_run=ctx.args.dry_run,
    )
    await searcher.search()

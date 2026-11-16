from jobfinder.commands.context import Context, Subparsers
from jobfinder.config import user_matching_config_path, user_profile_path
from jobfinder.job_query import company_tags
from jobfinder.scoring import ScoreService, build_scorer


def register_parser(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "tui",
        help="Browse the jobs in a terminal dashboard",
    )
    parser.set_defaults(handler=run)


async def run(ctx: Context) -> None:
    # imported here: Textual is slow to load and only this command needs it
    from jobfinder.tui import JobFinderApp

    # built for each run: the files and the key are read then
    def new_scorer() -> ScoreService:
        return build_scorer(
            config=ctx.config,
            store=ctx.store,
            rubric_path=user_matching_config_path(ctx.args.config),
            user_profile_path=user_profile_path(ctx.args.config),
        )

    tags = company_tags(ctx.companies_config)
    await JobFinderApp(ctx.store, tags, new_scorer).run_async()

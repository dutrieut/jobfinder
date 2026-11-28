from jobfinder.commands.context import Context, Subparsers
from jobfinder.errors import JobfinderError
from jobfinder.job_query import company_tags
from jobfinder.scoring import ScoreService, build_scorer

# what the `tui` extra installs: Textual, and Rich, which comes with it
_TUI_MODULES = ("textual", "rich")


def register_parser(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "tui",
        help="Browse the jobs in a terminal dashboard",
    )
    # the app draws on the whole terminal: a log written there would show over it
    parser.set_defaults(handler=run, log_to_file=True)


async def run(ctx: Context) -> None:
    # imported here: Textual is slow to load and only this command needs it
    # it is also an optional dependency
    try:
        from jobfinder.tui import JobFinderApp
    except ModuleNotFoundError as exc:
        if (exc.name or "").partition(".")[0] not in _TUI_MODULES:
            raise
        raise JobfinderError(
            "The dashboard needs the `tui` extra: install jobfinder[tui]"
        ) from exc

    # built for each run: the files and the key are read then
    def new_scorer() -> ScoreService:
        return build_scorer(
            config=ctx.config, store=ctx.store, user_files=ctx.user_files
        )

    tags = company_tags(ctx.companies_config)
    app = JobFinderApp(ctx.store, tags, new_scorer, log_path=ctx.user_files.log_path)
    await app.run_async()

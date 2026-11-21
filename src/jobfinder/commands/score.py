from jobfinder.commands.context import Context, Subparsers
from jobfinder.scoring import build_scorer


def register_parser(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "score",
        help="Score jobs from storage",
    )
    parser.add_argument("--uid")
    parser.set_defaults(handler=run)


async def run(ctx: Context) -> None:
    scorer = build_scorer(
        config=ctx.config,
        store=ctx.store,
        user_files=ctx.user_files,
    )
    await scorer.score(ctx.args.uid)

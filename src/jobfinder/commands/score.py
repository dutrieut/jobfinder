from jobfinder.commands.context import Context, Subparsers
from jobfinder.config import user_matching_config_path, user_profile_path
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
        rubric_path=user_matching_config_path(ctx.args.config),
        user_profile_path=user_profile_path(ctx.args.config),
    )
    await scorer.score(ctx.args.uid)

from importlib.resources import files

from jobfinder.commands.context import Context, Subparsers


def register_parser(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "mcp",
        help="Serve the stored jobs to an AI agent (MCP server over stdio)",
    )
    parser.set_defaults(handler=run)


def _jobs_view() -> str:
    """The page of the jobs view, the file `ui/index.html` of the `mcp` package."""
    return files("jobfinder.mcp").joinpath("ui", "index.html").read_text("utf-8")


async def run(ctx: Context) -> None:
    # imported here: the MCP SDK is slow to load and only this command needs it
    from jobfinder.mcp import build_server

    server = build_server(
        ctx.store,
        ctx.companies_config,
        ctx.user_files,
        ctx.config.cv,
        _jobs_view(),
    )
    # stdout carries the protocol: the logs go to stderr (see cli.main)
    await server.run_stdio_async()

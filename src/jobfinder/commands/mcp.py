from jobfinder.commands.context import Context, Subparsers
from jobfinder.errors import JobfinderError


def register_parser(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "mcp",
        help="Serve the stored jobs to an AI agent (MCP server over stdio)",
    )
    parser.set_defaults(handler=run)


async def run(ctx: Context) -> None:
    # imported here: the MCP SDK is an optional dependency, only this command needs it
    try:
        from jobfinder.mcp import build_server
    except ModuleNotFoundError as exc:
        if exc.name != "mcp" and not (exc.name or "").startswith("mcp."):
            raise
        raise JobfinderError(
            "The MCP server needs the `mcp` extra: install jobfinder[mcp]"
        ) from exc

    server = build_server(ctx.store, ctx.companies_config, ctx.user_files)
    # stdout carries the protocol: the logs go to stderr (see cli.main)
    await server.run_stdio_async()

import argparse
import asyncio
import logging
import sys
from importlib.metadata import PackageNotFoundError, version

from jobfinder.commands import delete_jobs, init, score, search, tui
from jobfinder.commands.context import Context
from jobfinder.config import (
    CompaniesConfig,
    Config,
    load_companies_config,
    load_config,
    warn_if_not_initialized,
)
from jobfinder.errors import JobfinderError
from jobfinder.storage import StoreClient, build_store


def _version() -> str:
    try:
        return version("jobfinder")
    except PackageNotFoundError:  # running from a source tree that is not installed
        return "unknown"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobfinder")

    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")

    parser.add_argument("--config", default=None, help="Path to jobfinder config.")

    parser.add_argument("--data", default=None, help="Path to jobfinder data.")

    subparsers = parser.add_subparsers(dest="command")

    init.register_parser(subparsers)
    search.register_parser(subparsers)
    score.register_parser(subparsers)
    tui.register_parser(subparsers)
    delete_jobs.register_parser(subparsers)

    return parser


async def _run_init(args: argparse.Namespace) -> None:
    await args.handler(args)


async def _run(
    args: argparse.Namespace,
    config: Config,
    companies_config: CompaniesConfig,
    store: StoreClient,
) -> None:
    async with store:  # open before the handler, close after, even on error
        await args.handler(Context(args, config, companies_config, store))


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    parser = build_parser()
    args = parser.parse_args()
    if not hasattr(args, "handler"):
        parser.print_help()
        return
    try:
        _execute(args)
    except JobfinderError as exc:  # what the user can fix: a message, no traceback
        sys.exit(exc.report())
    except KeyboardInterrupt:
        sys.exit(130)


def _execute(args: argparse.Namespace) -> None:
    if args.command == "init":
        asyncio.run(_run_init(args))
        return

    warn_if_not_initialized(args.config)
    config = load_config(args.config)
    companies_config = load_companies_config(args.config)
    store = build_store(config.storage, args.data)
    asyncio.run(_run(args, config, companies_config, store))

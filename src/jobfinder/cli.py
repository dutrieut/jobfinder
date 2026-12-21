import argparse
import asyncio
import logging
import os
import sys
from importlib.metadata import PackageNotFoundError, version
from logging.handlers import RotatingFileHandler

from jobfinder.commands import delete_jobs, edit, init, mcp, score, search, tui
from jobfinder.commands.context import Context
from jobfinder.config import (
    CompaniesConfig,
    Config,
    load_companies_config,
    load_config,
)
from jobfinder.errors import JobfinderError
from jobfinder.storage import StoreClient, build_store
from jobfinder.user_files import UserFiles

_LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
_LOG_MAX_BYTES = 1_000_000

_COLORS = {
    logging.WARNING: "\033[33m",
    logging.ERROR: "\033[31m",
    logging.CRITICAL: "\033[31m",
}
_RESET = "\033[0m"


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
    edit.register_parser(subparsers)
    search.register_parser(subparsers)
    score.register_parser(subparsers)
    tui.register_parser(subparsers)
    delete_jobs.register_parser(subparsers)
    mcp.register_parser(subparsers)

    return parser


async def _run_on_files(args: argparse.Namespace, user_files: UserFiles) -> None:
    await args.handler(args, user_files)


async def _run(
    args: argparse.Namespace,
    config: Config,
    companies_config: CompaniesConfig,
    store: StoreClient,
    user_files: UserFiles,
) -> None:
    async with store:  # open before the handler, close after, even on error
        await args.handler(Context(args, config, companies_config, store, user_files))


class _ColorFormatter(logging.Formatter):
    """The same lines as `logging.Formatter`, warnings in yellow, errors in red."""

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        color = _COLORS.get(record.levelno)
        return f"{color}{text}{_RESET}" if color else text


def _configure_logging(args: argparse.Namespace, user_files: UserFiles) -> None:
    """The logs go to stderr, except for a command that draws on the whole terminal
    (the dashboard, which sets `log_to_file`): to the log file then, appended to,
    and kept as `.1` once it is too big."""
    handler: logging.Handler
    if getattr(args, "log_to_file", False):
        user_files.data_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            user_files.log_path,
            maxBytes=_LOG_MAX_BYTES,
            backupCount=1,
            encoding="utf-8",
            delay=True,
        )
    else:
        handler = logging.StreamHandler()
        if sys.stderr.isatty() and "NO_COLOR" not in os.environ:
            handler.setFormatter(_ColorFormatter(_LOG_FORMAT))
    logging.basicConfig(level=logging.INFO, format=_LOG_FORMAT, handlers=[handler])


def main() -> None:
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
    user_files = UserFiles.locate(args.config, args.data)
    _configure_logging(args, user_files)
    # init and edit only handle the user's files: they need no config, which may
    # not exist yet or be invalid (the very reason to edit it)
    if not getattr(args, "needs_config", True):
        asyncio.run(_run_on_files(args, user_files))
        return

    user_files.warn_if_not_initialized()
    config = load_config(user_files)
    companies_config = load_companies_config(user_files)
    store = build_store(config.storage, user_files.db_path)
    asyncio.run(_run(args, config, companies_config, store, user_files))

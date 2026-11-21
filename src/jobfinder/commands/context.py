import argparse
from dataclasses import dataclass

from jobfinder.config import CompaniesConfig, Config
from jobfinder.storage import StoreClient
from jobfinder.user_files import UserFiles

# what `add_subparsers()` returns, for the `register_parser` of each command
type Subparsers = argparse._SubParsersAction[argparse.ArgumentParser]


@dataclass(frozen=True, slots=True)
class Context:
    """What every command that works on the store receives from `cli.main`.

    `init` is the exception: it runs before any config exists, so it only gets
    the parsed arguments.
    """

    args: argparse.Namespace
    config: Config
    companies_config: CompaniesConfig
    store: StoreClient
    user_files: UserFiles

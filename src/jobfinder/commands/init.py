import argparse
from importlib.resources import files
from pathlib import Path

from jobfinder.commands.context import Subparsers
from jobfinder.user_files import CONFIG_PATH_ENV, DATA_PATH_ENV, UserFiles


def _write_templates(config_path: Path, force: bool) -> None:
    templates = files("jobfinder.templates")
    for item in templates.iterdir():
        if item.is_file():
            dest = config_path / item.name
            if dest.exists() and not force:
                print(f"{dest} already exists, skipping (use --force to overwrite).")
                continue

            dest.write_bytes(item.read_bytes())
            print(f"successfully written {dest}.")


def register_parser(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "init",
        help="Startup after installing jobfinder",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite the files that already exist",
    )

    parser.set_defaults(handler=run)


async def run(args: argparse.Namespace, user_files: UserFiles) -> None:
    config_path = user_files.config_dir
    config_path.mkdir(parents=True, exist_ok=True)
    print(
        f"Application config path is set to {config_path}\n"
        f"Use --config with jobfinder or set env var {CONFIG_PATH_ENV} "
        "to change it.\n"
    )
    _write_templates(config_path, args.force)

    data_path = user_files.data_dir
    data_path.mkdir(parents=True, exist_ok=True)
    print(
        f"\nApplication data path is set to {data_path}\n"
        f"Use --data with jobfinder or set env var {DATA_PATH_ENV} "
        "to change it.\n"
    )
    print(
        "Next: fill in profile.md, and cv.md for the CVs your agent writes "
        "(config.yaml, companies.yaml and matching.yaml only override the "
        "built-in ones), then run `jobfinder search`, and browse the postings "
        "with your AI agent through `jobfinder mcp` (see the README to add it to "
        "your agent)."
    )

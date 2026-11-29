import argparse
import os
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from jobfinder.commands.context import Subparsers
from jobfinder.errors import JobfinderError
from jobfinder.user_files import UserFiles

# what `jobfinder edit` takes: the name of a user file, without its extension
_FILES: dict[str, Callable[[UserFiles], Path]] = {
    "profile": lambda files: files.profile_path,
    "cv": lambda files: files.cv_path,
    "config": lambda files: files.config_path,
    "companies": lambda files: files.companies_path,
    "matching": lambda files: files.rubric_path,
}


def register_parser(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "edit",
        help="Open one of your files in your editor",
    )
    parser.add_argument("file", choices=list(_FILES))
    parser.set_defaults(handler=run, needs_config=False)


async def run(args: argparse.Namespace, user_files: UserFiles) -> None:
    path = _FILES[args.file](user_files)
    if not path.is_file():
        raise JobfinderError(f"{path} does not exist: run `jobfinder init` to write it")
    print(f"Opening {path}", flush=True)  # before the editor takes the terminal
    try:
        _open(path)
    except OSError as exc:
        raise JobfinderError(
            f"cannot open {path} ({exc.strerror or exc}): open it yourself, or set "
            "the EDITOR environment variable to your editor"
        ) from exc


def _open(path: Path) -> None:
    """In the editor of $VISUAL or $EDITOR, else in the application of the system
    for the file."""
    if editor := os.environ.get("VISUAL") or os.environ.get("EDITOR"):
        # a Windows path keeps its backslashes, which the POSIX rules escape
        command = shlex.split(editor, posix=os.name != "nt")
        subprocess.run([*command, str(path)], check=False)
    elif sys.platform == "win32":
        os.startfile(path)
    else:
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.run([opener, str(path)], check=False)

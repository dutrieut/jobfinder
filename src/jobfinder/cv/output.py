"""Where the PDF of a CV goes."""

import re
from pathlib import Path

from platformdirs import user_downloads_path


def output_dir(configured: Path | None) -> Path:
    """The directory of `cv.output_dir`, else the user's Downloads."""
    return configured.expanduser() if configured else user_downloads_path()


def file_name(company: str, posting: str) -> str:
    """`cv-<company>-<posting>.pdf`: one file per posting (the job id of a stored
    job, else its title), with only the characters that a file name allows on
    every system."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", f"cv-{company}-{posting}").strip("-")
    return f"{stem}.pdf"

"""Where the PDF of a CV goes."""

import re
from pathlib import Path

from platformdirs import user_downloads_path

from jobfinder.models import Job


def output_dir(configured: Path | None) -> Path:
    """The directory of `cv.output_dir`, else the user's Downloads."""
    return configured.expanduser() if configured else user_downloads_path()


def file_name(job: Job) -> str:
    """`cv-<company>-<job id>.pdf`: one file per job, with only the characters
    that a file name allows on every system (an uid has `:`)."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", f"cv-{job.company_slug}-{job.job_id}")
    return f"{stem}.pdf"

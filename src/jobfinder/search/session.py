from importlib.metadata import version

import httpx
from httpx_retries import Retry, RetryTransport

from jobfinder.config import HttpConfig


def _user_agent() -> str:
    return f"jobfinder/{version('jobfinder')}"


def build_session(config: HttpConfig) -> httpx.AsyncClient:
    """Async session with retry mechanism
    (exponential backoff, Retry-After if given)."""
    retry = Retry(
        total=config.retry.number,
        backoff_factor=config.retry.backoff_factor,
        respect_retry_after_header=config.retry.respect_retry_after_header,
        status_forcelist=config.retry.status_forcelist,
        allowed_methods={"GET"},
    )

    return httpx.AsyncClient(
        headers={"User-Agent": _user_agent()},
        transport=RetryTransport(retry=retry),
    )

import logging
from importlib.metadata import version

import httpx
from httpx_retries import Retry, RetryTransport

from jobfinder.config import HttpConfig

logger = logging.getLogger(__name__)


class AtsUnavailable(httpx.HTTPError):
    """The host looks down: the request was not sent."""


def _is_outage(response: httpx.Response) -> bool:
    return response.status_code >= 500 or response.status_code == 429


class _LoggingTransport(httpx.AsyncBaseTransport):
    """Logs every failed attempt, and stops querying a host that seems down.

    Sits below the retry transport. A host seems down when `max_failing` different
    companies (URL paths) have failed, with no answer from the host in between: it
    is then no longer queried, retries in progress included, until the session ends.
    """

    def __init__(
        self, inner: httpx.AsyncBaseTransport, max_retries: int, max_failing: int
    ) -> None:
        self._inner = inner
        self._max_attempts = max_retries + 1
        self._max_failing = max_failing
        self._failing: dict[str, set[str]] = {}  # host -> its failing companies
        self._down: set[str] = set()

    def _failed(self, request: httpx.Request) -> None:
        host = request.url.host
        companies = self._failing.setdefault(host, set())
        companies.add(request.url.path)
        if len(companies) >= self._max_failing and host not in self._down:
            self._down.add(host)
            logger.warning(
                "%s : %d companies failing, the host seems down: "
                "it is no longer queried",
                host,
                len(companies),
            )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host in self._down:
            raise AtsUnavailable(f"{host} seems down")
        attempt = request.extensions.get("attempt", 0) + 1
        request.extensions["attempt"] = attempt
        try:
            response = await self._inner.handle_async_request(request)
        except httpx.TransportError as exc:
            self._failed(request)
            logger.warning(
                "%s : attempt %d/%d failed (%s)",
                request.url,
                attempt,
                self._max_attempts,
                type(exc).__name__,
            )
            raise
        if _is_outage(response):
            self._failed(request)
            logger.warning(
                "%s : attempt %d/%d got HTTP %d",
                request.url,
                attempt,
                self._max_attempts,
                response.status_code,
            )
        else:  # the host answered
            self._failing.pop(host, None)
            if response.is_success and attempt > 1:
                logger.info("%s : recovered after %d attempts", request.url, attempt)
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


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
        # POST too: the searches an ATS takes by POST (Workday) only read
        allowed_methods={"GET", "POST"},
    )
    logging_transport = _LoggingTransport(
        httpx.AsyncHTTPTransport(),
        max_retries=config.retry.number,
        max_failing=config.ats_max_failures,
    )
    return httpx.AsyncClient(
        headers={"User-Agent": _user_agent()},
        transport=RetryTransport(transport=logging_transport, retry=retry),
    )

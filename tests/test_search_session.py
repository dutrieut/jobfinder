import asyncio
import logging

import httpx
import pytest
from httpx_retries import Retry, RetryTransport

from jobfinder import HttpConfig
from jobfinder.search.session import AtsUnavailable, _LoggingTransport, build_session

LEVER = "https://api.lever.co/v0/postings/"


def logging_client(handler, max_retries=2, max_failing=3) -> httpx.AsyncClient:
    """A client whose requests go through the logging transport, over a fake network."""
    return httpx.AsyncClient(
        transport=_LoggingTransport(
            httpx.MockTransport(handler),
            max_retries=max_retries,
            max_failing=max_failing,
        )
    )


def retrying_client(handler, total, max_failing=3) -> httpx.AsyncClient:
    """Same, with the retry transport on top of it, as build_session does."""
    return httpx.AsyncClient(
        transport=RetryTransport(
            transport=_LoggingTransport(
                httpx.MockTransport(handler),
                max_retries=total,
                max_failing=max_failing,
            ),
            retry=Retry(total=total, backoff_factor=0, status_forcelist=[504]),
        )
    )


def answering(status: int, calls: list[str] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request.url.path.rsplit("/", 1)[1])
        return httpx.Response(status)

    return handler


async def get_each(client: httpx.AsyncClient, *slugs: str) -> list[int]:
    return [(await client.get(LEVER + slug)).status_code for slug in slugs]


# ---------------------------------------------------------------------
# What the logging transport tells
# ---------------------------------------------------------------------


def test_an_attempt_answered_by_an_outage_is_logged_with_its_number(caplog):
    async def run() -> int:
        async with logging_client(answering(504)) as client:
            return (await client.get(LEVER + "acme")).status_code

    with caplog.at_level(logging.WARNING):
        status = asyncio.run(run())

    assert status == 504  # the retry transport decides what to do with it
    assert f"{LEVER}acme : attempt 1/3 got HTTP 504" in caplog.text


def test_a_network_error_is_logged_then_raised(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable", request=request)

    async def run() -> None:
        async with logging_client(handler) as client:
            await client.get(LEVER + "acme")

    with caplog.at_level(logging.WARNING), pytest.raises(httpx.ConnectError):
        asyncio.run(run())

    assert f"{LEVER}acme : attempt 1/3 failed (ConnectError)" in caplog.text


def test_a_recovery_after_retries_is_logged(caplog):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(504 if len(calls) <= 2 else 200)

    async def run() -> int:
        async with retrying_client(handler, total=3) as client:
            return (await client.get(LEVER + "acme")).status_code

    with caplog.at_level(logging.INFO):
        status = asyncio.run(run())

    assert status == 200
    assert f"{LEVER}acme : recovered after 3 attempts" in caplog.text


def test_a_first_attempt_that_works_is_not_logged_as_a_recovery(caplog):
    async def run() -> None:
        async with logging_client(answering(200)) as client:
            await client.get(LEVER + "acme")

    with caplog.at_level(logging.INFO):
        asyncio.run(run())

    assert "recovered" not in caplog.text


# ---------------------------------------------------------------------
# A host that seems down is no longer queried
# ---------------------------------------------------------------------


def test_host_is_given_up_once_enough_companies_failed(caplog):
    calls: list[str] = []

    async def run() -> None:
        async with logging_client(answering(504, calls)) as client:
            assert await get_each(client, "a", "b", "c") == [504, 504, 504]
            with pytest.raises(AtsUnavailable, match="api.lever.co seems down"):
                await client.get(LEVER + "d")

    with caplog.at_level(logging.WARNING):
        asyncio.run(run())

    assert calls == ["a", "b", "c"]  # d was never sent
    assert caplog.text.count("the host seems down") == 1


def test_network_errors_also_give_up_the_host():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ConnectTimeout("slow", request=request)

    async def run() -> None:
        async with logging_client(handler) as client:
            for slug in "abc":
                with pytest.raises(httpx.ConnectTimeout):
                    await client.get(LEVER + slug)
            with pytest.raises(AtsUnavailable):
                await client.get(LEVER + "d")

    asyncio.run(run())

    assert len(calls) == 3


def test_too_many_requests_counts_as_an_outage():
    async def run() -> None:
        async with logging_client(answering(429)) as client:
            await get_each(client, "a", "b", "c")
            with pytest.raises(AtsUnavailable):
                await client.get(LEVER + "d")

    asyncio.run(run())


def test_one_company_failing_again_and_again_does_not_give_up_the_host():
    calls: list[str] = []

    async def run() -> None:
        async with logging_client(answering(504, calls)) as client:
            for _ in range(6):
                await client.get(LEVER + "a")

    asyncio.run(run())

    assert calls == ["a"] * 6


@pytest.mark.parametrize("status", [200, 404])
def test_an_answer_from_the_host_resets_the_count(status):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        slug = request.url.path.rsplit("/", 1)[1]
        calls.append(slug)
        return httpx.Response(status if slug == "answers" else 504)

    async def run() -> None:
        async with logging_client(handler) as client:
            # a and b fail, the host answers, c and d fail: never 3 in a row
            await get_each(client, "a", "b", "answers", "c", "d")
            await client.get(LEVER + "e")

    asyncio.run(run())

    assert calls == ["a", "b", "answers", "c", "d", "e"]


def test_another_host_is_not_affected():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(504 if request.url.host == "api.lever.co" else 200)

    async def run() -> int:
        async with logging_client(handler) as client:
            await get_each(client, "a", "b", "c")
            return (await client.get("https://api.ashbyhq.com/job-board/a")).status_code

    assert asyncio.run(run()) == 200


def test_retries_in_progress_stop_when_the_host_is_given_up():
    calls: list[str] = []

    async def run() -> None:
        async with retrying_client(answering(504, calls), total=5) as client:
            await get_each(client, "a", "b")
            with pytest.raises(AtsUnavailable):
                await client.get(LEVER + "c")

    asyncio.run(run())

    # a and b used their 6 attempts; the first attempt of c gave the host up
    assert calls == ["a"] * 6 + ["b"] * 6 + ["c"]


def test_closing_the_transport_closes_the_one_it_wraps():
    class Inner(httpx.AsyncBaseTransport):
        closed = False

        async def aclose(self) -> None:
            self.closed = True

    inner = Inner()

    asyncio.run(_LoggingTransport(inner, max_retries=0, max_failing=1).aclose())

    assert inner.closed


# ---------------------------------------------------------------------
# build_session
# ---------------------------------------------------------------------


@pytest.fixture
def http_config(valid_config_data) -> HttpConfig:
    valid_config_data["http"]["retry"].update(number=2, backoff_factor=0)
    valid_config_data["http"]["ats_max_failures"] = 2
    return HttpConfig.model_validate(valid_config_data["http"])


@pytest.fixture
def fake_network(monkeypatch):
    """The session's real transport answers `handler` instead of the network."""

    def serve(handler) -> None:
        monkeypatch.setattr(
            "jobfinder.search.session.httpx.AsyncHTTPTransport",
            lambda: httpx.MockTransport(handler),
        )

    return serve


def test_the_session_retries_as_many_times_as_configured(http_config, fake_network):
    calls: list[str] = []
    fake_network(answering(503, calls))

    async def run() -> int:
        async with build_session(http_config) as session:
            return (await session.get(LEVER + "acme")).status_code

    assert asyncio.run(run()) == 503
    assert calls == ["acme"] * 3  # the first attempt and 2 retries


def test_the_session_only_retries_get_and_post_requests(http_config, fake_network):
    calls: list[str] = []
    fake_network(answering(503, calls))

    async def run() -> None:
        async with build_session(http_config) as session:
            await session.put(LEVER + "acme")

    asyncio.run(run())

    assert calls == ["acme"]


def test_the_session_gives_a_host_up_after_the_configured_failures(
    http_config, fake_network
):
    calls: list[str] = []
    fake_network(answering(503, calls))

    async def run() -> None:
        async with build_session(http_config) as session:
            await session.get(LEVER + "a")
            # ats_max_failures is 2: the first attempt of b gives the host up
            with pytest.raises(AtsUnavailable):
                await session.get(LEVER + "b")
            with pytest.raises(AtsUnavailable):
                await session.get(LEVER + "c")

    asyncio.run(run())

    assert calls == ["a"] * 3 + ["b"]  # no retry of b, c was never sent

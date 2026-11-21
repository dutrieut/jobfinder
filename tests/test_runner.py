import asyncio

import pytest

from jobfinder.errors import JobfinderError
from jobfinder.runner import Runner, RunnerBusyError


class Gate:
    """A task that waits to be released, then returns `result`."""

    def __init__(self, result=None) -> None:
        self.release = asyncio.Event()
        self.result = result
        self.calls = 0

    async def __call__(self, on_progress):
        self.calls += 1
        await self.release.wait()
        return self.result


async def instant(on_progress):
    return "done"


def test_status_before_any_run():
    status = Runner().status()

    assert (status.running, status.started_at, status.finished_at) == (
        False,
        None,
        None,
    )
    assert (status.label, status.result, status.error) == (None, None, None)


def test_a_run_is_reported_while_it_lasts_then_finished():
    async def scenario():
        gate = Gate(result=42)
        runner = Runner()

        started = runner.start(gate, label="the answer")
        await asyncio.sleep(0)
        during = runner.status()
        gate.release.set()
        after = await runner.wait()
        return started, during, after, gate

    started, during, after, gate = asyncio.run(scenario())

    assert (started.running, started.label) == (True, "the answer")
    assert during.running and during.finished_at is None and during.result is None
    assert not after.running
    assert after.finished_at >= after.started_at
    assert (after.error, after.result, after.label) == (None, 42, "the answer")
    assert gate.calls == 1


def test_a_second_run_is_refused_while_one_is_in_progress():
    async def scenario():
        runner = Runner()
        runner.start(Gate())
        with pytest.raises(RunnerBusyError):
            runner.start(instant)
        await runner.cancel()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("error", "reported"),
    [
        (RuntimeError("boom"), "RuntimeError: boom"),
        (JobfinderError("fix this"), "fix this"),  # what the user can fix, as is
    ],
)
def test_a_failure_is_kept_in_the_status_and_does_not_raise(error, reported):
    async def broken(on_progress):
        raise error

    async def scenario():
        runner = Runner()
        runner.start(broken)
        return await runner.wait()

    status = asyncio.run(scenario())

    assert status.error == reported
    assert status.result is None
    assert not status.running
    assert status.finished_at is not None


def test_a_new_run_resets_the_previous_outcome():
    async def scenario():
        async def failing(on_progress):
            raise RuntimeError("boom")

        runner = Runner()
        runner.start(failing, label="first")
        await runner.wait()
        runner.start(instant)
        started = runner.status()
        return started, await runner.wait()

    started, finished = asyncio.run(scenario())

    assert started.error is None and started.finished_at is None
    assert started.label is None
    assert (finished.error, finished.result) == (None, "done")


def test_the_result_of_a_run_is_not_kept_by_the_next_one():
    async def scenario():
        runner = Runner()
        runner.start(instant)
        await runner.wait()
        runner.start(Gate())
        during = runner.status()
        await runner.cancel()
        return during

    assert asyncio.run(scenario()).result is None


def test_cancel_stops_the_run_and_reports_it():
    async def scenario():
        runner = Runner()
        runner.start(Gate())
        await asyncio.sleep(0)
        await runner.cancel()
        return runner.status()

    status = asyncio.run(scenario())

    assert (status.running, status.error) == (False, "cancelled")
    assert status.finished_at is not None


def test_cancel_without_a_run_does_nothing():
    asyncio.run(Runner().cancel())


def test_the_status_carries_the_progress_of_the_run():
    async def counting(on_progress):
        on_progress(0, 4)
        on_progress(3, 4)

    async def scenario():
        runner = Runner()
        before = runner.status()
        runner.start(counting)
        return before, await runner.wait()

    before, after = asyncio.run(scenario())

    assert (before.done, before.total) == (0, None)
    assert (after.done, after.total) == (3, 4)


def test_wait_without_a_run_gives_the_status_at_once():
    status = asyncio.run(Runner().wait())

    assert not status.running and status.finished_at is None


def test_a_wait_that_times_out_does_not_cancel_the_run():
    async def scenario():
        gate = Gate(result="late")
        runner = Runner()
        runner.start(gate)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(runner.wait(), timeout=0.01)
        still_running = runner.running
        gate.release.set()
        return still_running, await runner.wait()

    still_running, after = asyncio.run(scenario())

    assert still_running
    assert (after.error, after.result) == (None, "late")

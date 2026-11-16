import asyncio

import pytest

from jobfinder.scoring.runner import ScoringBusyError, ScoringRunner


class Gate:
    """A scorer that waits to be released, and records what it was asked."""

    def __init__(self) -> None:
        self.calls: list[str | None] = []
        self.release = asyncio.Event()

    async def score(self, uid=None, on_progress=None) -> None:
        self.calls.append(uid)
        await self.release.wait()


def test_status_before_any_run():
    runner = ScoringRunner(Gate)

    status = runner.status()

    assert (status.running, status.started_at, status.finished_at) == (
        False,
        None,
        None,
    )


def test_a_run_is_reported_while_it_lasts_then_finished():
    async def scenario():
        gate = Gate()
        runner = ScoringRunner(lambda: gate)

        started = runner.start("a:b:1")
        await asyncio.sleep(0)
        during = runner.status()
        gate.release.set()
        await runner._task
        return started, during, runner.status(), gate

    started, during, after, gate = asyncio.run(scenario())

    assert (started.running, started.uid) == (True, "a:b:1")
    assert during.running and during.finished_at is None
    assert not after.running
    assert after.finished_at >= after.started_at
    assert after.error is None
    assert gate.calls == ["a:b:1"]


def test_a_second_run_is_refused_while_one_is_in_progress():
    async def scenario():
        runner = ScoringRunner(Gate)
        runner.start()
        with pytest.raises(ScoringBusyError):
            runner.start()
        await runner.cancel()

    asyncio.run(scenario())


def test_the_scorer_is_built_for_each_run():
    async def scenario():
        built = []

        class Instant:
            async def score(self, uid=None, on_progress=None) -> None:
                return None

        def factory():
            built.append(1)
            return Instant()

        runner = ScoringRunner(factory)
        for _ in range(3):
            runner.start()
            await runner._task
        return built

    assert len(asyncio.run(scenario())) == 3


@pytest.mark.parametrize("where", ["factory", "score"])
def test_a_failure_is_kept_in_the_status_and_does_not_raise(where):
    class Broken:
        async def score(self, uid=None, on_progress=None) -> None:
            raise RuntimeError("boom")

    def factory():
        if where == "factory":
            raise RuntimeError("boom")
        return Broken()

    async def scenario():
        runner = ScoringRunner(factory)
        runner.start()
        await runner._task
        return runner.status()

    status = asyncio.run(scenario())

    assert status.error == "RuntimeError: boom"
    assert not status.running
    assert status.finished_at is not None


def test_a_new_run_resets_the_previous_outcome():
    async def scenario():
        failing = [True]

        class Sometimes:
            async def score(self, uid=None, on_progress=None) -> None:
                if failing[0]:
                    raise RuntimeError("boom")

        runner = ScoringRunner(Sometimes)
        runner.start("a:b:1")
        await runner._task
        failing[0] = False
        runner.start()
        started = runner.status()
        await runner._task
        return started, runner.status()

    started, finished = asyncio.run(scenario())

    assert started.error is None and started.finished_at is None
    assert started.uid is None
    assert finished.error is None


def test_cancel_stops_the_run_and_reports_it():
    async def scenario():
        runner = ScoringRunner(Gate)
        runner.start()
        await asyncio.sleep(0)
        await runner.cancel()
        return runner.status()

    status = asyncio.run(scenario())

    assert (status.running, status.error) == (False, "cancelled")
    assert status.finished_at is not None


def test_cancel_without_a_run_does_nothing():
    asyncio.run(ScoringRunner(Gate).cancel())


def test_the_status_carries_the_progress_of_the_run():
    async def scenario():
        class Counting:
            async def score(self, uid=None, on_progress=None) -> None:
                on_progress(0, 4)
                on_progress(3, 4)

        runner = ScoringRunner(Counting)
        before = runner.status()
        runner.start()
        await runner._task
        return before, runner.status()

    before, after = asyncio.run(scenario())

    assert (before.done, before.total) == (0, None)
    assert (after.done, after.total) == (3, 4)

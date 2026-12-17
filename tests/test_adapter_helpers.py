from jobfinder.adapters.helpers import describe


class Converter:
    """Stands in for the conversion of a description: counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> str:
        self.calls += 1
        return "markdown"


def test_a_new_job_that_passes_the_filter_gets_its_description(make_job):
    convert = Converter()
    job = make_job(description_md=None)

    described = describe(job, lambda job: True, set(), convert)

    assert described.description_md == "markdown"
    assert convert.calls == 1


def test_a_stored_job_is_not_converted_again(make_job):
    convert = Converter()
    job = make_job(description_md=None)

    described = describe(job, lambda job: True, {job.uid}, convert)

    assert described is job
    assert convert.calls == 0


def test_a_filtered_out_job_is_not_converted(make_job):
    convert = Converter()
    job = make_job(description_md=None)

    described = describe(job, lambda job: False, set(), convert)

    assert described is None
    assert convert.calls == 0

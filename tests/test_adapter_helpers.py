import pytest

from jobfinder.adapters.helpers import describe, extra

# ---------------------------------------------------------------------
# Describe
# ---------------------------------------------------------------------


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


# ---------------------------------------------------------------------
# Extra
# ---------------------------------------------------------------------


def test_the_consumed_and_ignored_top_level_keys_are_dropped():
    raw = {"id": 1, "title": "x", "descriptionPlain": "x", "team": "Backend"}

    assert extra(raw, {"id", "title"}, {"descriptionPlain"}) == {"team": "Backend"}


def test_a_nested_key_is_dropped_and_its_siblings_are_kept():
    raw = {
        "_jobposting": {"description": "<p>x</p>", "baseSalary": {"currency": "USD"}}
    }

    assert extra(raw, set(), {"_jobposting.description"}) == {
        "_jobposting": {"baseSalary": {"currency": "USD"}}
    }


def test_a_key_nested_on_several_levels_is_dropped():
    raw = {"a": {"b": {"c": 1, "d": 2}, "e": 3}}

    assert extra(raw, {"a.b.c"}) == {"a": {"b": {"d": 2}, "e": 3}}


def test_several_keys_nested_in_the_same_mapping_are_all_dropped():
    raw = {"a": {"b": 1, "c": 2, "d": 3}}

    assert extra(raw, {"a.b"}, {"a.c"}) == {"a": {"d": 3}}


@pytest.mark.parametrize(
    "raw",
    [
        {"other": 1},  # the key is missing
        {"a": None},  # not a mapping
        {"a": "text"},
        {"a": [{"b": 1}]},  # a list is not walked
        {"a": {}},  # the nested key is missing
    ],
)
def test_a_nested_path_that_is_not_found_changes_nothing(raw):
    assert extra(raw, {"a.b"}) == raw


def test_the_payload_is_not_modified():
    raw = {"a": {"b": 1, "c": 2}}

    extra(raw, {"a.b"})

    assert raw == {"a": {"b": 1, "c": 2}}

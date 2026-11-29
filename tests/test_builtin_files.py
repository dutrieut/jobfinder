"""The built-in files shipped in src/jobfinder/defaults/.

The other tests use their own description of them (tests/fixtures/defaults/):
these are the only ones to read the real files. They check that the files are
valid and consistent with the code, never their values, so that changing a
built-in value breaks nothing.
"""

from importlib.resources import files

import pytest
from conftest import DEFAULTS_DIR

from jobfinder.config import build_companies_config, build_config
from jobfinder.file_io import read_default, read_yaml
from jobfinder.scoring.llm_answer import LLMAnswer
from jobfinder.scoring.rubric import build_rubric

pytestmark = pytest.mark.real_defaults


def test_the_built_in_files_are_packaged():
    names = sorted(f.name for f in files("jobfinder.defaults").iterdir() if f.is_file())

    assert names == ["companies.yaml", "config.yaml", "matching.yaml"]


def test_the_built_in_config_is_valid_on_its_own():
    config = build_config()

    assert config.search is None  # the user's to write
    assert config.ats


def test_the_built_in_companies_are_valid_and_cover_every_configured_ats():
    companies = build_companies_config()

    assert set(companies.ats) == {ats.name for ats in build_config().ats}
    assert all(companies.ats.values())


def test_the_built_in_rubric_is_valid_and_asks_what_the_answer_model_expects():
    rubric = build_rubric()

    criteria = LLMAnswer.model_fields["criteria"].annotation
    knockouts = LLMAnswer.model_fields["knockouts"].annotation
    assert set(rubric.criteria) == set(criteria.model_fields)
    assert {k.id for k in rubric.knockouts} == set(knockouts.model_fields)


@pytest.mark.parametrize("name", ["config.yaml", "companies.yaml", "matching.yaml"])
def test_the_tests_describe_the_built_in_files_with_the_same_keys(name):
    """tests/fixtures/defaults/ must follow the shape of the real files: when a
    key is added or removed there, update the fixture too."""
    real = read_default(name)
    described = read_yaml(DEFAULTS_DIR / name)

    assert _shape(described) == _shape(real)


def _shape(data, depth: int = 0):
    """The keys of the mappings, down to the second level; lists and values are
    left out (the list of companies, for instance, is shorter in the fixture)."""
    if isinstance(data, dict) and depth < 2:
        return {key: _shape(value, depth + 1) for key, value in data.items()}
    return None

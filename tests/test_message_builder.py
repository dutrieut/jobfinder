import json

import pytest

from jobfinder.scoring.message_builder import message_builder, rubric_text
from jobfinder.scoring.rubric import build_rubric

PROFILE = "# Candidate\n\n- Python, Go"


@pytest.fixture
def rubric():
    return build_rubric()


@pytest.fixture
def builder(rubric):
    return message_builder(rubric.for_prompt(), PROFILE)


def test_system_message_contains_the_profile(builder):
    assert PROFILE in builder._system_message


def test_system_message_describes_every_criterion_and_knockout(builder, rubric):
    system = builder._system_message

    for name, criterion in rubric.criteria.items():
        assert f"### {name}" in system
        assert criterion.question.strip() in system
    for knockout in rubric.knockouts:
        assert f"### {knockout.id}" in system


def test_system_message_contains_the_scale_levels(builder, rubric):
    system = builder._system_message

    for criterion in rubric.criteria.values():
        for level, text in criterion.scale.items():
            assert f"- {level}: {text}" in system


def test_system_message_does_not_leak_weights(builder):
    assert "weight" not in builder._system_message.lower()


def test_system_message_states_the_output_language(builder, rubric):
    assert f"Language: {rubric.output_language}" in builder._system_message


def test_user_message_wraps_the_job_json(builder, make_job):
    job = make_job(title="Backend Engineer")

    message = builder.build_for(job)

    assert message.user.startswith("<job>")
    assert message.user.rstrip().endswith("</job>")
    payload = message.user.split("</job>")[0].split("<job>")[1]
    assert json.loads(payload)["title"] == "Backend Engineer"


def test_system_message_is_the_same_for_every_job(builder, make_job):
    first = builder.build_for(make_job(job_id="1"))
    second = builder.build_for(make_job(job_id="2"))

    assert first.system == second.system
    assert first.user != second.user


def test_the_rubric_text_is_the_one_of_the_scoring_prompt(builder, rubric):
    text = rubric_text(rubric.for_prompt())

    assert text in builder._system_message
    assert "### role_fit" in text
    assert "weight" not in text

import copy
import json

import pytest
from pydantic import ValidationError

from jobfinder.scoring.llm_answer import load_answer

CRITERIA = [
    "role_fit",
    "skills_match",
    "seniority_fit",
    "work_conditions",
    "compensation",
]
KNOCKOUTS = ["deal_breaker", "hard_requirement_unmet"]


@pytest.fixture
def answer_data():
    return {
        "criteria": {
            name: {"justification": "because", "score": 2} for name in CRITERIA
        },
        "knockouts": {
            name: {"justification": "no", "triggered": False} for name in KNOCKOUTS
        },
    }


def load(data) -> object:
    return load_answer(json.dumps(copy.deepcopy(data)))


def test_valid_answer_is_parsed(answer_data):
    answer = load(answer_data)

    assert answer.criteria.role_fit.score == 2
    assert answer.criteria.role_fit.justification == "because"
    assert answer.knockouts.deal_breaker.triggered is False


@pytest.mark.parametrize("score", [0, 1, 2, 3, None])
def test_score_accepts_levels_and_null(answer_data, score):
    answer_data["criteria"]["compensation"]["score"] = score

    assert load(answer_data).criteria.compensation.score == score


@pytest.mark.parametrize("score", [-1, 4, "2", 2.0, 1.5, True])
def test_invalid_score_is_rejected(answer_data, score):
    answer_data["criteria"]["role_fit"]["score"] = score

    with pytest.raises(ValidationError):
        load(answer_data)


@pytest.mark.parametrize("triggered", ["true", 1, None])
def test_triggered_must_be_a_json_boolean(answer_data, triggered):
    answer_data["knockouts"]["deal_breaker"]["triggered"] = triggered

    with pytest.raises(ValidationError):
        load(answer_data)


def test_missing_criterion_is_rejected(answer_data):
    del answer_data["criteria"]["role_fit"]

    with pytest.raises(ValidationError):
        load(answer_data)


def test_missing_knockout_is_rejected(answer_data):
    del answer_data["knockouts"]["deal_breaker"]

    with pytest.raises(ValidationError):
        load(answer_data)


def test_missing_justification_is_rejected(answer_data):
    del answer_data["criteria"]["role_fit"]["justification"]

    with pytest.raises(ValidationError):
        load(answer_data)


@pytest.mark.parametrize("section", [None, "criteria", "knockouts"])
def test_unknown_key_is_rejected(answer_data, section):
    target = answer_data if section is None else answer_data[section]
    target["extra"] = {}

    with pytest.raises(ValidationError):
        load(answer_data)


@pytest.mark.parametrize("text", ["", "not json", "```json\n{}\n```", "[]"])
def test_non_json_object_is_rejected(text):
    with pytest.raises(ValidationError):
        load_answer(text)


@pytest.mark.parametrize("fence", ["```json", "```JSON", "```"])
def test_answer_wrapped_in_a_markdown_fence_is_parsed(answer_data, fence):
    text = f"{fence}\n{json.dumps(answer_data)}\n```"

    assert load_answer(text) == load(answer_data)


def test_answer_surrounded_by_blank_lines_is_parsed(answer_data):
    text = f"\n\n  {json.dumps(answer_data)}\n"

    assert load_answer(text) == load(answer_data)

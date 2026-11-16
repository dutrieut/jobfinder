import copy

import pytest
import yaml
from pydantic import ValidationError

from jobfinder.scoring.rubric import (
    InvalidRubricError,
    Rubric,
    load_rubric,
)


@pytest.fixture
def rubric_data(rubric_path):
    return yaml.safe_load(rubric_path.read_text(encoding="utf-8"))


def build(data) -> Rubric:
    return Rubric.model_validate(copy.deepcopy(data))


# ---------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------


def test_the_built_in_rubric_is_used_without_a_user_file(tmp_path, rubric_path):
    built_in = load_rubric(tmp_path / "missing.yaml")

    assert built_in.criteria
    assert built_in == load_rubric(rubric_path)  # a full copy overrides nothing


def test_the_init_template_overrides_nothing(tmp_path, templates_dir):
    built_in = load_rubric(tmp_path / "missing.yaml")

    assert load_rubric(templates_dir / "matching.yaml") == built_in


def test_load_rubric_reads_a_valid_file(rubric_path):
    rubric = load_rubric(rubric_path)

    assert rubric.version == 1
    assert list(rubric.criteria) == [
        "role_fit",
        "skills_match",
        "seniority_fit",
        "work_conditions",
        "compensation",
    ]
    assert [k.id for k in rubric.knockouts] == [
        "deal_breaker",
        "hard_requirement_unmet",
    ]


def test_load_rubric_rejects_non_mapping_yaml(tmp_path):
    path = tmp_path / "rubric.yaml"
    path.write_text("- a\n- list\n", encoding="utf-8")

    with pytest.raises(InvalidRubricError, match="YAML mapping"):
        load_rubric(path)


# ---------------------------------------------------------------------
# Derived values
# ---------------------------------------------------------------------


def test_weights_are_indexed_by_criterion_name(rubric_data):
    rubric = build(rubric_data)

    assert rubric.weights["role_fit"] == 3
    assert rubric.weights["compensation"] == 1


def test_max_level_is_the_top_of_the_scale(rubric_data):
    assert build(rubric_data).max_level == 3


def test_for_prompt_does_not_leak_weights(rubric_data):
    prompt_rubric = build(rubric_data).for_prompt()

    assert "weight" not in prompt_rubric.model_dump_json()
    assert set(prompt_rubric.criteria) == set(rubric_data["criteria"])


def test_content_hash_is_stable(rubric_data):
    assert build(rubric_data).content_hash() == build(rubric_data).content_hash()


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(version=2),
        lambda d: d["criteria"]["role_fit"].update(weight=5),
        lambda d: d["criteria"]["role_fit"].update(question="Other?"),
        lambda d: d.update(instructions="Other"),
    ],
    ids=["version", "weight", "question", "instructions"],
)
def test_content_hash_changes_with_content(rubric_data, change):
    modified = copy.deepcopy(rubric_data)
    change(modified)

    assert build(rubric_data).content_hash() != build(modified).content_hash()


def test_rubric_is_read_only(rubric_data):
    rubric = build(rubric_data)

    with pytest.raises(ValidationError):
        rubric.version = 2


# ---------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------


def test_unknown_key_is_rejected(rubric_data):
    rubric_data["unknown"] = True

    with pytest.raises(ValidationError):
        build(rubric_data)


def test_empty_criteria_are_rejected(rubric_data):
    rubric_data["criteria"] = {}

    with pytest.raises(ValidationError):
        build(rubric_data)


@pytest.mark.parametrize("weight", [0, -1])
def test_non_positive_weight_is_rejected(rubric_data, weight):
    rubric_data["criteria"]["role_fit"]["weight"] = weight

    with pytest.raises(ValidationError):
        build(rubric_data)


@pytest.mark.parametrize(
    "scale",
    [{0: "only"}, {0: "a", 2: "c"}, {1: "a", 2: "b"}],
    ids=["single-level", "gap", "not-starting-at-zero"],
)
def test_scale_must_be_consecutive_from_zero(rubric_data, scale):
    rubric_data["criteria"]["role_fit"]["scale"] = scale

    with pytest.raises(ValidationError, match="consecutive levels"):
        build(rubric_data)


def test_criteria_must_share_the_same_maximum(rubric_data):
    rubric_data["criteria"]["role_fit"]["scale"] = {0: "a", 1: "b"}

    with pytest.raises(ValidationError, match="same maximum"):
        build(rubric_data)


@pytest.mark.parametrize("name", ["RoleFit", "role-fit", "1role", "role fit"])
def test_criterion_names_must_be_snake_case(rubric_data, name):
    rubric_data["criteria"][name] = rubric_data["criteria"].pop("role_fit")

    with pytest.raises(ValidationError, match="snake_case"):
        build(rubric_data)


def test_knockout_ids_must_be_snake_case(rubric_data):
    rubric_data["knockouts"][0]["id"] = "Deal Breaker"

    with pytest.raises(ValidationError, match="snake_case"):
        build(rubric_data)


def test_knockout_ids_must_be_unique(rubric_data):
    rubric_data["knockouts"][1]["id"] = rubric_data["knockouts"][0]["id"]

    with pytest.raises(ValidationError, match="unique"):
        build(rubric_data)


def test_knockouts_are_optional(rubric_data):
    del rubric_data["knockouts"]

    assert build(rubric_data).knockouts == []


def test_an_empty_user_file_overrides_nothing(tmp_path):
    path = tmp_path / "rubric.yaml"
    path.write_text("# nothing", encoding="utf-8")

    assert load_rubric(path) == load_rubric(tmp_path / "missing.yaml")


def test_load_rubric_rejects_broken_yaml(tmp_path):
    path = tmp_path / "rubric.yaml"
    path.write_text("a: [", encoding="utf-8")

    with pytest.raises(InvalidRubricError, match="not readable as YAML"):
        load_rubric(path)


def test_load_rubric_names_the_invalid_keys(rubric_path, rubric_data):
    rubric_data["version"] = "one"
    rubric_path.write_text(yaml.safe_dump(rubric_data), encoding="utf-8")

    with pytest.raises(InvalidRubricError, match="version:"):
        load_rubric(rubric_path)


# ---------------------------------------------------------------------
# The user's file overrides the built-in rubric
# ---------------------------------------------------------------------


def override(tmp_path, data) -> Rubric:
    path = tmp_path / "rubric.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return load_rubric(path)


def test_a_weight_can_be_overridden_alone(tmp_path):
    built_in = load_rubric(tmp_path / "missing.yaml")

    rubric = override(tmp_path, {"criteria": {"compensation": {"weight": 0.5}}})

    assert rubric.weights["compensation"] == 0.5
    assert (
        rubric.criteria["compensation"].scale == built_in.criteria["compensation"].scale
    )
    assert rubric.weights["role_fit"] == built_in.weights["role_fit"]


def test_one_scale_level_can_be_overridden_alone(tmp_path):
    built_in = load_rubric(tmp_path / "missing.yaml")

    rubric = override(
        tmp_path, {"criteria": {"seniority_fit": {"scale": {1: "A gap of 3 years."}}}}
    )

    scale = rubric.criteria["seniority_fit"].scale
    assert scale[1] == "A gap of 3 years."
    assert scale[0] == built_in.criteria["seniority_fit"].scale[0]
    assert scale[3] == built_in.criteria["seniority_fit"].scale[3]


def test_texts_are_replaced(tmp_path):
    rubric = override(tmp_path, {"output_language": "English", "version": 7})

    assert rubric.output_language == "English"
    assert rubric.version == 7
    assert "ONE job posting" in rubric.instructions  # untouched


def test_the_knockouts_list_is_replaced_not_merged(tmp_path):
    rubric = override(
        tmp_path, {"knockouts": [{"id": "only_one", "question": "Is it remote?"}]}
    )

    assert [k.id for k in rubric.knockouts] == ["only_one"]


def test_an_unknown_key_in_the_user_file_is_rejected(tmp_path):
    with pytest.raises(InvalidRubricError, match="wieght"):
        override(tmp_path, {"criteria": {"role_fit": {"wieght": 2}}})


def test_an_invalid_override_is_rejected_as_a_whole(tmp_path):
    with pytest.raises(InvalidRubricError, match="scale"):
        override(tmp_path, {"criteria": {"role_fit": {"scale": {5: "gap"}}}})


def test_an_override_changes_the_content_hash(tmp_path):
    built_in = load_rubric(tmp_path / "missing.yaml")

    rubric = override(tmp_path, {"criteria": {"compensation": {"weight": 0.5}}})

    assert rubric.content_hash() != built_in.content_hash()

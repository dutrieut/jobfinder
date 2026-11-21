"""Scoring rubric loaded from matching.yaml.

`load_rubric` validates the user's file merged into the built-in one and returns
a `Rubric` (`build_rubric` does the same from a mapping, without any file):

    rubric = load_rubric(user_files)
    rubric.weights            # {"role_fit": 3.0, "skills_match": 3.0, ...}
    rubric.criteria["role_fit"].weight
    rubric.for_prompt()       # same content without weights and thresholds

Weights are applied by the code only. Modules that build the
prompt receive `rubric.for_prompt()`, so they cannot leak them.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from functools import cached_property
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from jobfinder.dict_merge import deep_merge
from jobfinder.errors import readable_errors
from jobfinder.file_io import read_default
from jobfinder.user_files import RUBRIC_FILE, UserFiles

# Criterion names and knockout ids become JSON keys in the model's answer.
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class _Frozen(BaseModel):
    # Unknown keys are errors (typos in the YAML), and a loaded rubric is read-only.
    model_config = ConfigDict(extra="forbid", frozen=True)


def _check_key(key: str) -> str:
    if not _KEY_RE.fullmatch(key):
        raise ValueError(
            f"invalid key {key!r} in knockouts of matching config file: use snake_case"
        )
    return key


def _check_scale(scale: dict[int, str]) -> dict[int, str]:
    if len(scale) < 2 or sorted(scale) != list(range(len(scale))):
        raise ValueError(
            "scale must define consecutive levels 0, 1, 2, .... "
            "Please open the matching config file to fix it."
        )
    return scale


def _check_levels(criteria: Iterable[_Criterion]) -> None:
    max_levels = [criterion.max_level for criterion in criteria]
    if not all(x == max_levels[0] for x in max_levels):
        raise ValueError(
            "scales must have same maximum. "
            "Please open the matching config file to fix it."
        )


class _Criterion(_Frozen):
    weight: float = Field(gt=0)
    question: str
    scale: dict[int, str]

    _validate_scale = field_validator("scale")(_check_scale)

    @property
    def max_level(self) -> int:
        return max(self.scale)


class _Knockout(_Frozen):
    id: str
    question: str

    _validate_id = field_validator("id")(_check_key)


class Rubric(_Frozen):
    version: int
    output_language: str
    instructions: str
    output_rules: str
    criteria: dict[str, _Criterion] = Field(min_length=1)
    knockouts: list[_Knockout] = Field(default_factory=list)

    @field_validator("criteria")
    @classmethod
    def _valid_criteria_names(
        cls, criteria: dict[str, _Criterion]
    ) -> dict[str, _Criterion]:
        for name in criteria:
            _check_key(name)
        _check_levels(criteria.values())
        return criteria

    @model_validator(mode="after")
    def _unique_knockout_ids(self) -> Rubric:
        ids = [knockout.id for knockout in self.knockouts]
        if len(ids) != len(set(ids)):
            raise ValueError("knockout ids must be unique")
        return self

    @cached_property
    def weights(self) -> dict[str, float]:
        """Weight of each criterion, by criterion name."""
        return {name: criterion.weight for name, criterion in self.criteria.items()}

    @cached_property
    def max_level(self) -> int:
        """Maximum level of the scale (every criterion has the same one)."""
        return next(iter(self.criteria.values())).max_level

    def for_prompt(self) -> PromptRubric:
        """A view of the rubric without weights."""
        return PromptRubric(
            version=self.version,
            output_language=self.output_language,
            instructions=self.instructions,
            output_rules=self.output_rules,
            criteria={
                name: _PromptCriterion(question=c.question, scale=c.scale)
                for name, c in self.criteria.items()
            },
            knockouts=self.knockouts,
        )

    def content_hash(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json"),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class _PromptCriterion(_Frozen):
    question: str
    scale: dict[int, str]


class PromptRubric(_Frozen):
    version: int
    output_language: str
    instructions: str
    output_rules: str
    criteria: dict[str, _PromptCriterion]
    knockouts: list[_Knockout]


def build_rubric(overrides: dict[str, Any] | None = None) -> Rubric:
    """The built-in rubric, overridden by `overrides`.

    Mappings are merged key by key (one criterion, one scale level), anything
    else replaces the built-in value.
    """
    return Rubric.model_validate(deep_merge(read_default(RUBRIC_FILE), overrides or {}))


def load_rubric(user_files: UserFiles) -> Rubric:
    """The built-in rubric, overridden by the user's matching.yaml if it exists."""
    with readable_errors(user_files.rubric_path):
        return build_rubric(user_files.read_rubric())

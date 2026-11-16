"""Schema of the JSON answer returned by the LLM (see `output_rules` in matching.yaml).

If you add, rename or remove a criterion or a knockout in matching.yaml,
update this file and the `output_rules` block too.
"""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# A score is an integer from 0 to 3, or null when the posting says too little.
_Score = Annotated[int, Field(ge=0, le=3)] | None


class _Strict(BaseModel):
    # Unknown keys are errors; strict mode refuses "2", 2.0 or "true".
    model_config = ConfigDict(extra="forbid", strict=True)


class _CriterionResult(_Strict):
    # Declared before `score`: the model must reason first, then decide.
    justification: str
    score: _Score


class _KnockoutResult(_Strict):
    justification: str
    triggered: bool


class _Criteria(_Strict):
    role_fit: _CriterionResult
    skills_match: _CriterionResult
    seniority_fit: _CriterionResult
    work_conditions: _CriterionResult
    compensation: _CriterionResult


class _Knockouts(_Strict):
    deal_breaker: _KnockoutResult
    hard_requirement_unmet: _KnockoutResult


class LLMAnswer(_Strict):
    criteria: _Criteria
    knockouts: _Knockouts


_FENCE = re.compile(r"\s*```(?:json)?\s*(.*?)\s*```\s*", re.DOTALL | re.IGNORECASE)


def load_answer(text: str) -> LLMAnswer:
    """Parse the LLM answer, even when the model wrapped it in a markdown fence."""
    if match := _FENCE.fullmatch(text):
        text = match.group(1)
    return LLMAnswer.model_validate_json(text)

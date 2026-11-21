from dataclasses import dataclass

from jobfinder.models import Job
from jobfinder.scoring.rubric import PromptRubric


@dataclass
class _LLMMessage:
    system: str
    user: str


_RUBRIC_TEMPLATE = """\
# Rubric
## Output
Language: {language}
### Rules
{rules}
## Instructions
{instructions}
## Criteria
{criteria}
## Knockout
{knockout}
"""

_SYSTEM_TEMPLATE = """\
<matching_config>\n
{rubric}
</matching_config>
<user_profile>\n
{user_profile}
</user_profile>
"""

_JOB_TEMPLATE = """\
<job>\n
{job}
</job>
"""


def rubric_text(r: PromptRubric) -> str:
    """The rubric as the model reads it in the scoring prompt (no weights): give
    the same text to anything else that evaluates a job, an agent for instance."""
    criteria_str = ""
    for name, desc in r.criteria.items():
        scale_str = "\n".join(
            f"- {level}: {text}" for level, text in desc.scale.items()
        )
        criteria_str += (
            f"\n### {name}\n#### Question\n{desc.question}\n#### Scale\n{scale_str}\n"
        )

    knockout_str = f"{'\n'.join(f'### {k.id}\n{k.question}' for k in r.knockouts)}"

    return _RUBRIC_TEMPLATE.format(
        language=r.output_language,
        rules=r.output_rules,
        instructions=r.instructions,
        criteria=criteria_str,
        knockout=knockout_str,
    )


class _LLMMessageBuilder:
    def __init__(self, prompt_rubric: PromptRubric, user_profile: str):
        self._prompt_rubric = prompt_rubric
        self._user_profile = user_profile
        self._system_message = _SYSTEM_TEMPLATE.format(
            rubric=rubric_text(self._prompt_rubric),
            user_profile=self._user_profile,
        )

    def build_for(self, job: Job) -> _LLMMessage:
        user_message = _JOB_TEMPLATE.format(job=job.to_json())
        return _LLMMessage(system=self._system_message, user=user_message)


def message_builder(
    prompt_rubric: PromptRubric, user_profile: str
) -> _LLMMessageBuilder:
    return _LLMMessageBuilder(prompt_rubric, user_profile)

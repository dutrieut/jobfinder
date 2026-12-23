import re
from importlib.resources import files
from pathlib import Path

import pytest
import yaml

from jobfinder import load_companies_config, load_config
from jobfinder.cv.source import build_cv_source
from jobfinder.scoring.rubric import load_rubric

# a commented line that is YAML (`# key:`, `# - item`, `# 1: text`), not prose
_EXAMPLE = re.compile(r"^# (\s*(?:[A-Za-z_][\w-]*:(?:\s|$)|- |\d+: ).*)$")


def template(name: str) -> str:
    return files("jobfinder.templates").joinpath(name).read_text(encoding="utf-8")


def uncommented(name: str) -> str:
    """The template with its examples turned on, as a user following it would."""
    lines = []
    for line in template(name).splitlines():
        match = _EXAMPLE.match(line)
        lines.append(match.group(1) if match else line)
    return "\n".join(lines)


@pytest.mark.parametrize("name", ["config.yaml", "companies.yaml", "matching.yaml"])
def test_every_template_explains_itself_and_says_it_is_optional(name):
    text = template(name)

    assert text.startswith("# ")
    assert "OPTIONAL" in text
    assert "Uncomment and edit" in text


def test_the_config_examples_are_valid_settings(
    write_user_file, monkeypatch, user_files
):
    write_user_file("config.yaml", uncommented("config.yaml"))

    config = load_config(user_files)

    assert config.search.locations == [
        "Lyon",
        "Auvergne-Rhone-Alpes",
        "Auvergne-Rhône-Alpes",
    ]
    assert config.llm.client.api_key_name == "MY_OPENROUTER_KEY"
    assert config.llm.service.max_async_requests == 2
    assert config.http.timeout_s == 40
    assert config.http.retry.number == 5  # what the example does not name is kept
    assert config.cv.sections == [
        "summary",
        "experience",
        "skills",
        "education",
        "languages",
    ]
    assert (config.cv.language, config.cv.layout, config.cv.output_dir) == (
        "fr",
        "classic",
        Path("~/Documents/CV"),
    )


def test_the_config_template_activates_nothing(write_user_file, user_files):
    # an example left as it is must not search for its fictional person
    built_in = load_config(user_files)
    text = template("config.yaml")
    write_user_file("config.yaml", text)

    assert [line for line in text.splitlines() if line and line[0] != "#"] == []
    assert load_config(user_files) == built_in


def test_the_companies_examples_are_valid_companies(write_user_file, user_files):
    write_user_file("companies.yaml", uncommented("companies.yaml"))

    companies = load_companies_config(user_files)

    greenhouse = {c.slug: c for c in companies.ats["greenhouse"]}
    assert greenhouse["acmerobotics"].tags == ["robotics", "hardware"]
    assert "netherlands" in greenhouse["adyen"].tags  # replaces the built-in one
    assert [c.slug for c in companies.ats["lever"]][-1] == "quxlabs"
    globex = next(c for c in companies.ats["workday"] if c.slug == "globex")
    assert (globex.dc, globex.site) == ("wd3", "Globex_Careers")


def test_the_companies_template_adds_nothing_as_it_is(write_user_file, user_files):
    built_in = load_companies_config(user_files)
    write_user_file("companies.yaml", template("companies.yaml"))

    assert load_companies_config(user_files) == built_in


def test_the_matching_examples_are_a_valid_override(write_user_file, user_files):
    write_user_file("matching.yaml", uncommented("matching.yaml"))

    rubric = load_rubric(user_files)

    assert rubric.version == 2
    assert rubric.output_language == "English"
    assert rubric.weights["compensation"] == 0.5
    assert rubric.criteria["seniority_fit"].scale[1].startswith("Noticeably off, a gap")


def test_the_cv_template_is_a_valid_cv():
    cv = build_cv_source(yaml.safe_load(template("cv.yaml")))

    assert cv.header.name == "Sam Moreau"
    assert [job.id for job in cv.experience][0] == "tailspin-health"

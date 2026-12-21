from importlib.resources import files
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from jobfinder import CompaniesConfig, Config, load_companies_config, load_config
from jobfinder.config import build_companies_config, build_config
from jobfinder.errors import ConfigError
from jobfinder.user_files import UserFiles

# ---------------------------------------------------------------------
# Configuration loading
# ---------------------------------------------------------------------


def test_load_config_returns_config_instance(config_file, user_files):
    config = load_config(user_files)

    assert isinstance(config, Config)


def test_load_config_reads_all_sections(config_file, user_files):
    config = load_config(user_files)

    assert [(ats.name, ats.endpoint) for ats in config.ats] == [
        ("greenhouse", "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    ]

    assert config.http.timeout_s == 20
    assert config.http.max_async_requests == 5
    assert config.http.retry.number == 5
    assert config.http.retry.backoff_factor == 1.0
    assert config.http.retry.respect_retry_after_header is True
    assert config.http.retry.status_forcelist == [429, 500, 502, 503, 504]

    assert config.search.locations == ["Paris", "London"]
    assert config.search.title_keywords == ["Engineer", "Python"]

    assert config.storage.storage_type == "sqlite"

    assert config.llm.client.provider == "openrouter"
    assert config.llm.client.model == "some/model"
    assert config.llm.service.max_async_requests == 5


def test_load_config_accepts_empty_ats(valid_config_data):
    valid_config_data["ats"] = []

    config = Config.model_validate(valid_config_data)

    assert config.ats == []


def test_load_config_rejects_empty_locations(valid_config_data):
    valid_config_data["search"]["locations"] = []

    with pytest.raises(ValidationError) as exc_info:
        Config.model_validate(valid_config_data)

    assert exc_info.value.errors()[0]["type"] == "too_short"


# ---------------------------------------------------------------------
# YAML parsing
# ---------------------------------------------------------------------


def test_invalid_yaml_raises_error(write_user_file, user_files):
    write_user_file("config.yaml", "ats: [invalid\nhttp: {")

    with pytest.raises(ConfigError, match="not valid YAML") as raised:
        load_config(user_files)

    assert isinstance(raised.value.__cause__, yaml.YAMLError)


# ---------------------------------------------------------------------
# Required fields
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_field",
    ["ats", "http", "storage", "llm", "cv"],
)
def test_missing_top_level_field_raises_validation_error(
    valid_config_data,
    missing_field,
):
    del valid_config_data[missing_field]

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


@pytest.mark.parametrize(
    ("section", "field"),
    [
        ("http", "timeout_s"),
        ("http", "retry"),
        ("search", "locations"),
        ("search", "title_keywords"),
        ("storage", "type"),
        ("llm", "client"),
        ("llm", "service"),
    ],
)
def test_missing_required_field_raises_validation_error(
    valid_config_data,
    section,
    field,
):
    del valid_config_data[section][field]

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


def test_missing_ats_name_raises_validation_error(valid_config_data):
    del valid_config_data["ats"][0]["name"]

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


def test_missing_ats_endpoint_raises_validation_error(valid_config_data):
    del valid_config_data["ats"][0]["endpoint"]

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


# ---------------------------------------------------------------------
# Unknown fields
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("section", "unknown_field"),
    [
        ("http", "unknown_option"),
        ("search", "unknown_option"),
        ("storage", "unknown_option"),
        ("llm", "unknown_option"),
    ],
)
def test_unknown_field_raises_validation_error(
    valid_config_data,
    section,
    unknown_field,
):
    valid_config_data[section][unknown_field] = True

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


def test_unknown_ats_field_raises_validation_error(valid_config_data):
    valid_config_data["ats"][0]["unknown_option"] = True

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


# ---------------------------------------------------------------------
# HTTP validation
# ---------------------------------------------------------------------


@pytest.mark.parametrize("timeout_s", [0, -1, -0.5])
def test_non_positive_timeout_is_rejected(valid_config_data, timeout_s):
    valid_config_data["http"]["timeout_s"] = timeout_s

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


@pytest.mark.parametrize("max_async_requests", [0, -1, -5])
def test_non_positive_max_async_requests_is_rejected(
    valid_config_data,
    max_async_requests,
):
    # 0 would make every request wait forever for a free slot
    valid_config_data["http"]["max_async_requests"] = max_async_requests

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


@pytest.mark.parametrize("max_async_requests", [0, -1])
def test_non_positive_llm_max_async_requests_is_rejected(
    valid_config_data,
    max_async_requests,
):
    valid_config_data["llm"]["service"]["max_async_requests"] = max_async_requests

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


@pytest.mark.parametrize("retries", [-1, -5])
def test_negative_retries_are_rejected(valid_config_data, retries):
    valid_config_data["http"]["retry"]["number"] = retries

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


def test_max_async_requests_defaults_to_five(valid_config_data):
    del valid_config_data["http"]["max_async_requests"]

    config = Config.model_validate(valid_config_data)

    assert config.http.max_async_requests == 5


def test_zero_retries_is_allowed(valid_config_data):
    valid_config_data["http"]["retry"]["number"] = 0

    config = Config.model_validate(valid_config_data)

    assert config.http.retry.number == 0


def test_fractional_retries_are_rejected(valid_config_data):
    valid_config_data["http"]["retry"]["number"] = 1.5

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


# ---------------------------------------------------------------------
# Storage validation
# ---------------------------------------------------------------------


@pytest.mark.parametrize("storage_type", ["postgresql", "unknown"])
def test_unsupported_storage_type_is_rejected(
    valid_config_data,
    storage_type,
):
    valid_config_data["storage"]["type"] = storage_type

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


def test_storage_type_alias_is_available_as_storage_type(valid_config_data):
    config = Config.model_validate(valid_config_data)

    assert config.storage.storage_type == "sqlite"


@pytest.mark.parametrize(
    "storage",
    [
        {"type": "sqlite", "path": "a.db"},
        {"type": "sqlite", "data_dir": "data"},
        {"type": "sqlite", "path": "a.db", "data_dir": "data"},
        {"type": "json", "data_dir": "data"},
    ],
)
def test_storage_options_must_match_the_storage_type(valid_config_data, storage):
    valid_config_data["storage"] = storage

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


# ---------------------------------------------------------------------
# CV format
# ---------------------------------------------------------------------


def test_the_cv_format_is_read(valid_config_data):
    cv = Config.model_validate(valid_config_data).cv

    assert (cv.max_pages, cv.language) == (2, "en")
    assert cv.sections == ["summary", "experience", "skills"]


def test_the_cv_goes_to_the_downloads_unless_a_directory_is_named(valid_config_data):
    assert Config.model_validate(valid_config_data).cv.output_dir is None

    valid_config_data["cv"]["output_dir"] = "~/Documents/CV"

    assert Config.model_validate(valid_config_data).cv.output_dir == Path(
        "~/Documents/CV"
    )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("max_pages", 0),
        ("sections", []),
        ("sections", ["summary", "hobbies"]),  # not a section of a CV
        ("language", "de"),
    ],
)
def test_an_invalid_cv_format_is_rejected(valid_config_data, key, value):
    valid_config_data["cv"][key] = value

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


def test_a_cv_section_listed_twice_is_rejected(valid_config_data):
    valid_config_data["cv"]["sections"] = ["skills", "summary", "skills"]

    with pytest.raises(ValidationError, match="listed more than once: skills"):
        Config.model_validate(valid_config_data)


# ---------------------------------------------------------------------
# Type validation
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("search", "locations", "Paris"),
        ("http", "timeout_s", "invalid"),
        ("http", "max_async_requests", "invalid"),
        ("llm", "client", "invalid"),
    ],
)
def test_invalid_field_type_is_rejected(
    valid_config_data,
    section,
    field,
    value,
):
    valid_config_data[section][field] = value

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


def test_invalid_ats_list_type_is_rejected(valid_config_data):
    valid_config_data["ats"] = "greenhouse"

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


def test_invalid_location_item_type_is_rejected(valid_config_data):
    valid_config_data["search"]["locations"] = ["Paris", 123]

    with pytest.raises(ValidationError):
        Config.model_validate(valid_config_data)


# ---------------------------------------------------------------------
# Defaults and user overrides
# ---------------------------------------------------------------------

# the built-in values are those of tests/fixtures/defaults/config.yaml
SEARCH = {"locations": ["Paris"], "title_keywords": ["Engineer"]}


@pytest.fixture
def adapters():
    return {
        "greenhouse",
        "ashbyhq",
        "eightfold",
        "homerun",
        "lever",
        "smartrecruiters",
        "teamtailor",
        "welcomekit",
        "workable",
        "workday",
    }


def test_build_config_without_overrides_is_the_built_in_config(adapters):
    config = build_config()

    assert config.search is None
    assert config.llm.client.model == "test/model"
    assert {ats.name for ats in config.ats} == adapters


def test_build_config_merges_the_overrides_key_by_key():
    config = build_config({"http": {"retry": {"number": 1}}})

    assert config.http.retry.number == 1
    assert config.http.retry.backoff_factor == 1.0
    assert config.http.timeout_s == 20


def test_build_config_raises_the_validation_error():
    with pytest.raises(ValidationError):
        build_config({"http": {"timeout_s": 0}})


def test_there_is_no_search_by_default(write_user_file, user_files):
    write_user_file("config.yaml", {"http": {"timeout_s": 7}})

    assert load_config(user_files).search is None


def test_the_defaults_and_the_search_make_a_valid_config(
    write_user_file, user_files, adapters
):
    write_user_file("config.yaml", {"search": SEARCH})

    config = load_config(user_files)

    assert {ats.name for ats in config.ats} == adapters
    assert config.storage.storage_type == "sqlite"
    assert config.search.locations == ["Paris"]
    assert config.search.exclude_keywords == []


def test_the_user_file_overrides_only_what_it_sets(write_user_file, user_files):
    write_user_file("config.yaml", {"search": SEARCH, "http": {"timeout_s": 7}})

    config = load_config(user_files)

    assert config.http.timeout_s == 7
    assert config.http.retry.number == 5
    assert config.http.max_async_requests == 5
    assert config.llm.client.provider == "openrouter"


def test_the_user_lists_replace_the_default_ones(write_user_file, user_files):
    write_user_file(
        "config.yaml",
        {
            "search": SEARCH,
            "http": {"retry": {"status_forcelist": [503]}},
        },
    )

    config = load_config(user_files)

    assert config.http.retry.status_forcelist == [503]
    assert config.http.retry.number == 5


def test_an_unknown_key_in_the_user_file_is_rejected(write_user_file, user_files):
    write_user_file("config.yaml", {"search": {**SEARCH, "locatons": ["Paris"]}})

    with pytest.raises(ConfigError, match="search.locatons") as raised:
        load_config(user_files)

    assert isinstance(raised.value.__cause__, ValidationError)


def test_an_invalid_value_in_the_user_file_is_rejected(write_user_file, user_files):
    write_user_file("config.yaml", {"search": SEARCH, "http": {"timeout_s": 0}})

    with pytest.raises(ConfigError, match="http.timeout_s"):
        load_config(user_files)


def test_a_config_error_names_the_file(write_user_file, user_files):
    path = write_user_file("companies.yaml", {"ats": "nope"})

    with pytest.raises(ConfigError, match="is invalid") as raised:
        load_companies_config(user_files)

    assert str(path) in str(raised.value)


def test_an_unreadable_file_is_a_config_error(user_config_dir, user_files, monkeypatch):
    (user_config_dir / "config.yaml").write_bytes("city: Zoé".encode("cp1252"))
    monkeypatch.setattr("jobfinder.file_io.locale.getencoding", lambda: "ascii")

    with pytest.raises(ConfigError, match="cannot be read") as raised:
        load_config(user_files)

    assert str(user_files.config_path) in str(raised.value)


def test_the_config_directory_can_be_given_explicitly(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "config.yaml").write_text(
        yaml.safe_dump({"search": SEARCH, "http": {"timeout_s": 3}}), encoding="utf-8"
    )

    assert load_config(UserFiles.locate(str(other))).http.timeout_s == 3


def test_the_user_file_is_read_whatever_its_encoding(user_config_dir, user_files):
    text = yaml.safe_dump(
        {"search": {"locations": ["Zürich"], "title_keywords": ["Engineer"]}}
    )
    (user_config_dir / "config.yaml").write_bytes(text.encode("utf-16"))

    assert load_config(user_files).search.locations == ["Zürich"]


def test_the_config_template_written_by_init_makes_a_valid_config(
    write_user_file, user_files
):
    template = files("jobfinder.templates").joinpath("config.yaml").read_text("utf-8")
    write_user_file("config.yaml", template)

    config = load_config(
        user_files
    )  # valid as it is, whether its examples are on or off

    assert config.ats


# ---------------------------------------------------------------------
# Companies
# ---------------------------------------------------------------------


def test_build_companies_config_without_overrides_is_the_built_in_list():
    companies = build_companies_config()

    assert [c.slug for c in companies.ats["greenhouse"]] == ["atek", "adyen", "initech"]
    assert [c.slug for c in companies.ats["lever"]] == ["pigment"]


def test_load_companies_config_returns_the_defaults_without_user_companies(
    write_user_file, user_files
):
    write_user_file("companies.yaml", "# nothing yet\n")

    companies = load_companies_config(user_files)

    assert companies == build_companies_config()


def test_user_companies_are_added_to_the_defaults(write_user_file, user_files):
    write_user_file(
        "companies.yaml",
        {
            "ats": {
                "greenhouse": [{"name": "Foo", "slug": "foo", "tags": ["fintech"]}],
                "lever": [{"name": "Bar", "slug": "bar"}],
            }
        },
    )
    default = build_companies_config()

    companies = load_companies_config(user_files)

    greenhouse = {c.slug: c for c in companies.ats["greenhouse"]}
    assert greenhouse["foo"].tags == ["fintech"]
    assert set(greenhouse) == {c.slug for c in default.ats["greenhouse"]} | {"foo"}
    assert "bar" in {c.slug for c in companies.ats["lever"]}
    assert len(companies.ats["ashbyhq"]) == len(default.ats["ashbyhq"])


def test_a_user_company_replaces_the_default_one_with_the_same_slug(
    write_user_file, user_files
):
    write_user_file(
        "companies.yaml",
        {"ats": {"greenhouse": [{"name": "Renamed", "slug": "atek", "tags": ["x"]}]}},
    )

    companies = load_companies_config(user_files)

    [atek] = [c for c in companies.ats["greenhouse"] if c.slug == "atek"]
    assert (atek.name, atek.tags) == ("Renamed", ["x"])


def test_user_companies_can_come_with_a_new_ats(write_user_file, user_files):
    write_user_file(
        "companies.yaml", {"ats": {"new_ats": [{"name": "Foo", "slug": "foo"}]}}
    )

    companies = load_companies_config(user_files)

    assert [c.slug for c in companies.ats["new_ats"]] == ["foo"]


def test_company_tags_default_to_empty():
    companies = CompaniesConfig.model_validate(
        {"ats": {"greenhouse": [{"name": "Foo", "slug": "foo"}]}}
    )

    assert companies.ats["greenhouse"][0].tags == []


@pytest.mark.parametrize(
    "company",
    [
        {"slug": "foo"},
        {"name": "Foo"},
        {"name": "Foo", "slug": "foo", "unknown_option": True},
        "Foo",
    ],
)
def test_an_invalid_company_is_rejected(company):
    with pytest.raises(ValidationError):
        CompaniesConfig.model_validate({"ats": {"greenhouse": [company]}})


@pytest.mark.parametrize("name", ["", "   "])
def test_a_blank_ats_name_is_rejected(name):
    with pytest.raises(ValidationError):
        CompaniesConfig.model_validate({"ats": {name: []}})


def test_ats_names_are_stripped():
    companies = CompaniesConfig.model_validate({"ats": {" lever ": []}})

    assert list(companies.ats) == ["lever"]


def test_unknown_companies_key_is_rejected():
    with pytest.raises(ValidationError):
        CompaniesConfig.model_validate({"ats": {}, "other": 1})


def test_concat_gives_priority_to_the_second_config():
    first = CompaniesConfig.model_validate(
        {"ats": {"lever": [{"name": "Old", "slug": "a"}, {"name": "B", "slug": "b"}]}}
    )
    second = CompaniesConfig.model_validate(
        {"ats": {"lever": [{"name": "New", "slug": "a"}], "greenhouse": []}}
    )

    merged = CompaniesConfig.concat(first, second)

    assert [(c.slug, c.name) for c in merged.ats["lever"]] == [("a", "New"), ("b", "B")]
    assert merged.ats["greenhouse"] == []


def test_concat_does_not_modify_its_inputs():
    first = CompaniesConfig.model_validate(
        {"ats": {"lever": [{"name": "A", "slug": "a"}]}}
    )
    second = CompaniesConfig.model_validate(
        {"ats": {"lever": [{"name": "B", "slug": "b"}]}}
    )

    CompaniesConfig.concat(first, second)

    assert [c.slug for c in first.ats["lever"]] == ["a"]
    assert [c.slug for c in second.ats["lever"]] == ["b"]


# ---------------------------------------------------------------------
# Missing user files
# ---------------------------------------------------------------------


def test_a_non_mapping_user_file_is_a_config_error(write_user_file, user_files):
    write_user_file("config.yaml", "- a\n- list\n")

    with pytest.raises(ConfigError, match="expected 'key: value' pairs"):
        load_config(user_files)


def test_loading_without_user_files_is_silent_and_gives_the_defaults(
    user_files, caplog
):
    with caplog.at_level("WARNING"):
        config = load_config(user_files)
        companies = load_companies_config(user_files)

    assert caplog.records == []
    assert config.search is None
    assert companies == build_companies_config()


# ---------------------------------------------------------------------
# search.countries
# ---------------------------------------------------------------------


def test_no_countries_is_the_default(write_user_file, user_files):
    write_user_file("config.yaml", {"search": SEARCH})

    assert load_config(user_files).search.countries == []


def test_countries_are_kept_as_written(write_user_file, user_files):
    write_user_file(
        "config.yaml", {"search": {**SEARCH, "countries": ["France", "south korea"]}}
    )

    assert load_config(user_files).search.countries == ["France", "south korea"]


def test_an_unknown_country_fails_at_startup_naming_the_key_and_the_country(
    write_user_file, user_files
):
    write_user_file("config.yaml", {"search": {**SEARCH, "countries": ["Narnia"]}})

    with pytest.raises(ConfigError, match=r"search\.countries.*Narnia"):
        load_config(user_files)


def test_countries_must_be_a_list(write_user_file, user_files):
    write_user_file("config.yaml", {"search": {**SEARCH, "countries": "France"}})

    with pytest.raises(ConfigError, match=r"search\.countries"):
        load_config(user_files)

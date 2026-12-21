"""The countries of `search.countries`: one name written by the user, the form each
ATS wants (see the docstring of `jobfinder.countries`)."""

import pytest

from jobfinder.countries import Country, fold, resolve_countries, resolve_country

# ---------------------------------------------------------------------
# fold
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "folded"),
    [
        ("France", "france"),
        ("  South   Korea ", "south korea"),
        ("Türkiye", "turkiye"),
        ("Côte d'Ivoire", "cote d'ivoire"),
    ],
)
def test_fold_ignores_case_accents_and_extra_spaces(text, folded):
    assert fold(text) == folded


# ---------------------------------------------------------------------
# resolve_country
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("written", "alpha_2", "name"),
    [
        ("France", "FR", "France"),
        ("france", "FR", "France"),
        ("South Korea", "KR", "South Korea"),  # pycountry says "Korea, Republic of"
        ("Vietnam", "VN", "Vietnam"),  # "Viet Nam"
        ("Czech Republic", "CZ", "Czechia"),  # official name of pycountry
        ("United States", "US", "United States"),
        ("United Kingdom", "GB", "United Kingdom"),
    ],
)
def test_a_country_is_found_by_its_english_name(written, alpha_2, name):
    country = resolve_country(written)

    assert (country.alpha_2, country.name) == (alpha_2, name)


@pytest.mark.parametrize(
    ("written", "alpha_2"),
    [("Russia", "RU"), ("Turkey", "TR"), ("UK", "GB"), ("Ivory Coast", "CI")],
)
def test_the_aliases_of_the_house_name_the_countries_pycountry_does_not(
    written, alpha_2
):
    assert resolve_country(written).alpha_2 == alpha_2


@pytest.mark.parametrize("written", ["FR", "fr", "FRA"])
def test_a_code_is_the_same_country_as_its_name(written):
    assert resolve_country(written) == resolve_country("France")


def test_a_country_holds_every_spelling_a_workday_tenant_may_use():
    names = resolve_country("United States").names

    assert {"united states", "united states of america"} <= names


def test_a_country_holds_the_spellings_of_turkey_with_and_without_the_accents():
    assert {"turkey", "turkiye"} <= resolve_country("Türkiye").names


def test_the_spellings_are_folded():
    names = resolve_country("France").names

    assert all(name == fold(name) for name in names)


def test_an_unknown_country_is_named_and_the_message_says_how_to_write_it():
    with pytest.raises(ValueError, match=r"'Narnia'.*English name.*South Korea"):
        resolve_country("Narnia")


@pytest.mark.parametrize("written", ["", "  "])
def test_an_empty_country_is_refused(written):
    with pytest.raises(ValueError, match="English name"):
        resolve_country(written)


def test_korea_alone_is_refused_because_it_is_two_countries():
    with pytest.raises(ValueError, match="Korea"):
        resolve_country("Korea")


# ---------------------------------------------------------------------
# resolve_countries
# ---------------------------------------------------------------------


def test_the_countries_come_in_the_order_written():
    assert [c.alpha_2 for c in resolve_countries(["France", "Belgium"])] == [
        "FR",
        "BE",
    ]


def test_a_country_written_twice_is_asked_once():
    assert [c.alpha_2 for c in resolve_countries(["France", "FR", "france"])] == ["FR"]


def test_no_country_is_no_filter():
    assert resolve_countries([]) == ()


def test_every_unknown_country_is_named_at_once():
    with pytest.raises(ValueError, match="Narnia") as raised:
        resolve_countries(["France", "Narnia", "Mordor"])

    assert "Mordor" in str(raised.value)


def test_the_result_is_hashable_and_immutable():
    country = resolve_countries(["France"])[0]

    assert isinstance(country, Country)
    assert hash(country)
    with pytest.raises(AttributeError):
        country.name = "x"  # type: ignore[misc]

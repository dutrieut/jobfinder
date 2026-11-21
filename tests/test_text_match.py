import pytest

from jobfinder.text_match import terms_pattern


def matches(terms, text) -> bool:
    pattern = terms_pattern(terms)
    return pattern is not None and pattern.search(text) is not None


def test_a_term_matches_a_whole_word_whatever_its_case():
    assert matches(["python"], "Senior PYTHON developer")
    assert not matches(["go"], "Google Cloud")


def test_any_of_the_terms_matches():
    assert matches(["django", "flask"], "Built with Flask")


def test_terms_with_special_characters_match_literally():
    assert matches(["C++"], "Modern C++ and Rust")
    assert matches([".NET"], "a .NET backend")
    assert not matches(["C++"], "C programming")


def test_several_words_match_as_a_phrase():
    assert matches(["machine learning"], "Applied Machine Learning team")
    assert not matches(["machine learning"], "machine and learning")


@pytest.mark.parametrize("terms", [[], [""], ["  "]])
def test_no_term_gives_no_pattern(terms):
    assert terms_pattern(terms) is None

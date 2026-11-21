"""Matching of whole words, shared by the filters of the search and the queries
on the stored jobs."""

import re
from collections.abc import Iterable


def terms_pattern(terms: Iterable[str]) -> re.Pattern[str] | None:
    """Whole-word, case-insensitive pattern matching any of `terms`.
    Returns None when there is no term: an empty alternation would match everything."""
    alternatives = [
        rf"(?<!\w){re.escape(term)}(?!\w)" for term in map(str.strip, terms) if term
    ]
    return re.compile("|".join(alternatives), re.IGNORECASE) if alternatives else None

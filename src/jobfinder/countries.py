"""The countries of `search.countries`.

The user writes the English name of a country (`France`, `South Korea`); a code
(`FR`) is understood too and becomes the same `Country`. Each ATS wants its own
form of it (checked on the real endpoints, hence a `Country` that holds them all):

* SmartRecruiters: the alpha-2 code in lower case, `country=fr` (`FR`, `France` and
  `fra` give no job at all);
* Eightfold: the English name, `location=South Korea` (a free text it reads loosely:
  `UK`, `Korea` and `FR` work, but a name is the safest);
* Workday: no parameter by name, the id of the value of the country facet whose
  descriptor is the country, written as the tenant likes (`United States of
  America`, `Türkiye`...): `Country.names` holds every spelling to compare it with.

`pycountry` is slow to load: it is imported by the functions that need it only.
"""

from collections.abc import Iterable
from dataclasses import dataclass

# what `pycountry` does not know under its common name (`lookup` is tried second);
# keys are folded (see `fold`). Complete it when a country is refused for no reason.
_ALIASES = {
    "ivory coast": "CI",
    "russia": "RU",
    "turkey": "TR",
    "uk": "GB",
    "usa": "US",
}


@dataclass(frozen=True, slots=True)
class Country:
    alpha_2: str  # "KR": SmartRecruiters takes it in lower case
    name: str  # "South Korea": the common English name, what Eightfold gets
    names: frozenset[str]  # every spelling, folded: what a Workday facet may say


def fold(text: str) -> str:
    """A name to compare: case and accents ignored, one space between the words."""
    raise NotImplementedError


def resolve_country(text: str) -> Country:
    """The `Country` the user means by its English name, an alias (`Russia`) or a
    code. Raises a ValueError telling how to write it when it is unknown."""
    raise NotImplementedError


def resolve_countries(texts: Iterable[str]) -> tuple[Country, ...]:
    """Every country in the order written, each one once; a ValueError naming all
    the unknown ones at once."""
    if not (texts := list(texts)):
        return ()
    raise NotImplementedError

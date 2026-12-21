"""The countries of `search.countries`.

The user writes the English name of a country (`France`, `South Korea`); a code
(`FR`) is understood too and becomes the same `Country`. Each ATS wants its own
form of it (checked on the real endpoints, hence a `Country` that holds them all):

* SmartRecruiters: the alpha-2 code in lower case, `country=fr` (`FR`, `France` and
  `fra` give no job at all);
* Eightfold: the English name, `location=South Korea` (a free text it reads loosely:
  `UK`, `Korea` and `FR` work, but a name is the safest);
* Workday: no parameter by name, the id of the value of the country facet whose
  descriptor is the country. The tenants write the ISO names of `pycountry`
  (`Korea, Republic of`, `Russian Federation`, `Türkiye`, `Czechia`, `United States of
  America`, seen on 14 tenants) or a common one (`Vietnam`, `Taiwan`): `Country.names`
  holds the folded `name`, `common_name` and `official_name` of `pycountry`, and the
  aliases of the house, to compare with the descriptor.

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
    code. Raises a ValueError telling how to write it when it is unknown.

    `_ALIASES` first (folded text), then `pycountry.countries.lookup`; `name` is the
    `common_name` of pycountry when it has one, else its `name`."""
    raise NotImplementedError


def resolve_countries(texts: Iterable[str]) -> tuple[Country, ...]:
    """Every country in the order written, each one once; a ValueError naming all
    the unknown ones at once."""
    if not (texts := list(texts)):
        return ()
    raise NotImplementedError

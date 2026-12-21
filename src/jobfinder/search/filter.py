"""The filter of the search: what a job must show to be stored."""

from collections.abc import Iterable

from jobfinder.models import Job
from jobfinder.text_match import terms_pattern


class SearchFilter:
    """A term left empty does not filter: no `locations` accepts every place."""

    def __init__(
        self,
        locations: Iterable[str] = (),
        title_keywords: Iterable[str] = (),
        exclude_keywords: Iterable[str] = (),
    ):
        self._location_pattern = terms_pattern(locations)
        self._title_pattern = terms_pattern(title_keywords)
        self._exclude_pattern = terms_pattern(exclude_keywords)

    def prefilter_title(self, job: Job) -> bool:
        """What the title alone settles, whatever the place: the job is out if its
        title is missing, lacks the keywords or has an excluded one."""
        if not job.title:
            return False
        if self._title_pattern and not self._title_pattern.search(job.title):
            return False
        return not (self._exclude_pattern and self._exclude_pattern.search(job.title))

    def keep(self, job: Job) -> bool:
        if not (job.location and self.prefilter_title(job)):
            return False
        return not self._location_pattern or bool(
            self._location_pattern.search(job.location)
        )

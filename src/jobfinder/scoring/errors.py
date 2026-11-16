from jobfinder.errors import JobfinderError


class ScorerSetupError(JobfinderError):
    """The scorer cannot be built; the message lists what to fix, one per line."""

    def report(self) -> str:
        return f"Cannot score:\n{self}"

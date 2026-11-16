from pydantic import ValidationError


class JobfinderError(Exception):
    """An error the user can fix: the message says what is wrong and how to fix it.

    Raised wherever it is detected, never turned into an exit there: the CLI prints
    `report()` and exits, the TUI shows `str(exc)` in a notification.
    """

    def report(self) -> str:
        """The text printed by the CLI before it exits."""
        return str(self)


class ConfigError(JobfinderError):
    """A configuration file is invalid or unreadable."""


def validation_message(exc: ValidationError) -> str:
    """One line per problem: where it is, and what is wrong."""
    lines = []
    for error in exc.errors():
        where = ".".join(str(part) for part in error["loc"]) or "(top level)"
        lines.append(f"  {where}: {error['msg']}")
    return "\n".join(lines)

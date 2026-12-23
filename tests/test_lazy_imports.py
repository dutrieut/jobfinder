import subprocess
import sys

import pytest

# slow to load, so imported by the commands that use them only
HEAVY = ["openai", "mcp", "textual", "jinja2", "playwright", "pypdf"]


def loaded(module: str) -> list[str]:
    """The heavy modules that importing `module` loads, in a fresh interpreter:
    this one has already imported them all."""
    code = (
        f"import sys, {module}; "
        f"print(' '.join(m for m in {HEAVY!r} if m in sys.modules))"
    )
    run = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    return run.stdout.split()


def test_the_cli_loads_no_heavy_module():
    # every command imports it: search or init must not pay for the others
    assert loaded("jobfinder.cli") == []


@pytest.mark.parametrize(
    ("module", "allowed"),
    [("jobfinder.mcp", "mcp"), ("jobfinder.tui", "textual")],
)
def test_an_interface_loads_only_its_own_heavy_module(module, allowed):
    assert loaded(module) == [allowed]

"""Reading the files of the application and of the user, whatever their encoding."""

import codecs
import locale
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def decode_text(raw: bytes) -> str:
    """Decode bytes, detecting the encoding as reliably as possible.

    1. BOM present: the encoding is certain (e.g. `>` in PowerShell 5.1 → UTF-16).
    2. Otherwise UTF-8, the standard on every OS.
    3. Otherwise the system's locale encoding (e.g. cp1252 on a Western Windows).
    """
    for bom, encoding in _BOMS:
        if raw.startswith(bom):
            return raw.decode(encoding)

    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass

    fallback = locale.getencoding()
    try:
        return raw.decode(fallback)
    except UnicodeDecodeError as e:
        raise UnicodeDecodeError(
            e.encoding,
            e.object,
            e.start,
            e.end,
            f"neither UTF-8 nor {fallback}: re-save the file as UTF-8",
        ) from e


def read_yaml(from_: Path | bytes) -> Any:
    """Read a YAML file regardless of its encoding. Expands `~` in the path."""
    if isinstance(from_, Path):
        from_ = from_.expanduser().read_bytes()
    return yaml.safe_load(decode_text(from_))


def read_text(from_: Path | bytes) -> str:
    """Read a text file regardless of its encoding. Expands `~` in the path."""
    if isinstance(from_, Path):
        from_ = from_.expanduser().read_bytes()
    return decode_text(from_)


def read_default(name: str) -> Any:
    """A YAML file embedded in the application, in `jobfinder/defaults/`."""
    return read_yaml(files("jobfinder.defaults").joinpath(name).read_bytes())

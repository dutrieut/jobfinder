import codecs
from pathlib import Path

import pytest

from jobfinder.file_io import decode_text, read_default, read_text, read_yaml

TEXT = "city: Zürich\n"


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(codecs.BOM_UTF8 + TEXT.encode("utf-8"), id="utf-8-bom"),
        pytest.param(TEXT.encode("utf-16"), id="utf-16"),
        pytest.param(codecs.BOM_UTF16_BE + TEXT.encode("utf-16-be"), id="utf-16-be"),
        pytest.param(TEXT.encode("utf-32"), id="utf-32"),
    ],
)
def test_a_text_with_a_bom_is_decoded_with_it(raw):
    assert decode_text(raw) == TEXT


def test_utf8_without_bom_is_decoded():
    assert decode_text(TEXT.encode("utf-8")) == TEXT


def test_the_locale_encoding_is_the_fallback(monkeypatch):
    monkeypatch.setattr("jobfinder.file_io.locale.getencoding", lambda: "cp1252")

    assert decode_text(TEXT.encode("cp1252")) == TEXT


def test_an_undecodable_text_says_how_to_fix_it(monkeypatch):
    monkeypatch.setattr("jobfinder.file_io.locale.getencoding", lambda: "ascii")

    with pytest.raises(UnicodeDecodeError, match="re-save the file as UTF-8"):
        decode_text(TEXT.encode("cp1252"))


def test_read_yaml_accepts_bytes():
    assert read_yaml(TEXT.encode("utf-8")) == {"city": "Zürich"}


def test_read_yaml_accepts_a_path_whatever_its_encoding(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_bytes(TEXT.encode("utf-16"))

    assert read_yaml(path) == {"city": "Zürich"}


def test_read_yaml_expands_the_home_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / "a.yaml").write_text("a: 1", encoding="utf-8")

    assert read_yaml(Path("~/a.yaml")) == {"a": 1}


def test_an_empty_document_is_none():
    assert read_yaml(b"") is None
    assert read_yaml(b"# only a comment\n") is None


def test_read_text_decodes_a_path_whatever_its_encoding(tmp_path):
    path = tmp_path / "profile.md"
    path.write_bytes(TEXT.encode("utf-16"))

    assert read_text(path) == TEXT


def test_read_text_accepts_bytes():
    assert read_text(TEXT.encode("utf-8")) == TEXT


@pytest.mark.parametrize("ending", ["\r\n", "\r"])
def test_read_text_gives_the_same_text_whatever_the_line_endings(ending):
    assert read_text(f"a{ending}b{ending}".encode()) == "a\nb\n"


def test_read_default_reads_the_built_in_files():
    # the tests' description of them: see the `builtin_files` fixture
    assert read_default("config.yaml")["llm"]["client"]["model"] == "test/model"

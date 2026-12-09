from pathlib import Path

from jobfinder.cv.output import file_name, output_dir


def test_the_cv_goes_to_the_downloads_by_default(downloads_dir):
    assert output_dir(None) == downloads_dir


def test_a_configured_directory_is_used_with_its_home_expanded():
    assert output_dir(Path("~/cvs")) == Path.home() / "cvs"


def test_the_file_is_named_after_the_company_and_the_posting():
    assert file_name("acme", "4012") == "cv-acme-4012.pdf"


def test_the_file_name_keeps_only_safe_characters():
    assert file_name("acme", "a/b:c d") == "cv-acme-a-b-c-d.pdf"
    assert file_name("Click House", "Sr. Engineer (Remote)") == (
        "cv-Click-House-Sr.-Engineer-Remote.pdf"
    )

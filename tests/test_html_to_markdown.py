import pytest

from jobfinder.utils import html_to_markdown


@pytest.mark.parametrize("raw", [None, "", "<p></p>", "  <div> </div> "])
def test_nothing_gives_an_empty_string(raw):
    assert html_to_markdown(raw) == ""


def test_headings_and_paragraphs():
    raw = "<h2>Role</h2><p>First</p><p>Second</p>"

    assert html_to_markdown(raw) == "## Role\n\nFirst\n\nSecond"


def test_emphasis_code_and_links():
    raw = '<p><strong>Bold</strong> <em>soft</em> <code>x = 1</code> <a href="https://e.io/a">go</a></p>'

    assert html_to_markdown(raw) == "**Bold** *soft* `x = 1` [go](https://e.io/a)"


def test_lists_can_be_nested_and_ordered():
    raw = (
        "<ul><li>One<ul><li>Nested</li></ul></li><li>Two</li></ul>"
        "<ol><li>A</li><li>B</li></ol>"
    )

    assert html_to_markdown(raw) == "- One\n  - Nested\n- Two\n\n1. A\n2. B"


def test_line_breaks_quotes_rules_and_code_blocks():
    raw = "<p>a<br>b</p><blockquote>Quoted</blockquote><hr><pre>x\n  y</pre>"

    assert html_to_markdown(raw) == "a  \nb\n\n> Quoted\n\n---\n\n```\nx\n  y\n```"


def test_asterisks_and_underscores_of_the_text_are_escaped():
    assert html_to_markdown("<p>2 * 3 = a_b [x] &lt;tag&gt;</p>") == (
        r"2 \* 3 = a\_b [x] <tag>"
    )


def test_tables_become_markdown_tables():
    raw = "<table><tr><th>a</th><th>b</th></tr><tr><td>1</td><td>2</td></tr></table>"

    assert html_to_markdown(raw) == "| a | b |\n| --- | --- |\n| 1 | 2 |"


def test_newlines_between_tags_are_kept_as_soft_breaks():
    assert html_to_markdown("<p>Hello\n   <b>world</b>\n</p>") == "Hello\n**world**"

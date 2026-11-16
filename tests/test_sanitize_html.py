import pytest

from jobfinder.utils import sanitize_html


@pytest.mark.parametrize("raw", [None, "", "   ", "<p></p>", "<script>x()</script>"])
def test_nothing_left_gives_none(raw):
    assert sanitize_html(raw) is None


def test_formatting_tags_are_kept():
    raw = "<h2>Role</h2><p>Hello <strong>world</strong></p><ul><li>One</li></ul>"

    assert sanitize_html(raw) == raw


def test_scripts_and_styles_are_dropped_with_their_content():
    raw = "<p>Hi</p><script>alert(1)</script><style>p{color:red}</style>"

    assert sanitize_html(raw) == "<p>Hi</p>"


def test_attributes_and_event_handlers_are_removed():
    raw = '<p style="color:red" onclick="x()" class="a">Hi</p>'

    assert sanitize_html(raw) == "<p>Hi</p>"


def test_unknown_tags_are_unwrapped():
    assert sanitize_html("<font color=red>Hi</font> <img src=x onerror=y()>") == "Hi"


def test_http_links_are_kept_and_open_in_a_new_tab():
    cleaned = sanitize_html('<a href="https://example.com/a?b=1" onclick="x()">go</a>')

    assert cleaned == (
        '<a href="https://example.com/a?b=1" rel="noopener noreferrer nofollow" '
        'target="_blank">go</a>'
    )


@pytest.mark.parametrize(
    "href", ["javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,x", "//x"]
)
def test_dangerous_links_lose_their_href(href):
    assert sanitize_html(f'<a href="{href}">go</a>') == "<a>go</a>"


def test_escaped_html_is_unescaped_on_request():
    raw = "&lt;p&gt;Hello &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;"

    assert sanitize_html(raw, unescape=True) == "<p>Hello <b>world</b></p>"


def test_text_is_not_executable_after_sanitizing_twice():
    once = sanitize_html(
        '<p>a &lt;script&gt;x&lt;/script&gt;</p><a href="javascript:x">y</a>'
    )

    assert sanitize_html(once) == once
    assert "<script" not in once

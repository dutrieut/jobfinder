import html
import re
from datetime import UTC, datetime

from bs4 import BeautifulSoup
from markdownify import markdownify

# Tags kept in a job description; any other tag is removed but its content kept
_HTML_TAGS = frozenset(
    [
        "a",
        "b",
        "strong",
        "i",
        "em",
        "u",
        "p",
        "br",
        "ul",
        "ol",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "code",
        "pre",
        "hr",
        "div",
        "span",
        "sub",
        "sup",
        "table",
        "thead",
        "tbody",
        "tr",
        "td",
        "th",
    ]
)
# Tags removed along with their content
_HTML_DROPPED = [
    "script",
    "style",
    "iframe",
    "object",
    "embed",
    "form",
    "input",
    "button",
    "select",
    "textarea",
    "svg",
    "math",
    "noscript",
    "template",
    "head",
    "title",
    "meta",
    "link",
]
_LINK_SCHEMES = ("http://", "https://", "mailto:")


def parse_date(value: str | int | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, int):
        dt = datetime.fromtimestamp(value / 1000, tz=UTC)
    else:
        dt = datetime.fromisoformat(value)

    return dt.astimezone(UTC)


def sanitize_html(raw: str | None, unescape: bool = False) -> str | None:
    """The HTML of a job description reduced to safe formatting tags.

    Only the tags of `_HTML_TAGS` are kept, without attributes, except the
    http(s) and mailto links, which open in a new tab. Scripts, styles, frames,
    forms, event handlers and the like are dropped: the result can be inserted
    in a page as is. None if nothing is left.
    """
    if not raw:
        return None
    if unescape:
        raw = html.unescape(raw)
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup.find_all(_HTML_DROPPED):
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.name not in _HTML_TAGS:
            tag.unwrap()
            continue
        href = str(tag.get("href", "")).strip()
        tag.attrs = {}
        if tag.name == "a" and href.lower().startswith(_LINK_SCHEMES):
            tag.attrs = {
                "href": href,
                "target": "_blank",
                "rel": "noopener noreferrer nofollow",
            }
    cleaned = str(soup).replace("\xa0", " ").strip()
    return cleaned if soup.get_text(strip=True) else None


def html_to_markdown(raw: str | None) -> str:
    """Markdown of a job description's HTML (see `sanitize_html`).

    Headings, paragraphs, lists, emphasis, code, quotes, links, rules and
    tables are kept. Empty string if there is nothing.
    """
    if not raw:
        return ""
    return markdownify(raw, heading_style="ATX", bullets="-").strip()


_MD_ESCAPED = re.compile(r"([\\*_`\[\]<>])")


def escape_markdown(text: str) -> str:
    """The text with the characters Markdown would interpret escaped."""
    return _MD_ESCAPED.sub(r"\\\1", text)

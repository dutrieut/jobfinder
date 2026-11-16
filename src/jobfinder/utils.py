import html
import re
from datetime import UTC, datetime

from bs4 import BeautifulSoup
from bs4.element import NavigableString, PageElement, Tag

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


_MD_BLOCKS = frozenset(["p", "div", "table"])
_MD_ESCAPED = re.compile(r"([\\*_`\[\]<>])")


def escape_markdown(text: str) -> str:
    """The text with the characters Markdown would interpret escaped."""
    return _MD_ESCAPED.sub(r"\\\1", text)


def html_to_markdown(raw: str | None) -> str:
    """Markdown of a job description's HTML (see `sanitize_html`).

    Headings, paragraphs, lists, emphasis, code, quotes, links and rules are
    kept; tables become one line per row. Empty string if there is nothing.
    """
    if not raw:
        return ""
    soup = BeautifulSoup(raw, "html.parser")
    text = _md_children(soup, in_pre=False)
    text = re.sub(r"\n +\n", "\n\n", text)  # blank lines holding only spaces
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _md_children(node: Tag, *, in_pre: bool) -> str:
    return "".join(_md(child, in_pre=in_pre) for child in node.children)


def _md_list(tag: Tag) -> str:
    ordered = tag.name == "ol"
    items = []
    for number, li in enumerate(tag.find_all("li", recursive=False), start=1):
        body = _md_children(li, in_pre=False).strip()
        marker = f"{number}. " if ordered else "- "
        indent = " " * len(marker)
        items.append(marker + body.replace("\n", "\n" + indent))
    return "\n\n" + "\n".join(items) + "\n\n" if items else ""


def _md(node: PageElement, *, in_pre: bool) -> str:
    if isinstance(node, NavigableString):
        text = str(node)
        if in_pre:
            return text
        return escape_markdown(re.sub(r"\s+", " ", text))
    if not isinstance(node, Tag):
        return ""
    name = node.name
    if name == "br":
        return "  \n"
    if name == "hr":
        return "\n\n---\n\n"
    if name == "pre":
        return f"\n\n```\n{node.get_text().strip(chr(10))}\n```\n\n"
    if name in ("ul", "ol"):
        return _md_list(node)
    inner = _md_children(node, in_pre=in_pre)
    if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        return f"\n\n{'#' * int(name[1])} {inner.strip()}\n\n"
    if name in ("strong", "b"):
        return f"**{inner.strip()}**" if inner.strip() else ""
    if name in ("em", "i"):
        return f"*{inner.strip()}*" if inner.strip() else ""
    if name == "code":
        return f"`{node.get_text()}`" if node.get_text().strip() else ""
    if name == "blockquote":
        quoted = "\n".join(f"> {line}" for line in inner.strip().split("\n"))
        return f"\n\n{quoted}\n\n"
    if name == "a":
        href = node.get("href")
        return f"[{inner.strip()}]({href})" if href and inner.strip() else inner
    if name == "tr":
        cells = [
            _md_children(c, in_pre=False).strip() for c in node.find_all(["td", "th"])
        ]
        return " | ".join(cells) + "\n"
    if name in _MD_BLOCKS:
        return f"\n\n{inner.strip()}\n\n"
    return inner  # li outside a list, span, sub, sup...

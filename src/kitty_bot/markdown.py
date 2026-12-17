"""Turns Markdown into Telegram's formatting.

The result is plain text with message entities. Telegram doesn't parse it, so its special
characters need no escaping.
"""

from collections.abc import Iterable, Iterator
from typing import NamedTuple

from aiogram.types import MessageEntity
from aiogram.utils.formatting import BlockQuote, Bold, Code, Italic, Pre, Text, TextLink, sizeof
from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode

# With `html` off, a tag in the Markdown is shown as it is written.
_PARSER = MarkdownIt("commonmark", {"html": False}).enable("table")

# The longest text of one message. Telegram counts it, and entity offsets, in UTF-16 code units.
_MAX_UNITS = 4096


class FormattedText(NamedTuple):
    """The text of one message and its formatting."""

    text: str
    entities: list[MessageEntity]


def to_telegram(markdown: str) -> list[FormattedText]:
    """Turn CommonMark and tables into as many messages as needed. No text needs no message."""
    document = SyntaxTreeNode(_PARSER.parse(markdown))
    text, entities = _blocks(document, separator="\n\n").render()
    messages = []
    start = 0
    for part in _split(text):
        start = text.index(part, start)
        part_entities = _cut_out(entities, sizeof(text[:start]), sizeof(part))
        messages.append(FormattedText(part, part_entities))
        start += len(part)
    return messages


def _split(text: str) -> Iterator[str]:
    """Split a text into parts that each fit in one message. White space at a cut is lost."""
    rest = text.strip()
    while sizeof(rest) > _MAX_UNITS:
        # `ignore` drops half an emoji at the end.
        fitting = rest.encode("utf-16-le")[: _MAX_UNITS * 2].decode("utf-16-le", "ignore")
        breaks = (
            rest.rfind(separator, 0, len(fitting) + len(separator))
            for separator in ("\n\n", "\n", " ")
        )
        cut = next((place for place in breaks if place > 0), len(fitting))
        yield rest[:cut].rstrip()
        rest = rest[cut:].lstrip()
    if rest:
        yield rest


def _cut_out(entities: list[MessageEntity], start: int, size: int) -> list[MessageEntity]:
    """Give the entities of the part of a text that starts at `start`."""
    cut = []
    for entity in entities:
        first = max(entity.offset - start, 0)
        last = min(entity.offset + entity.length - start, size)
        if first < last:
            cut.append(entity.model_copy(update={"offset": first, "length": last - first}))
    return cut


def _blocks(parent: SyntaxTreeNode, *, separator: str, depth: int = 0) -> Text:
    return _join((_block(node, depth) for node in parent.children), separator)


def _block(node: SyntaxTreeNode, depth: int) -> Text:
    match node.type:
        case "heading":
            return Bold(_inline(node))
        case "paragraph":
            return _inline(node)
        case "bullet_list" | "ordered_list":
            return _list(node, depth)
        case "blockquote":
            return BlockQuote(_blocks(node, separator="\n\n"))
        case "fence" | "code_block":
            return Pre(node.content.rstrip("\n"))
        case "table":
            return _table(node)
        case "hr":
            return Text("───")
        case _:
            raise NotImplementedError(f"no Telegram formatting for a {node.type} block")


def _list(node: SyntaxTreeNode, depth: int) -> Text:
    first = int(node.attrs.get("start", 1))
    items = [
        Text(
            "  " * depth,
            f"{number}. " if node.type == "ordered_list" else "• ",
            _blocks(item, separator="\n", depth=depth + 1),
        )
        for number, item in enumerate(node.children, first)
    ]
    return _join(items, "\n")


def _table(node: SyntaxTreeNode) -> Text:
    """Write each row as lines of `header: cell`. Telegram has no tables in a text message."""
    head, *bodies = node.children
    headers = [_inline(cell) for cell in head.children[0].children]
    rows = [row for body in bodies for row in body.children]
    if not rows:
        return _join(headers, "\n")
    return _join((_row(headers, row) for row in rows), "\n\n")


def _row(headers: list[Text], row: SyntaxTreeNode) -> Text:
    cells = [(header, _inline(cell)) for header, cell in zip(headers, row.children, strict=True)]
    lines = [
        Text(Bold(header, ":"), " ", cell) if len(header) else cell
        for header, cell in cells
        if len(cell)
    ]
    return _join(lines, "\n")


def _inline(node: SyntaxTreeNode) -> Text:
    return Text(*(_span(child) for child in node.children))


def _span(node: SyntaxTreeNode) -> Text:
    match node.type:
        case "inline" | "image":
            # Telegram can't show an image inside a text, so its description stands in for it.
            return _inline(node)
        case "text":
            return Text(node.content)
        case "softbreak":
            return Text(" ")
        case "hardbreak":
            return Text("\n")
        case "strong":
            return Bold(_inline(node))
        case "em":
            return Italic(_inline(node))
        case "code_inline":
            return Code(node.content)
        case "link":
            return _link(node)
        case _:
            raise NotImplementedError(f"no Telegram formatting for a {node.type} span")


def _link(node: SyntaxTreeNode) -> Text:
    """Link to a web page. Telegram drops any other link, so its address goes into the text."""
    label = _inline(node)
    url = str(node.attrs["href"])
    if url.startswith(("https://", "http://")):
        return TextLink(label, url=url)
    address = url.removeprefix("mailto:")
    return label if label.render()[0] == address else Text(label, f" ({address})")


def _join(nodes: Iterable[Text], separator: str) -> Text:
    parts: list[Text | str] = []
    for node in nodes:
        parts += [separator, node] if parts else [node]
    return Text(*parts)

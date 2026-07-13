#!/usr/bin/env python3
"""
Extract metadata.content.value from a JSON file and save it as content-only HTML.

The script keeps only structural markup that is useful for text content:
headings, paragraphs, lists, tables, quotes, and a small set of document
containers. All attributes are removed. Decorative inline tags are unwrapped,
links are kept without attributes, while media, scripts, forms, SVGs, and
strikethrough content is removed.

Usage:
    python json_content_to_html.py input.json
    python json_content_to_html.py input.json output.html
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any


CONTENT_PATH = ("metadata", "content", "value")
STRUCTURAL_TAGS = {
    "a",
    "article",
    "blockquote",
    "br",
    "caption",
    "dd",
    "details",
    "dl",
    "dt",
    "figcaption",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "li",
    "main",
    "ol",
    "p",
    "pre",
    "section",
    "summary",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "ul",
}
SKIP_CONTENT_TAGS = {
    "audio",
    "button",
    "canvas",
    "datalist",
    "embed",
    "form",
    "head",
    "iframe",
    "map",
    "math",
    "menu",
    "nav",
    "noscript",
    "object",
    "picture",
    "script",
    "select",
    "style",
    "svg",
    "template",
    "textarea",
    "video",
}
DROP_EMPTY_TAGS = {
    "area",
    "base",
    "col",
    "command",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
STRIKETHROUGH_TAGS = {"s", "strike", "del"}
VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}


@dataclass
class Node:
    tag: str | None
    children: list["Node"] = field(default_factory=list)
    text: str = ""
    self_closing: bool = False


class SanitizingHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]
        self.skip_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self.skip_stack:
            if self._skips_content(tag, attrs):
                self.skip_stack.append(tag)
            return

        if tag in DROP_EMPTY_TAGS:
            return

        if self._skips_content(tag, attrs):
            self.skip_stack.append(tag)
            return

        if tag not in STRUCTURAL_TAGS:
            return

        node = Node(tag)
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if (
            self.skip_stack
            or tag in DROP_EMPTY_TAGS
            or tag not in STRUCTURAL_TAGS
            or self._skips_content(tag, attrs)
        ):
            return
        self.stack[-1].children.append(Node(tag, self_closing=True))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.skip_stack:
            if tag == self.skip_stack[-1]:
                self.skip_stack.pop()
            return

        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if self.skip_stack or not data:
            return
        self.stack[-1].children.append(Node(None, text=data))

    def handle_entityref(self, name: str) -> None:
        self.handle_data(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self.handle_data(f"&#{name};")

    @staticmethod
    def _skips_content(tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        if tag in SKIP_CONTENT_TAGS or tag in STRIKETHROUGH_TAGS:
            return True
        for name, value in attrs:
            if name.lower() == "style" and value and is_strikethrough_style(value):
                return True
        return False


def is_strikethrough_style(style: str) -> bool:
    return bool(
        re.search(
            r"text-decoration(?:-line)?\s*:[^;]*line-through",
            style,
            flags=re.IGNORECASE,
        )
    )


def extract_content_value(data: Any) -> str:
    current = data
    for key in CONTENT_PATH:
        if not isinstance(current, dict) or key not in current:
            dotted_path = ".".join(CONTENT_PATH)
            raise KeyError(f"JSON does not contain required path: {dotted_path}")
        current = current[key]

    if not isinstance(current, str):
        dotted_path = ".".join(CONTENT_PATH)
        raise TypeError(f"JSON path must contain a string value: {dotted_path}")
    return current


def sanitize_html(html: str) -> str:
    parser = SanitizingHtmlParser()
    parser.feed(html)
    parser.close()
    return "".join(render_node(child) for child in parser.root.children)


def render_node(node: Node) -> str:
    if node.tag is None:
        return escape(node.text, quote=False)

    if node.tag in VOID_TAGS:
        return f"<{node.tag}>"
    if node.self_closing:
        return f"<{node.tag} />"

    children = "".join(render_node(child) for child in node.children)
    return f"<{node.tag}>{children}</{node.tag}>"


def build_output_path(input_path: Path, output_path: Path | None) -> Path:
    if output_path:
        return output_path
    return input_path.with_suffix(".html")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract metadata.content.value from JSON and save sanitized HTML."
    )
    parser.add_argument("input", type=Path, help="Path to the source .json file.")
    parser.add_argument(
        "output",
        nargs="?",
        type=Path,
        help="Path to the target .html file. Defaults to input file with .html suffix.",
    )
    parser.add_argument(
        "--encoding",
        default="utf-8-sig",
        help="Input text encoding. Default: utf-8-sig.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    input_path = args.input
    output_path = build_output_path(input_path, args.output)

    data = json.loads(input_path.read_text(encoding=args.encoding))
    html = extract_content_value(data)
    sanitized_html = sanitize_html(html)
    output_encoding = "utf-8" if args.encoding.lower().replace("_", "-") == "utf-8-sig" else args.encoding
    output_path.write_text(sanitized_html, encoding=output_encoding)
    print(str(output_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

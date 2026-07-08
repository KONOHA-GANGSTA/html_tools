#!/usr/bin/env python3
"""
Скрипт конвертирует HTML-файл в Markdown-файл.

Он удаляет HTML-теги, переводит ссылки в формат [text](), сохраняет текстовое
содержимое документа и форматирует нумерованные списки по уровням вложенности:
1-й уровень - 1, 2, 3; 2-й - a, b, c; 3-й - i, ii, iii; затем цикл повторяется.
Элементы, вычеркнутые через HTML, полностью удаляются из результата.

Скрипт рассчитан на использование агентом: он не требует внешних зависимостей,
принимает входной файл через CLI и печатает путь к созданному Markdown-файлу.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path


SKIP_TAGS = {"script", "style", "head", "template"}
STRIKETHROUGH_TAGS = {"s", "strike", "del"}
BLOCK_TAGS = {
    "address",
    "article",
    "aside",
    "blockquote",
    "body",
    "dd",
    "details",
    "dialog",
    "div",
    "dl",
    "dt",
    "fieldset",
    "figcaption",
    "figure",
    "footer",
    "form",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "hr",
    "html",
    "li",
    "main",
    "nav",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "ul",
}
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
TABLE_SECTION_TAGS = {"tbody", "thead", "tfoot"}


@dataclass
class Node:
    tag: str | None
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["Node"] = field(default_factory=list)
    text: str = ""


@dataclass
class ListState:
    tag: str
    counter: int = 0


class TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]
        self.skip_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self.skip_stack:
            if tag in SKIP_TAGS or tag in STRIKETHROUGH_TAGS:
                self.skip_stack.append(tag)
            return
        attrs_dict = {key.lower(): value or "" for key, value in attrs}
        if tag in SKIP_TAGS or tag in STRIKETHROUGH_TAGS or self._is_struck(attrs_dict):
            self.skip_stack.append(tag)
            return

        node = Node(tag, attrs_dict)
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs_dict = {key.lower(): value or "" for key, value in attrs}
        if (
            self.skip_stack
            or tag in SKIP_TAGS
            or tag in STRIKETHROUGH_TAGS
            or self._is_struck(attrs_dict)
        ):
            return
        self.stack[-1].children.append(Node(tag, attrs_dict))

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

    @staticmethod
    def _is_struck(attrs: dict[str, str]) -> bool:
        style = attrs.get("style", "").lower()
        return bool(re.search(r"text-decoration(?:-line)?\s*:[^;]*line-through", style))


class MarkdownRenderer:
    def __init__(self) -> None:
        self.list_stack: list[ListState] = []

    def render(self, root: Node) -> str:
        body = self._first_child(root, "body")
        render_root = body or root
        lines = self._render_blocks(render_root.children)
        return self._trim_blank_lines(lines) + "\n"

    def _render_blocks(self, nodes: list[Node]) -> list[str]:
        lines: list[str] = []
        inline_parts: list[str] = []

        for node in nodes:
            if node.tag is None or not self._is_block(node):
                inline_parts.append(self._render_inline(node))
                continue

            self._flush_inline(lines, inline_parts)
            block_lines = self._render_block(node)
            if not block_lines:
                continue
            if lines and lines[-1] != "":
                lines.append("")
            lines.extend(block_lines)

        self._flush_inline(lines, inline_parts)
        return lines

    def _render_block(self, node: Node) -> list[str]:
        tag = node.tag or ""

        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            text = self._normalize_inline(self._render_inline_children(node))
            if not text:
                return []
            level = int(tag[1])
            return [f"{'#' * level} {text}"]

        if tag == "hr":
            return ["---"]

        if tag in {"ol", "ul"}:
            return self._render_list(node)

        if tag == "li":
            return self._render_list_item(node)

        if tag == "pre":
            text = "".join(self._render_pre_text(child) for child in node.children).strip("\n")
            return [text] if text else []

        if tag == "table":
            return self._render_table(node)

        if tag in TABLE_SECTION_TAGS:
            return self._render_table_rows(node)

        if tag == "tr":
            return self._render_table_row(node)

        if self._has_block_children(node):
            return self._render_blocks(node.children)

        text = self._normalize_inline(self._render_inline_children(node))
        return [text] if text else []

    def _render_list(self, node: Node) -> list[str]:
        self.list_stack.append(ListState(node.tag or "ul"))
        try:
            lines: list[str] = []
            for child in node.children:
                if child.tag == "li":
                    lines.extend(self._render_list_item(child))
                else:
                    text = self._normalize_inline(self._render_inline(child))
                    if text:
                        lines.append(text)
            return lines
        finally:
            self.list_stack.pop()

    def _render_list_item(self, node: Node) -> list[str]:
        if not self.list_stack:
            return self._render_blocks(node.children)

        state = self.list_stack[-1]
        state.counter += 1
        depth = len(self.list_stack)
        indent = "  " * (depth - 1)
        marker = self._ordered_marker(depth, state.counter) if state.tag == "ol" else "-"
        prefix = f"{indent}{marker}. " if state.tag == "ol" else f"{indent}{marker} "

        inline_parts: list[str] = []
        child_lines: list[str] = []
        for child in node.children:
            if child.tag in {"ol", "ul"}:
                child_lines.extend(self._render_list(child))
            elif child.tag in {"table", "blockquote", "pre"} or self._has_block_children(child):
                self._append_list_continuation(child_lines, self._render_block(child), depth)
            else:
                inline_parts.append(self._render_inline_or_block_text(child))

        text = self._normalize_inline(" ".join(part for part in inline_parts if part))
        lines = [prefix + text if text else prefix.rstrip()]
        lines.extend(child_lines)
        return lines

    def _render_inline_or_block_text(self, node: Node) -> str:
        if node.tag in {"p", "div", "section", "article"}:
            return self._render_inline_children(node)
        if self._has_block_children(node):
            return " ".join(self._render_blocks(node.children))
        return self._render_inline(node)

    def _render_inline(self, node: Node) -> str:
        if node.tag is None:
            return node.text
        if node.tag == "br":
            return "\n"
        if node.tag == "img":
            return node.attrs.get("alt", "")
        if node.tag == "a":
            text = self._normalize_inline(self._render_inline_children(node))
            return f"[{text}]()"
        return self._render_inline_children(node)

    def _render_table(self, node: Node) -> list[str]:
        return self._render_table_rows(node)

    def _render_table_rows(self, node: Node) -> list[str]:
        lines: list[str] = []
        for child in node.children:
            if child.tag == "tr":
                lines.extend(self._render_table_row(child))
            elif child.tag in TABLE_SECTION_TAGS:
                lines.extend(self._render_table_rows(child))
            elif child.tag not in {"td", "th"} and self._has_table_rows(child):
                lines.extend(self._render_table_rows(child))
        return lines

    def _render_table_row(self, node: Node) -> list[str]:
        cells = [self._render_table_cell(child) for child in node.children if child.tag in {"td", "th"}]
        cells = [cell for cell in cells if cell]
        return [" | ".join(cells)] if cells else []

    def _render_table_cell(self, node: Node) -> str:
        lines = self._render_blocks(node.children) if self._has_block_children(node) else [
            self._normalize_inline(self._render_inline_children(node))
        ]
        normalized_lines = [self._normalize_inline(line) for line in lines if line.strip()]
        return "; ".join(normalized_lines)

    @staticmethod
    def _append_list_continuation(
        target: list[str], lines: list[str], list_depth: int
    ) -> None:
        continuation_indent = "  " * list_depth
        for line in lines:
            if line:
                target.append(f"{continuation_indent}{line}")

    def _render_inline_children(self, node: Node) -> str:
        return "".join(self._render_inline(child) for child in node.children)

    def _render_pre_text(self, node: Node) -> str:
        if node.tag is None:
            return node.text
        if node.tag == "br":
            return "\n"
        return "".join(self._render_pre_text(child) for child in node.children)

    def _flush_inline(self, lines: list[str], inline_parts: list[str]) -> None:
        text = self._normalize_inline("".join(inline_parts))
        inline_parts.clear()
        if not text:
            return
        if lines and lines[-1] != "":
            lines.append("")
        lines.append(text)

    def _ordered_marker(self, depth: int, counter: int) -> str:
        style_index = (depth - 1) % 3
        if style_index == 0:
            return str(counter)
        if style_index == 1:
            return self._to_alpha(counter)
        return self._to_roman(counter)

    @staticmethod
    def _to_alpha(number: int) -> str:
        result = ""
        while number > 0:
            number -= 1
            result = chr(ord("a") + number % 26) + result
            number //= 26
        return result

    @staticmethod
    def _to_roman(number: int) -> str:
        values = [
            (1000, "m"),
            (900, "cm"),
            (500, "d"),
            (400, "cd"),
            (100, "c"),
            (90, "xc"),
            (50, "l"),
            (40, "xl"),
            (10, "x"),
            (9, "ix"),
            (5, "v"),
            (4, "iv"),
            (1, "i"),
        ]
        result = ""
        for value, numeral in values:
            while number >= value:
                result += numeral
                number -= value
        return result

    @staticmethod
    def _normalize_inline(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def _trim_blank_lines(lines: list[str]) -> str:
        while lines and lines[0] == "":
            lines.pop(0)
        while lines and lines[-1] == "":
            lines.pop()
        return "\n".join(lines)

    @staticmethod
    def _first_child(node: Node, tag: str) -> Node | None:
        for child in node.children:
            if child.tag == tag:
                return child
            found = MarkdownRenderer._first_child(child, tag)
            if found:
                return found
        return None

    @staticmethod
    def _is_block(node: Node) -> bool:
        return node.tag in BLOCK_TAGS

    @staticmethod
    def _has_block_children(node: Node) -> bool:
        return any(child.tag in BLOCK_TAGS for child in node.children)

    @staticmethod
    def _has_table_rows(node: Node) -> bool:
        return any(
            child.tag == "tr" or MarkdownRenderer._has_table_rows(child)
            for child in node.children
        )


def convert_html_to_markdown(html: str) -> str:
    parser = TreeBuilder()
    parser.feed(html)
    parser.close()
    return MarkdownRenderer().render(parser.root)


def build_output_path(input_path: Path, output_path: Path | None) -> Path:
    if output_path:
        return output_path
    return input_path.with_suffix(".md")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert an HTML file to Markdown with stripped HTML tags."
    )
    parser.add_argument("input", type=Path, help="Path to the source .html file.")
    parser.add_argument(
        "output",
        nargs="?",
        type=Path,
        help="Path to the target .md file. Defaults to input file with .md suffix.",
    )
    parser.add_argument(
        "--encoding",
        default="utf-8",
        help="Input and output text encoding. Default: utf-8.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    input_path = args.input
    output_path = build_output_path(input_path, args.output)

    html = input_path.read_text(encoding=args.encoding)
    markdown = convert_html_to_markdown(html)
    output_path.write_text(markdown, encoding=args.encoding)
    print(str(output_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

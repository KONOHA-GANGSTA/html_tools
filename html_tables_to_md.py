#!/usr/bin/env python3
"""
Extract HTML tables from a source HTML file and save them as Markdown records.

For each table, the first row is treated as column names. Every following row
becomes a record:

    # first cell text

    ## column name

    <cell content kept as HTML>

The first cell is used as the record heading, so it is not repeated as a field.

Usage:
    python html_tables_to_md.py input.html
    python html_tables_to_md.py input.html output.md
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from html import escape
from html.parser import HTMLParser
from pathlib import Path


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
    attrs: list[tuple[str, str | None]] = field(default_factory=list)
    children: list["Node"] = field(default_factory=list)
    text: str = ""
    self_closing: bool = False


class HtmlTreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.stack[-1].children.append(Node(tag.lower(), attrs, self_closing=True))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if data:
            self.stack[-1].children.append(Node(None, text=data))

    def handle_entityref(self, name: str) -> None:
        self.handle_data(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self.handle_data(f"&#{name};")


def extract_tables_as_markdown(html: str) -> str:
    parser = HtmlTreeBuilder()
    parser.feed(html)
    parser.close()

    blocks: list[str] = []
    for table_index, table in enumerate(find_tables(parser.root), start=1):
        table_markdown = render_table_as_markdown(table)
        if not table_markdown:
            continue
        if len(blocks) > 0:
            blocks.append("---")
        blocks.append(f"<!-- table {table_index} -->")
        blocks.append(table_markdown)

    return "\n\n".join(blocks).rstrip() + ("\n" if blocks else "")


def find_tables(node: Node) -> list[Node]:
    tables: list[Node] = []
    if node.tag == "table":
        tables.append(node)
    for child in node.children:
        tables.extend(find_tables(child))
    return tables


def render_table_as_markdown(table: Node) -> str:
    rows = collect_table_rows(table)
    if len(rows) < 2:
        return ""

    headers = [node_text(cell) for cell in row_cells(rows[0])]
    if not headers:
        return ""

    records: list[str] = []
    for row_index, row in enumerate(rows[1:], start=1):
        cells = row_cells(row)
        if not cells:
            continue

        title = node_text(cells[0]) or f"Row {row_index}"
        lines = [f"# {escape_markdown_heading(title)}"]

        for cell_index, cell in enumerate(cells[1:], start=1):
            header = header_for_cell(headers, cell_index)
            content = render_children_html(cell).strip()
            if not content:
                continue
            lines.extend(["", f"## {escape_markdown_heading(header)}", "", content])

        records.append("\n".join(lines))

    return "\n\n".join(records)


def collect_table_rows(table: Node) -> list[Node]:
    rows: list[Node] = []
    for child in table.children:
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in TABLE_SECTION_TAGS:
            rows.extend(collect_section_rows(child))
    return rows


def collect_section_rows(section: Node) -> list[Node]:
    rows: list[Node] = []
    for child in section.children:
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in TABLE_SECTION_TAGS:
            rows.extend(collect_section_rows(child))
    return rows


def row_cells(row: Node) -> list[Node]:
    return [child for child in row.children if child.tag in {"td", "th"}]


def header_for_cell(headers: list[str], cell_index: int) -> str:
    if cell_index < len(headers) and headers[cell_index]:
        return headers[cell_index]
    return f"Column {cell_index + 1}"


def node_text(node: Node) -> str:
    if node.tag is None:
        return node.text
    if node.tag == "br":
        return " "
    return normalize_text("".join(node_text(child) for child in node.children))


def render_children_html(node: Node) -> str:
    return "".join(render_html(child) for child in node.children)


def render_html(node: Node) -> str:
    if node.tag is None:
        return escape(node.text, quote=False)

    attrs = render_attrs(node.attrs)
    if node.tag in VOID_TAGS:
        return f"<{node.tag}{attrs}>"
    if node.self_closing:
        return f"<{node.tag}{attrs} />"

    children = render_children_html(node)
    return f"<{node.tag}{attrs}>{children}</{node.tag}>"


def render_attrs(attrs: list[tuple[str, str | None]]) -> str:
    rendered_attrs: list[str] = []
    for name, value in attrs:
        if value is None:
            rendered_attrs.append(escape(name, quote=True))
        else:
            rendered_attrs.append(f'{escape(name, quote=True)}="{escape(value, quote=True)}"')
    return f" {' '.join(rendered_attrs)}" if rendered_attrs else ""


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def escape_markdown_heading(text: str) -> str:
    return text.replace("\\", "\\\\").replace("#", "\\#").strip()


def build_output_path(input_path: Path, output_path: Path | None) -> Path:
    if output_path:
        return output_path
    return input_path.with_name(f"{input_path.stem}_tables.md")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract HTML tables and convert them to Markdown records."
    )
    parser.add_argument("input", type=Path, help="Path to the source .html file.")
    parser.add_argument(
        "output",
        nargs="?",
        type=Path,
        help="Path to the target .md file. Defaults to *_tables.md.",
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
    markdown = extract_tables_as_markdown(html)
    output_path.write_text(markdown, encoding=args.encoding)
    print(str(output_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

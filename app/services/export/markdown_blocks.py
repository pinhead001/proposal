"""Parse the markdown subset Claude writes into blocks the Word exporter can render.

Pure functions only: no python-docx here, so parsing is testable on its own.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

BlockKind = Literal["heading", "paragraph", "bullet", "numbered", "table"]

HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
BULLET_PATTERN = re.compile(r"^\s*[-*+]\s+(.+)$")
NUMBERED_PATTERN = re.compile(r"^\s*(\d+)[.)]\s+(.+)$")
TABLE_ROW_PATTERN = re.compile(r"^\s*\|.*\|\s*$")
TABLE_SEPARATOR_PATTERN = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
HORIZONTAL_RULE_PATTERN = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")

# Order matters: ** before *, so bold is not read as two italics.
INLINE_PATTERN = re.compile(
    r"\*\*(?P<bold>.+?)\*\*"
    r"|__(?P<bold_alt>.+?)__"
    r"|(?<![*\w])\*(?P<italic>[^*\s](?:[^*]*?[^*\s])?)\*(?![*\w])"
    r"|`(?P<code>[^`]+)`"
    r"|\[(?P<link_text>[^\]]+)\]\((?P<link_url>[^)\s]+)\)"
)


@dataclass(frozen=True)
class InlineRun:
    text: str
    bold: bool = False
    italic: bool = False


@dataclass
class Block:
    kind: BlockKind
    text: str = ""
    level: int = 0
    number: str = ""
    rows: list[list[str]] = field(default_factory=list)


def parse_inline(text: str) -> list[InlineRun]:
    """Split text into runs, turning **bold**, *italic*, `code` and links into plain styled text."""
    runs: list[InlineRun] = []
    position = 0
    for match in INLINE_PATTERN.finditer(text):
        if match.start() > position:
            runs.append(InlineRun(text[position : match.start()]))
        groups = match.groupdict()
        if groups["bold"] or groups["bold_alt"]:
            runs.append(InlineRun(groups["bold"] or groups["bold_alt"], bold=True))
        elif groups["italic"]:
            runs.append(InlineRun(groups["italic"], italic=True))
        elif groups["code"]:
            runs.append(InlineRun(groups["code"]))
        else:
            runs.append(InlineRun(f"{groups['link_text']} ({groups['link_url']})"))
        position = match.end()
    if position < len(text):
        runs.append(InlineRun(text[position:]))
    return runs


def _split_table_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _classify_line(line: str) -> Block | None:
    """Return the block a single line starts, or None for plain paragraph text."""
    if heading := HEADING_PATTERN.match(line):
        return Block("heading", text=heading.group(2), level=len(heading.group(1)))
    if bullet := BULLET_PATTERN.match(line):
        return Block("bullet", text=bullet.group(1).strip())
    if numbered := NUMBERED_PATTERN.match(line):
        return Block("numbered", text=numbered.group(2).strip(), number=numbered.group(1))
    return None


def parse_markdown(content: str) -> list[Block]:
    """Turn markdown text into a flat list of blocks.

    Consecutive plain lines join into one paragraph; a blank line, heading,
    list item or table ends it. That way bullets that follow an intro line
    without a blank line between them still render as bullets.
    """
    blocks: list[Block] = []
    paragraph_lines: list[str] = []

    def flush_paragraph() -> None:
        if paragraph_lines:
            blocks.append(Block("paragraph", text=" ".join(paragraph_lines)))
            paragraph_lines.clear()

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or HORIZONTAL_RULE_PATTERN.match(line):
            flush_paragraph()
            continue
        if TABLE_ROW_PATTERN.match(line):
            flush_paragraph()
            if TABLE_SEPARATOR_PATTERN.match(line):
                continue
            if not blocks or blocks[-1].kind != "table":
                blocks.append(Block("table"))
            blocks[-1].rows.append(_split_table_row(line))
            continue
        started = _classify_line(raw_line)
        if started is None:
            paragraph_lines.append(line)
            continue
        flush_paragraph()
        blocks.append(started)

    flush_paragraph()
    return blocks

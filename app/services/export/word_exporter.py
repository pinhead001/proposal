from collections.abc import Sequence

from docx import Document
from docx.document import Document as DocumentType
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from app.core.models import SectionResponse
from app.services.export.markdown_blocks import Block, parse_inline, parse_markdown

BRAND_COLOR = (0x1A, 0x3C, 0x6E)
SUBTITLE_COLOR = (0x66, 0x66, 0x66)
FOOTER_COLOR = (0x99, 0x99, 0x99)
BODY_FONT = "Calibri"
BODY_SIZE = 11
TITLE_SIZE = 28
SUBTITLE_SIZE = 14
FOOTER_SIZE = 8
TITLE_PAGE_SPACER_COUNT = 6

SECTION_HEADING_LEVEL = 1
# Section titles use Heading 1, so markdown "#" maps to Heading 2 and deeper levels are capped here.
MAX_HEADING_LEVEL = 4
BRANDED_HEADING_LEVELS = range(1, MAX_HEADING_LEVEL + 1)
NUMBERED_ITEM_INDENT = Inches(0.25)
TABLE_STYLE = "Table Grid"

Section = SectionResponse | dict[str, str]


def _set_font(
    run: Run,
    name: str = BODY_FONT,
    size: int = BODY_SIZE,
    bold: bool = False,
    color: tuple[int, int, int] | None = None,
) -> None:
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def _get_field(section: Section, field: str) -> str:
    if isinstance(section, dict):
        return section[field]
    return getattr(section, field)


def build_word_document(sections: Sequence[Section]) -> DocumentType:
    doc = Document()

    style = doc.styles["Normal"]
    style.font.name = BODY_FONT
    style.font.size = Pt(BODY_SIZE)

    for level in BRANDED_HEADING_LEVELS:
        heading_style = doc.styles[f"Heading {level}"]
        heading_style.font.name = BODY_FONT
        heading_style.font.color.rgb = RGBColor(*BRAND_COLOR)

    _build_title_page(doc)
    _build_toc(doc, sections)
    _build_sections(doc, sections)
    _build_footer(doc)

    return doc


def _build_title_page(doc: DocumentType) -> None:
    for _ in range(TITLE_PAGE_SPACER_COUNT):
        doc.add_paragraph()

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("PROPOSAL")
    _set_font(run, size=TITLE_SIZE, bold=True, color=BRAND_COLOR)

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = subtitle.add_run("Prepared in Response to RFP Requirements")
    _set_font(run, size=SUBTITLE_SIZE, color=SUBTITLE_COLOR)

    doc.add_page_break()


def _build_toc(doc: DocumentType, sections: Sequence[Section]) -> None:
    doc.add_heading("Table of Contents", level=SECTION_HEADING_LEVEL)
    for section in sections:
        toc_entry = doc.add_paragraph()
        run = toc_entry.add_run(_get_field(section, "title"))
        _set_font(run, size=BODY_SIZE, color=BRAND_COLOR)

    doc.add_page_break()


def _build_sections(doc: DocumentType, sections: Sequence[Section]) -> None:
    for section in sections:
        doc.add_heading(_get_field(section, "title"), level=SECTION_HEADING_LEVEL)
        for block in parse_markdown(_get_field(section, "content")):
            _render_block(doc, block)
        doc.add_page_break()


def _add_inline_text(paragraph: Paragraph, text: str, bold: bool = False) -> None:
    for inline in parse_inline(text):
        run = paragraph.add_run(inline.text)
        if inline.bold or bold:
            run.bold = True
        if inline.italic:
            run.italic = True


def _render_block(doc: DocumentType, block: Block) -> None:
    if block.kind == "table":
        _render_table(doc, block.rows)
        return
    if block.kind == "heading":
        level = min(block.level + SECTION_HEADING_LEVEL, MAX_HEADING_LEVEL)
        paragraph = doc.add_heading(level=level)
    elif block.kind == "bullet":
        paragraph = doc.add_paragraph(style="List Bullet")
    elif block.kind == "numbered":
        # Word's "List Number" style shares one counter across the whole document,
        # so every later list would continue the count. Keep the model's own number.
        paragraph = doc.add_paragraph()
        paragraph.paragraph_format.left_indent = NUMBERED_ITEM_INDENT
        paragraph.add_run(f"{block.number}. ")
    else:
        paragraph = doc.add_paragraph()
    _add_inline_text(paragraph, block.text)


def _render_table(doc: DocumentType, rows: list[list[str]]) -> None:
    column_count = max(len(row) for row in rows)
    table = doc.add_table(rows=len(rows), cols=column_count)
    table.style = TABLE_STYLE
    for row_index, row in enumerate(rows):
        for column_index in range(column_count):
            cell_text = row[column_index] if column_index < len(row) else ""
            paragraph = table.cell(row_index, column_index).paragraphs[0]
            _add_inline_text(paragraph, cell_text, bold=row_index == 0)


def _build_footer(doc: DocumentType) -> None:
    section = doc.sections[-1]
    footer = section.footer
    footer.is_linked_to_previous = False
    paragraph = footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("CONFIDENTIAL")
    _set_font(run, size=FOOTER_SIZE, color=FOOTER_COLOR)

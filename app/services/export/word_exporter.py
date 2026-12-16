from collections.abc import Sequence

from docx import Document
from docx.document import Document as DocumentType
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from app.core.models import SectionResponse
from app.services.export.markdown_blocks import Block, parse_inline, parse_markdown
from app.services.export.word_fields import (
    PAGE_INSTRUCTION,
    TOC_INSTRUCTION,
    add_field,
    begin_field,
    end_field,
    update_fields_on_open,
)

BRAND_COLOR = (0x1A, 0x3C, 0x6E)
SUBTITLE_COLOR = (0x66, 0x66, 0x66)
FOOTER_COLOR = (0x99, 0x99, 0x99)
BODY_FONT = "Calibri"
BODY_SIZE = 11
TITLE_SIZE = 28
SUBTITLE_SIZE = 14
FOOTER_SIZE = 8
TITLE_PAGE_SPACER_COUNT = 6
CLIENT_NAME_SIZE = 18
DOCUMENT_TITLE = "PROPOSAL"
DOCUMENT_SUBTITLE = "Prepared in Response to RFP Requirements"
FOOTER_TEXT = "CONFIDENTIAL"
TOC_TITLE = "Table of Contents"
TOC_EMPTY_PLACEHOLDER = "No sections"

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


def build_word_document(sections: Sequence[Section], client_name: str | None = None) -> DocumentType:
    """Build the proposal. Page numbers in the TOC are filled in by Word when the file is opened."""
    doc = Document()

    style = doc.styles["Normal"]
    style.font.name = BODY_FONT
    style.font.size = Pt(BODY_SIZE)

    for level in BRANDED_HEADING_LEVELS:
        heading_style = doc.styles[f"Heading {level}"]
        heading_style.font.name = BODY_FONT
        heading_style.font.color.rgb = RGBColor(*BRAND_COLOR)

    # Spelled out so readers that map "TOC Heading" to their own style still match Heading 1.
    toc_heading_style = doc.styles["TOC Heading"]
    toc_heading_style.font.name = BODY_FONT
    toc_heading_style.font.size = doc.styles["Heading 1"].font.size
    toc_heading_style.font.bold = True
    toc_heading_style.font.color.rgb = RGBColor(*BRAND_COLOR)

    _build_title_page(doc, client_name)
    _build_toc(doc, sections)
    _build_sections(doc, sections)
    _build_footer(doc)
    update_fields_on_open(doc)

    return doc


def _add_centered_line(doc: DocumentType, text: str, size: int, color: tuple[int, int, int], bold: bool = False) -> None:
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_font(paragraph.add_run(text), size=size, bold=bold, color=color)


def _build_title_page(doc: DocumentType, client_name: str | None) -> None:
    for _ in range(TITLE_PAGE_SPACER_COUNT):
        doc.add_paragraph()

    _add_centered_line(doc, DOCUMENT_TITLE, TITLE_SIZE, BRAND_COLOR, bold=True)
    if client_name:
        _add_centered_line(doc, f"Prepared for {client_name}", CLIENT_NAME_SIZE, BRAND_COLOR)
    _add_centered_line(doc, DOCUMENT_SUBTITLE, SUBTITLE_SIZE, SUBTITLE_COLOR)

    doc.add_page_break()


def _build_toc(doc: DocumentType, sections: Sequence[Section]) -> None:
    # "TOC Heading" looks like Heading 1 but is not a heading level, so the TOC does not list itself.
    doc.add_paragraph(TOC_TITLE, style="TOC Heading")

    # The section titles are the field's cached result: readers that do not update
    # fields still see the list, and Word replaces it with linked entries and page numbers.
    titles = [_get_field(section, "title") for section in sections] or [TOC_EMPTY_PLACEHOLDER]
    entries = [doc.add_paragraph() for _ in titles]
    begin_field(entries[0], TOC_INSTRUCTION)
    for entry, title in zip(entries, titles, strict=True):
        _set_font(entry.add_run(title), size=BODY_SIZE, color=BRAND_COLOR)
    end_field(entries[-1])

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
    # The title page gets the confidentiality notice without a page number.
    section.different_first_page_header_footer = True

    first_page = section.first_page_footer.paragraphs[0]
    first_page.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_font(first_page.add_run(FOOTER_TEXT), size=FOOTER_SIZE, color=FOOTER_COLOR)

    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_font(paragraph.add_run(f"{FOOTER_TEXT}  |  Page "), size=FOOTER_SIZE, color=FOOTER_COLOR)
    add_field(paragraph, PAGE_INSTRUCTION, placeholder="1")
    # Format the field's own runs too: Word and LibreOffice style the computed number from them.
    for run in paragraph.runs:
        _set_font(run, size=FOOTER_SIZE, color=FOOTER_COLOR)

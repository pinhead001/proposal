"""Word field codes (TOC, PAGE) that python-docx has no API for.

python-docx cannot lay out pages, so it cannot know page numbers. Instead the
document carries field codes that Word computes: PAGE fields update by
themselves, and the TOC is filled in when the fields are updated on open.
"""

from docx.document import Document as DocumentType
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.text.run import Run

# Only Heading 1 (section titles) goes in the table of contents; \h links entries,
# \z hides page numbers in web view, \u also picks up paragraphs by outline level.
TOC_INSTRUCTION = 'TOC \\o "1-1" \\h \\z \\u'
PAGE_INSTRUCTION = "PAGE"

# updateFields has a fixed place in the settings schema: before these elements.
_SETTINGS_AFTER_UPDATE_FIELDS = (
    "w:hdrShapeDefaults",
    "w:footnotePr",
    "w:endnotePr",
    "w:compat",
    "w:docVars",
    "w:rsids",
    "m:mathPr",
    "w:attachedSchema",
    "w:themeFontLang",
    "w:clrSchemeMapping",
    "w:doNotIncludeSubdocsInStats",
    "w:doNotAutoCompressPictures",
    "w:forceUpgrade",
    "w:captions",
    "w:readModeInkLockDown",
    "w:smartTagType",
    "w:schemaLibrary",
    "w:shapeDefaults",
    "w:doNotEmbedSmartTags",
    "w:decimalSymbol",
    "w:listSeparator",
)


def _add_field_char(paragraph: Paragraph, char_type: str, dirty: bool = False) -> Run:
    run = paragraph.add_run()
    field_char = OxmlElement("w:fldChar")
    field_char.set(qn("w:fldCharType"), char_type)
    if dirty:
        # Marks the cached result as stale so Word recomputes it.
        field_char.set(qn("w:dirty"), "true")
    run._r.append(field_char)
    return run


def begin_field(paragraph: Paragraph, instruction: str) -> None:
    """Open a field; runs added after this (until end_field) are its cached result."""
    _add_field_char(paragraph, "begin", dirty=True)
    run = paragraph.add_run()
    instruction_text = OxmlElement("w:instrText")
    instruction_text.set(qn("xml:space"), "preserve")
    instruction_text.text = f" {instruction} "
    run._r.append(instruction_text)
    _add_field_char(paragraph, "separate")


def end_field(paragraph: Paragraph) -> None:
    _add_field_char(paragraph, "end")


def add_field(paragraph: Paragraph, instruction: str, placeholder: str) -> None:
    """Add a one-paragraph field showing `placeholder` until Word computes it."""
    begin_field(paragraph, instruction)
    paragraph.add_run(placeholder)
    end_field(paragraph)


def update_fields_on_open(doc: DocumentType) -> None:
    """Ask Word to refresh all fields (fills in TOC page numbers) when the file is opened."""
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is not None:
        return
    update_fields = OxmlElement("w:updateFields")
    update_fields.set(qn("w:val"), "true")
    for tag in _SETTINGS_AFTER_UPDATE_FIELDS:
        successor = settings.find(qn(tag))
        if successor is not None:
            successor.addprevious(update_fields)
            return
    settings.append(update_fields)

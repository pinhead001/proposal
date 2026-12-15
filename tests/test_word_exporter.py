from io import BytesIO

from app.services.export.word_exporter import build_word_document


def test_build_word_document_structure():
    sections = [
        {"title": "Executive Summary", "content": "Summary content here."},
        {"title": "Technical Approach", "content": "Technical details here."},
    ]
    doc = build_word_document(sections)

    buffer = BytesIO()
    doc.save(buffer)
    assert buffer.tell() > 0


def test_build_word_document_content():
    sections = [
        {"title": "Intro", "content": "Introduction paragraph."},
    ]
    doc = build_word_document(sections)

    texts = [p.text for p in doc.paragraphs]
    assert "PROPOSAL" in texts
    assert "Intro" in texts
    assert "Introduction paragraph." in texts


def test_build_word_document_empty_sections():
    doc = build_word_document([])

    buffer = BytesIO()
    doc.save(buffer)
    assert buffer.tell() > 0

    texts = [p.text for p in doc.paragraphs]
    assert "PROPOSAL" in texts


def test_build_word_document_with_markdown_bullets():
    sections = [
        {"title": "Features", "content": "- Item one\n- Item two\n- Item three"},
    ]
    doc = build_word_document(sections)

    buffer = BytesIO()
    doc.save(buffer)
    assert buffer.tell() > 0


def _body_paragraphs(doc):
    """Paragraphs after the section heading for a single-section document."""
    texts = [p for p in doc.paragraphs]
    start = next(i for i, p in enumerate(texts) if p.style.name == "Heading 1" and p.text == "S")
    return [p for p in texts[start + 1 :] if p.text]


def test_markdown_headings_map_below_section_heading():
    doc = build_word_document([{"title": "S", "content": "# Top\n\n## Mid\n\n### Low\n\n#### Deep"}])
    styles = [(p.text, p.style.name) for p in _body_paragraphs(doc)]
    assert styles == [
        ("Top", "Heading 2"),
        ("Mid", "Heading 3"),
        ("Low", "Heading 4"),
        ("Deep", "Heading 4"),
    ]


def test_bold_and_italic_become_runs_without_markers():
    doc = build_word_document([{"title": "S", "content": "We **deliver** on *time*."}])
    paragraph = _body_paragraphs(doc)[0]
    assert paragraph.text == "We deliver on time."
    assert [r.text for r in paragraph.runs if r.bold] == ["deliver"]
    assert [r.text for r in paragraph.runs if r.italic] == ["time"]


def test_bullets_after_intro_line_without_blank_line():
    doc = build_word_document([{"title": "S", "content": "Our team offers:\n- Speed\n* Quality\n+ Value"}])
    paragraphs = _body_paragraphs(doc)
    assert [(p.text, p.style.name) for p in paragraphs] == [
        ("Our team offers:", "Normal"),
        ("Speed", "List Bullet"),
        ("Quality", "List Bullet"),
        ("Value", "List Bullet"),
    ]


def test_bullet_text_keeps_leading_markup_characters():
    doc = build_word_document([{"title": "S", "content": "- **Key** point\n- *-*dash"}])
    assert [p.text for p in _body_paragraphs(doc)] == ["Key point", "*-*dash"]


def test_numbered_items_keep_their_own_numbers():
    doc = build_word_document([{"title": "S", "content": "1. Plan\n2) Build\n\n1. Again"}])
    assert [p.text for p in _body_paragraphs(doc)] == ["1. Plan", "2. Build", "1. Again"]


def test_pipe_table_becomes_word_table():
    content = "Staffing:\n\n| Role | Hours |\n|---|---:|\n| PM | 40 |\n| Engineer | 120 | extra |"
    doc = build_word_document([{"title": "S", "content": content}])
    assert len(doc.tables) == 1
    table = doc.tables[0]
    cells = [[c.text for c in row.cells] for row in table.rows]
    assert cells == [["Role", "Hours", ""], ["PM", "40", ""], ["Engineer", "120", "extra"]]
    assert all(r.bold for r in table.rows[0].cells[0].paragraphs[0].runs)


def test_horizontal_rules_are_dropped_and_soft_breaks_join():
    doc = build_word_document([{"title": "S", "content": "First line\nsecond line\n\n---\n\nAfter"}])
    assert [p.text for p in _body_paragraphs(doc)] == ["First line second line", "After"]


def test_accepts_section_response_models():
    from app.core.models import SectionResponse

    doc = build_word_document([SectionResponse(title="S", content="Body")])
    assert [p.text for p in _body_paragraphs(doc)] == ["Body"]

from app.services.export.markdown_blocks import InlineRun, parse_inline, parse_markdown


def test_parse_inline_plain_text():
    assert parse_inline("plain") == [InlineRun("plain")]


def test_parse_inline_does_not_treat_snake_case_or_math_as_italic():
    assert parse_inline("use snake_case_names and 2 * 3 * 4") == [InlineRun("use snake_case_names and 2 * 3 * 4")]


def test_parse_inline_code_and_links():
    runs = parse_inline("Run `make` per [docs](https://example.com).")
    assert "".join(r.text for r in runs) == "Run make per docs (https://example.com)."


def test_parse_inline_underscore_bold():
    assert parse_inline("__Bold__") == [InlineRun("Bold", bold=True)]


def test_parse_markdown_empty():
    assert parse_markdown("") == []
    assert parse_markdown("\n\n  \n") == []


def test_parse_markdown_heading_with_trailing_hashes():
    [block] = parse_markdown("## Title ##")
    assert (block.kind, block.text, block.level) == ("heading", "Title", 2)


def test_parse_markdown_hash_without_space_is_text():
    [block] = parse_markdown("#hashtag")
    assert (block.kind, block.text) == ("paragraph", "#hashtag")


def test_parse_markdown_bold_line_is_not_bullet():
    [block] = parse_markdown("**Note:** read this")
    assert block.kind == "paragraph"


def test_parse_markdown_separate_tables_stay_separate():
    blocks = parse_markdown("| a |\n\ntext\n\n| b |")
    assert [b.kind for b in blocks] == ["table", "paragraph", "table"]

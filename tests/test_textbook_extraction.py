from unittest.mock import MagicMock

from src.ingestion.textbook import (
    derive_topic_from_unit,
    extract_heading,
    extract_page_number,
    extract_pdf_pages,
    extract_section_subtopic,
    extract_topic,
    extract_unit,
)


class TestExtractPageNumber:
    def test_footer_standalone_number(self):
        text = "Some body text.\n\n42"
        assert extract_page_number(text, pdf_page_num=45, grade=10) == 42

    def test_footer_grade_biology_number_after(self):
        text = "body\nGrade 10 Biology 47"
        assert extract_page_number(text, pdf_page_num=50, grade=10) == 47

    def test_footer_grade_biology_number_before(self):
        text = "body\n47 | Grade 10 Biology"
        assert extract_page_number(text, pdf_page_num=50, grade=10) == 47

    def test_header_standalone_number_grade12(self):
        text = "12\nSome body text."
        assert extract_page_number(text, pdf_page_num=17, grade=12) == 12

    def test_front_matter_fallback(self):
        text = "Some body text without a page number."
        assert extract_page_number(text, pdf_page_num=50, grade=10) == 47

    def test_unknown_grade_uses_pdf_index(self):
        text = "Some body text."
        assert extract_page_number(text, pdf_page_num=9, grade=0) == 9

    def test_out_of_range_ignored(self):
        text = "body\n9999"
        assert extract_page_number(text, pdf_page_num=20, grade=10) == 17


class TestExtractUnit:
    def test_extract_unit_arabic(self):
        text = "Unit 3: Biochemical Molecules.\nbody text"
        assert extract_unit(text) == "Unit 3: Biochemical Molecules"

    def test_extract_unit_roman(self):
        text = "Unit I: Sub-fields of Biology.\nbody text"
        assert extract_unit(text) == "Unit 1: Sub-fields of Biology"

    def test_extract_unit_word_numeral(self):
        text = "UNIT FOUR GENETICS\nsome body"
        assert extract_unit(text) == "Unit 4: Genetics"


class TestExtractHeadingSection:
    def test_extract_heading_uppercase(self):
        assert extract_heading("THE CELL\nbody text") == "THE CELL"

    def test_extract_heading_first_line_fallback(self):
        assert extract_heading("Some plain first line\nmore") == "Some plain first line"

    def test_extract_section_subtopic(self):
        # When a subtopic heading is present, legacy behavior reports it first
        sec, sub = extract_section_subtopic("3.1 Carbohydrates\n\n3.1.1 Monosaccharides\nbody text")
        assert sec == ""
        assert sub == "3.1.1 Monosaccharides"

    def test_extract_section_with_subtopic_heading_only(self):
        sec, sub = extract_section_subtopic("3.1 Carbohydrates\n\nbody text")
        assert sec == "3.1 Carbohydrates"
        assert sub == ""

    def test_extract_section_only(self):
        sec, sub = extract_section_subtopic("3.2 Lipids\nbody text")
        assert sec == "3.2 Lipids"
        assert sub == ""


class TestExtractTopic:
    def test_extract_topic_from_section_heading(self):
        assert extract_topic("3.1 Carbohydrates\nbody text") == "3.1 Carbohydrates"

    def test_extract_topic_from_topic_heading(self):
        assert extract_topic("Topic 2: Cell Division\nbody") == "Topic 2: Cell Division"

    def test_extract_topic_from_lesson_heading(self):
        assert extract_topic("Lesson 4. Genetics\nbody") == "Lesson 4. Genetics"

    def test_extract_topic_empty_when_no_heading(self):
        assert extract_topic("just some body text") == ""

    def test_extract_topic_ignores_prose_starting_with_a_number(self):
        # Legacy regex would match these body lines; they are not headings.
        assert extract_topic("2.5 ATP molecules are produced in the mitochondria") == ""
        assert extract_topic("1.0 M NaCl solution was prepared in the lab") == ""

    def test_derive_topic_from_unit(self):
        assert derive_topic_from_unit("Unit 3: Biochemical Molecules") == "Biochemical Molecules"

    def test_derive_topic_from_unit_without_colon(self):
        assert derive_topic_from_unit("Genetics") == "Genetics"

    def test_derive_topic_from_empty_unit(self):
        assert derive_topic_from_unit("") == ""


class TestLegacyIngestScriptDelegates:
    """The legacy ingest scripts must share the guarded textbook helpers."""

    def test_legacy_extract_topic_uses_guarded_textbook_impl(self):
        from scripts.ingest_curriculum import _extract_topic

        prose = "2.5 ATP molecules are produced in the mitochondria"
        assert _extract_topic(prose) == extract_topic(prose) == ""
        heading = "Topic 2 Cell Structure"
        assert _extract_topic(heading) == extract_topic(heading)

    def test_legacy_derive_topic_from_unit_uses_textbook_impl(self):
        from scripts.ingest_curriculum import _derive_topic_from_unit

        unit = "Unit 3: Biochemical Molecules"
        assert _derive_topic_from_unit(unit) == derive_topic_from_unit(unit)


class TestExtractPdfPages:
    def test_extract_pdf_pages_1_based_and_skips_empty(self, monkeypatch):
        fake_reader = MagicMock()
        fake_reader.pages = [
            MagicMock(extract_text=MagicMock(return_value="page one text")),
            MagicMock(extract_text=MagicMock(return_value="")),
            MagicMock(extract_text=MagicMock(return_value="page three text")),
        ]
        monkeypatch.setattr("pypdf.PdfReader", lambda path: fake_reader)

        pages = extract_pdf_pages("/phony/doc.pdf")
        assert len(pages) == 2
        assert pages[0] == {"text": "page one text", "pdf_page": 1}
        assert pages[1] == {"text": "page three text", "pdf_page": 3}

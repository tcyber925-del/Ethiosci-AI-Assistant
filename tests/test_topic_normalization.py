"""Topic normalization keeps legacy raw labels comparable to query labels.

Legacy ingestion stored topics like ``"3.1 Carbohydrates"`` while callers filter
with conceptual labels such as ``"Carbohydrates"``. Both must collapse to the
same canonical value, and the backfill helper must canonicalize old metadata.
"""

from src.rag.topic import normalize_metadata_topic, normalize_topic


class TestNormalizeTopic:
    def test_strips_section_prefix_and_casefolds(self):
        assert normalize_topic("3.1 Carbohydrates") == "carbohydrates"

    def test_strips_topic_prefix(self):
        assert normalize_topic("Topic 2: Cell Structure") == "cell structure"

    def test_strips_unit_prefix(self):
        assert normalize_topic("Unit 3: Biochemical Molecules") == "biochemical molecules"

    def test_collapses_whitespace_and_trims_punctuation(self):
        assert normalize_topic("  3.1   Carbohydrates. ") == "carbohydrates"

    def test_none_and_empty(self):
        assert normalize_topic(None) == ""
        assert normalize_topic("") == ""

    def test_legacy_raw_label_matches_conceptual_query(self):
        # Existing rows stored the raw heading; callers filter conceptually.
        assert normalize_topic("3.1 Carbohydrates") == normalize_topic("Carbohydrates")
        assert normalize_topic("Biochemical Molecules") == normalize_topic(
            "Unit 3: Biochemical Molecules"
        )


class TestNormalizeMetadataTopic:
    def test_legacy_metadata_is_canonicalized(self):
        legacy = {
            "topic": "3.1 Carbohydrates",
            "grade_level": 10,
            "unit": "Unit 3: Biochemical Molecules",
        }

        result = normalize_metadata_topic(legacy)

        assert result["topic"] == "carbohydrates"
        assert result["grade_level"] == 10
        assert result["unit"] == "Unit 3: Biochemical Molecules"

    def test_input_is_not_mutated(self):
        legacy = {"topic": "3.1 Carbohydrates"}

        normalize_metadata_topic(legacy)

        assert legacy == {"topic": "3.1 Carbohydrates"}

    def test_missing_or_empty_topic_is_preserved(self):
        assert normalize_metadata_topic({}) == {}
        assert normalize_metadata_topic({"topic": ""}) == {"topic": ""}

    def test_idempotent(self):
        once = normalize_metadata_topic({"topic": "3.1 Carbohydrates"})
        assert normalize_metadata_topic(once) == once

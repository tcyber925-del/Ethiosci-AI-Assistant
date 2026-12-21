"""Socratic state propagation and misconception tests."""

from uuid import uuid4

import pytest

from src.agents.tutor_agent import detect_misconception as detect_agent_misconception
from src.core.memory.context_assembler import ContextAssembler
from src.core.memory.socratic_manager import SocraticManager
from src.graph.nodes.tutor import _detect_misconception as detect_graph_misconception


class TestSocraticStatePersistence:
    @pytest.mark.asyncio
    async def test_create_round_trip(self, db_session):
        manager = SocraticManager()
        user_id = uuid4()
        topic = "Photosynthesis"

        created = await manager.update_state(
            user_id=user_id,
            topic=topic,
            db=db_session,
            updates={
                "socratic_stage": "hint_escalation",
                "current_focus": "light reactions",
                "student_understanding": "partial",
                "next_question": "What does chlorophyll absorb?",
                "conceptual_gaps": ["light vs dark reactions"],
            },
        )

        assert created.user_id == user_id
        assert created.topic == topic
        assert created.socratic_stage == "hint_escalation"
        assert created.current_focus == "light reactions"
        assert created.student_understanding == "partial"
        assert created.next_question == "What does chlorophyll absorb?"
        assert created.conceptual_gaps == ["light vs dark reactions"]

        fetched = await manager.get_state(user_id, topic, db_session)
        assert fetched is not None
        assert fetched.id == created.id

    @pytest.mark.asyncio
    async def test_update_preserves_fields_not_passed(self, db_session):
        manager = SocraticManager()
        user_id = uuid4()
        topic = "Genetics"
        await manager.update_state(
            user_id=user_id,
            topic=topic,
            db=db_session,
            updates={
                "socratic_stage": "guided_discovery",
                "current_focus": "Punnett squares",
                "student_understanding": "partial",
            },
        )

        updated = await manager.update_state(
            user_id=user_id,
            topic=topic,
            db=db_session,
            updates={
                "current_focus": "dominant vs recessive",
                "student_understanding": None,  # None must not erase state
                "unknown_field": "ignored",  # unknown keys must not raise
            },
        )

        assert updated.current_focus == "dominant vs recessive"
        assert updated.student_understanding == "partial"
        assert updated.socratic_stage == "guided_discovery"

    @pytest.mark.asyncio
    async def test_topic_switch_keeps_separate_state(self, db_session):
        manager = SocraticManager()
        user_id = uuid4()

        await manager.update_state(
            user_id=user_id,
            topic="Photosynthesis",
            db=db_session,
            updates={"socratic_stage": "guided_discovery", "current_focus": "chloroplasts"},
        )
        await manager.update_state(
            user_id=user_id,
            topic="Cellular Respiration",
            db=db_session,
            updates={"socratic_stage": "hint_escalation", "current_focus": "mitochondria"},
        )

        photosynthesis = await manager.get_state(user_id, "Photosynthesis", db_session)
        respiration = await manager.get_state(user_id, "Cellular Respiration", db_session)

        assert photosynthesis is not None
        assert respiration is not None
        assert photosynthesis.current_focus == "chloroplasts"
        assert respiration.current_focus == "mitochondria"
        assert photosynthesis.socratic_stage == "guided_discovery"
        assert respiration.socratic_stage == "hint_escalation"

    @pytest.mark.asyncio
    async def test_clear_state_only_clears_one_topic(self, db_session):
        manager = SocraticManager()
        user_id = uuid4()
        for topic in ("Photosynthesis", "Cellular Respiration"):
            await manager.update_state(
                user_id=user_id,
                topic=topic,
                db=db_session,
                updates={"current_focus": topic},
            )

        assert await manager.clear_state(user_id, "Photosynthesis", db_session) is True
        assert await manager.get_state(user_id, "Photosynthesis", db_session) is None
        assert await manager.get_state(user_id, "Cellular Respiration", db_session) is not None
        assert await manager.clear_state(user_id, "Photosynthesis", db_session) is False


class TestSocraticContextFormatting:
    def test_socratic_state_fields_are_formatted(self):
        text = ContextAssembler()._format_socratic(
            {
                "socratic_stage": "guided_discovery",
                "current_focus": "Punnett squares",
                "student_understanding": "partial",
                "conceptual_gaps": ["dominant vs recessive", "genotype vs phenotype"],
            }
        )

        assert "- Stage: guided_discovery" in text
        assert "- Focus: Punnett squares" in text
        assert "- Understanding: partial" in text
        assert "dominant vs recessive" in text

    def test_empty_socratic_state_formats_to_empty(self):
        assembler = ContextAssembler()
        assert assembler._format_socratic(None) == ""
        assert assembler._format_socratic({}) == ""
        assert assembler._format_socratic({"current_focus": "orphan"}) == ""


class TestMisconceptionDetection:
    @pytest.mark.parametrize(
        "detector",
        [detect_graph_misconception, detect_agent_misconception],
    )
    def test_detects_correction_sentence(self, detector):
        detected, correction = detector(
            "That's not quite right. Plants use sunlight, not soil, to make food."
        )

        assert detected is True
        assert "Plants use sunlight" in correction

    @pytest.mark.parametrize(
        "detector",
        [detect_graph_misconception, detect_agent_misconception],
    )
    def test_no_indicator_returns_empty(self, detector):
        detected, correction = detector("Great reasoning! What happens next?")

        assert detected is False
        assert correction == ""

    @pytest.mark.parametrize(
        "detector",
        [detect_graph_misconception, detect_agent_misconception],
    )
    def test_correction_is_truncated(self, detector):
        detected, correction = detector("That's wrong. " + "word " * 100)

        assert detected is True
        assert len(correction) <= 300

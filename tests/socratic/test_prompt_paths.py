"""Prompt/path selection tests for both tutor paths.

The graph tutor has a legacy prompt builder (``TutorNode._legacy_call``) and an
agentic path (``TutorNode._agentic_call`` -> ``TutorSynthesisAgent``). These
tests drive the legacy builder and the synthesis agent directly with a
capturing router so the exact system prompt is asserted without an LLM.
"""

import pytest

from src.agents.tutor.models import TeachingStrategy
from src.agents.tutor.prompts import SOCARIC_BASE_PROMPT
from src.agents.tutor.tutor import (
    HINT_PROMPTS as AGENT_HINT_PROMPTS,
)
from src.agents.tutor.tutor import (
    REVEAL_PROMPT as AGENT_REVEAL_PROMPT,
)
from src.agents.tutor.tutor import TutorSynthesisAgent
from src.graph.nodes.tutor import (
    HINT_PROMPTS as GRAPH_HINT_PROMPTS,
)
from src.graph.nodes.tutor import (
    REVEAL_PROMPT as GRAPH_REVEAL_PROMPT,
)
from src.graph.nodes.tutor import (
    SOCRATIC_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    TutorNode,
)
from src.graph.state import AgentState


class CapturingRouter:
    """Minimal router that records the messages it was asked to send."""

    last_model = "test-model"
    active_model = "test-model"

    def __init__(self, content: str = "A guiding question?"):
        self.content = content
        self.messages: list[dict] | None = None

    async def route(self, messages, **_kwargs):
        self.messages = messages
        return {"content": self.content, "model": "test-model", "confidence": 0.9}


def _system(router: CapturingRouter) -> str:
    assert router.messages is not None
    return router.messages[0]["content"]


def _user(router: CapturingRouter) -> str:
    assert router.messages is not None
    return router.messages[-1]["content"]


async def _run_graph_tutor(router: CapturingRouter, **state_kwargs) -> AgentState:
    state = AgentState(
        user_message=state_kwargs.pop("user_message", "What is photosynthesis?"), **state_kwargs
    )
    return await TutorNode(router)(state)


async def _run_agent(router: CapturingRouter, **overrides):
    kwargs = {
        "user_message": "What is photosynthesis?",
        "evidence_items": [],
        "evidence_synthesis": "",
        "grade_level": 9,
        "language": "en",
        "socratic_mode": False,
        "hint_level": 0,
        "reveal_answer": False,
        "learner_profile_block": "",
        "messages": [],
        "intent": "tutor",
        "misconception_detected": False,
        "student_misconceptions": [],
    }
    kwargs.update(overrides)
    return await TutorSynthesisAgent(router).generate(**kwargs)


# ---------------------------------------------------------------------------
# Graph tutor path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_graph_socratic_mode_uses_socratic_prompt():
    router = CapturingRouter()
    await _run_graph_tutor(router, socratic_mode=True)

    system = _system(router)
    assert system.startswith(SOCRATIC_SYSTEM_PROMPT)
    assert GRAPH_REVEAL_PROMPT not in system


@pytest.mark.asyncio
async def test_graph_direct_mode_uses_base_prompt():
    router = CapturingRouter()
    await _run_graph_tutor(router, socratic_mode=False)

    system = _system(router)
    assert system.startswith(SYSTEM_PROMPT)
    assert SOCRATIC_SYSTEM_PROMPT not in system


@pytest.mark.asyncio
@pytest.mark.parametrize("level", [1, 2, 3])
async def test_graph_hint_prompts_escalate(level):
    router = CapturingRouter()
    await _run_graph_tutor(router, hint_level=level)

    system = _system(router)
    assert GRAPH_HINT_PROMPTS[level] in system
    for other in (1, 2, 3):
        if other != level:
            assert GRAPH_HINT_PROMPTS[other] not in system


@pytest.mark.asyncio
async def test_graph_unknown_hint_level_adds_no_hint():
    router = CapturingRouter()
    await _run_graph_tutor(router, hint_level=4)

    system = _system(router)
    assert all(prompt not in system for prompt in GRAPH_HINT_PROMPTS.values())


@pytest.mark.asyncio
async def test_graph_reveal_overrides_socratic_and_hint():
    router = CapturingRouter()
    await _run_graph_tutor(router, socratic_mode=True, hint_level=3, reveal_answer=True)

    system = _system(router)
    assert system.startswith(SYSTEM_PROMPT)
    assert SOCRATIC_SYSTEM_PROMPT not in system
    assert GRAPH_REVEAL_PROMPT in system
    assert GRAPH_HINT_PROMPTS[3] not in system


@pytest.mark.asyncio
async def test_graph_socratic_state_is_propagated():
    router = CapturingRouter()
    await _run_graph_tutor(
        router,
        socratic_mode=True,
        socratic_stage="guided_discovery",
        socratic_focus="light reactions",
        socratic_understanding="partial",
        socratic_next_question="What does chlorophyll absorb?",
    )

    system = _system(router)
    assert "Socratic Stage: guided_discovery" in system
    assert "Current Focus: light reactions" in system
    assert "Student Understanding: partial" in system
    assert "Previous Guiding Question: What does chlorophyll absorb?" in system


@pytest.mark.asyncio
async def test_graph_memory_context_takes_precedence_over_socratic_state():
    router = CapturingRouter()
    await _run_graph_tutor(
        router,
        socratic_mode=True,
        memory_context="## Learner Context\n- remembered focus",
        socratic_stage="guided_discovery",
        socratic_focus="light reactions",
    )

    system = _system(router)
    assert "remembered focus" in system
    assert "Socratic Stage:" not in system


@pytest.mark.asyncio
async def test_graph_socratic_state_not_injected_when_mode_off():
    router = CapturingRouter()
    await _run_graph_tutor(
        router,
        socratic_mode=False,
        socratic_stage="guided_discovery",
        socratic_focus="light reactions",
    )

    assert "Socratic Stage:" not in _system(router)


@pytest.mark.asyncio
async def test_graph_curriculum_context_present_and_absent():
    present = CapturingRouter()
    await _run_graph_tutor(present, context="Photosynthesis occurs in chloroplasts.")
    assert "## Curriculum Context" in _system(present)
    assert "Photosynthesis occurs in chloroplasts." in _system(present)

    absent = CapturingRouter()
    await _run_graph_tutor(absent)
    assert "## Curriculum Context" not in _system(absent)


@pytest.mark.asyncio
async def test_graph_amharic_language_instruction():
    router = CapturingRouter()
    await _run_graph_tutor(router, language="am")

    assert "Respond entirely in Amharic" in _user(router)


@pytest.mark.asyncio
async def test_graph_misconception_is_detected_from_response():
    router = CapturingRouter(content="That's not quite right. Plants do not eat soil.")
    state = await _run_graph_tutor(router)

    assert state.misconception_detected is True
    assert "Plants do not eat soil" in state.misconception_correction


# ---------------------------------------------------------------------------
# Agent tutor path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_agent_socratic_mode_selects_socratic_prompt():
    router = CapturingRouter()
    response = await _run_agent(router, socratic_mode=True)

    assert response.teaching_strategy == TeachingStrategy.SOCRATIC
    assert _system(router).startswith(SOCARIC_BASE_PROMPT)


@pytest.mark.asyncio
@pytest.mark.parametrize("level", [1, 2, 3])
async def test_agent_hint_prompts_escalate(level):
    router = CapturingRouter()
    response = await _run_agent(router, hint_level=level)

    assert response.teaching_strategy == TeachingStrategy.SOCRATIC
    assert AGENT_HINT_PROMPTS[level] in _system(router)


@pytest.mark.asyncio
async def test_agent_reveal_overrides_hint_prompt_and_selects_direct_explanation():
    router = CapturingRouter()
    response = await _run_agent(router, socratic_mode=True, hint_level=3, reveal_answer=True)

    system = _system(router)
    assert AGENT_REVEAL_PROMPT in system
    assert AGENT_HINT_PROMPTS[3] not in system
    # Reveal is an explicit direct-explanation request: since #131 it
    # outranks both Socratic mode and hint escalation in the strategy.
    assert response.teaching_strategy == TeachingStrategy.DIRECT_EXPLANATION


@pytest.mark.asyncio
async def test_agent_reveal_without_socratic_mode():
    router = CapturingRouter()
    response = await _run_agent(router, socratic_mode=False, reveal_answer=True)

    assert AGENT_REVEAL_PROMPT in _system(router)
    assert response.teaching_strategy == TeachingStrategy.DIRECT_EXPLANATION


@pytest.mark.asyncio
async def test_agent_misconception_in_socratic_mode_keeps_socratic_prompt():
    router = CapturingRouter()
    response = await _run_agent(
        router,
        socratic_mode=True,
        misconception_detected=True,
        student_misconceptions=["plants eat soil"],
        learner_profile_block="weak_areas: photosynthesis",
    )

    system = _system(router)
    assert response.teaching_strategy == TeachingStrategy.SOCRATIC
    assert "gently correct" in system
    assert "guiding question" in system.lower()
    # Misconceptions are only injected through the learner profile block.
    assert "### Known Misconceptions" in system
    assert "plants eat soil" in system


@pytest.mark.asyncio
async def test_agent_misconception_without_socratic_mode_uses_remediation():
    router = CapturingRouter()
    response = await _run_agent(router, misconception_detected=True)

    assert response.teaching_strategy == TeachingStrategy.REMEDIATION


@pytest.mark.asyncio
async def test_agent_evidence_present_and_absent():
    present = CapturingRouter()
    await _run_agent(
        present,
        evidence_items=[{"id": "e1", "content": "Chlorophyll absorbs light"}],
    )
    assert "## Evidence Items" in _system(present)
    assert "[e1]" in _system(present)

    absent = CapturingRouter()
    await _run_agent(absent, evidence_items=[])
    assert "## Evidence Items" not in _system(absent)


@pytest.mark.asyncio
async def test_agent_amharic_language_instruction():
    router = CapturingRouter()
    await _run_agent(router, language="am")

    assert "Respond entirely in Amharic" in _user(router)

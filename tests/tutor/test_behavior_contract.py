"""Consistency tests for the shared tutor behavioral contract.

Every tutor generation path must express the same Socratic-first pedagogy:
the graph tutor node, the graph's agentic synthesis agent, and the standalone
``TutorAgent``.
"""

import pytest

from src.agents.tutor import behavior
from src.agents.tutor.models import TeachingStrategy

SOCRATIC_PATHS = ["graph", "agent", "synthesis"]
DIRECT_PATHS = ["graph", "agent", "synthesis"]


def _socratic_prompt(path: str) -> str:
    if path == "graph":
        from src.graph.nodes.tutor import SOCRATIC_SYSTEM_PROMPT

        return SOCRATIC_SYSTEM_PROMPT
    if path == "agent":
        from src.agents.tutor_agent import SOCRATIC_SYSTEM_PROMPT

        return SOCRATIC_SYSTEM_PROMPT
    from src.agents.tutor.prompts import get_system_prompt

    return get_system_prompt(TeachingStrategy.SOCRATIC)


def _direct_prompt(path: str) -> str:
    if path == "graph":
        from src.graph.nodes.tutor import SYSTEM_PROMPT

        return SYSTEM_PROMPT
    if path == "agent":
        from src.agents.tutor_agent import TUTOR_SYSTEM_PROMPT

        return TUTOR_SYSTEM_PROMPT
    from src.agents.tutor.prompts import get_system_prompt

    return get_system_prompt(TeachingStrategy.DIRECT_EXPLANATION)


@pytest.mark.parametrize("path", SOCRATIC_PATHS)
def test_socratic_prompts_share_the_behavior_contract(path):
    prompt = _socratic_prompt(path)

    assert behavior.SOCRATIC_BEHAVIOR_CONTRACT in prompt
    assert behavior.CORE_BEHAVIOR_CONTRACT in prompt


@pytest.mark.parametrize("path", DIRECT_PATHS)
def test_direct_prompts_share_the_core_behavior_contract(path):
    assert behavior.CORE_BEHAVIOR_CONTRACT in _direct_prompt(path)


@pytest.mark.parametrize("path", SOCRATIC_PATHS)
def test_socratic_prompts_ask_one_focused_question_at_a_time(path):
    prompt = _socratic_prompt(path)

    assert "ONE focused, grade-appropriate question" in prompt
    # The old prompts mechanically demanded a question in every reply.
    assert "Ask 1-2 probing questions" not in prompt
    assert "MUST contain at least one guiding question" not in prompt
    assert "Ask at least one guiding question in every response" not in prompt


@pytest.mark.parametrize("path", SOCRATIC_PATHS)
def test_socratic_prompts_do_not_ban_direct_answers(path):
    prompt = _socratic_prompt(path)

    assert "DO NOT give direct answers" not in prompt
    assert "DO NOT give the student a direct answer" not in prompt
    assert "direct answer" in prompt.lower()


def test_contract_defines_behavior_for_common_student_states():
    contract = behavior.CORE_BEHAVIOR_CONTRACT.lower()

    for marker in (
        "do not know",
        "partially correct",
        "misconception",
        "explicitly asks",
        "worked example",
        "direct answer",
    ):
        assert marker in contract


def test_hint_levels_escalate():
    level_1 = behavior.support_prompt(hint_level=1, reveal_answer=False)
    level_2 = behavior.support_prompt(hint_level=2, reveal_answer=False)
    level_3 = behavior.support_prompt(hint_level=3, reveal_answer=False)

    assert "BROAD" in level_1
    assert "MORE SPECIFIC" in level_2
    assert "VERY SPECIFIC" in level_3
    assert len({level_1, level_2, level_3}) == 3
    assert behavior.support_prompt(hint_level=0, reveal_answer=False) == ""
    assert behavior.support_prompt(hint_level=4, reveal_answer=False) == ""


def test_answer_reveal_overrides_hint_escalation():
    prompt = behavior.support_prompt(
        hint_level=2, reveal_answer=True, reveal_suffix="Cite the sources."
    )

    assert behavior.REVEAL_PROMPT in prompt
    assert behavior.HINT_PROMPTS[2] not in prompt
    assert prompt.endswith("Cite the sources.")


def test_all_paths_share_hint_and_reveal_instructions():
    from src.agents import tutor_agent
    from src.agents.tutor import tutor as synthesis
    from src.graph.nodes import tutor as graph_tutor

    assert (
        tutor_agent.HINT_PROMPTS
        == graph_tutor.HINT_PROMPTS
        == synthesis.HINT_PROMPTS
        == behavior.HINT_PROMPTS
    )
    for reveal in (
        tutor_agent.REVEAL_PROMPT,
        graph_tutor.REVEAL_PROMPT,
        synthesis.REVEAL_PROMPT,
    ):
        assert behavior.REVEAL_PROMPT in reveal


def test_curriculum_grounding_and_citation_rules_remain():
    from src.agents.tutor.prompts import get_system_prompt

    assert "VERBATIM QUOTES" in _direct_prompt("graph")
    assert "CITE SOURCES" in _direct_prompt("agent")
    assert "[id:<evidence_id>]" in get_system_prompt(TeachingStrategy.DIRECT_EXPLANATION)
    assert "Never invent a quote or citation" in behavior.CORE_BEHAVIOR_CONTRACT


def test_socratic_alias_still_points_at_the_socratic_prompt():
    from src.agents.tutor.prompts import SOCARIC_BASE_PROMPT, SOCRATIC_BASE_PROMPT

    assert SOCARIC_BASE_PROMPT == SOCRATIC_BASE_PROMPT

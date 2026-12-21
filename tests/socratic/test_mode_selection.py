"""Contract tests for Socratic mode selection.

The product direction is Socratic-first (see #131), but the currently shipped
default is direct-answer. ``EXPECTED_DEFAULT_SOCRATIC_MODE`` pins whichever
contract is shipped so that a silent flip in *either* direction fails here:
when #131 lands, update this constant and the direct-explanation expectation
below in the same commit.
"""

import inspect

from src.agents.tutor.models import TeachingStrategy
from src.agents.tutor.strategy import select_teaching_strategy
from src.graph.state import AgentState
from src.schemas.chat import TutorRequest

EXPECTED_DEFAULT_SOCRATIC_MODE = False  # flip with #131


def _strategy(
    *,
    user_message: str = "What is osmosis?",
    socratic_mode: bool = False,
    hint_level: int = 0,
    intent: str = "tutor",
    misconception_detected: bool = False,
    learner_profile_block: str = "",
) -> TeachingStrategy:
    return select_teaching_strategy(
        user_message=user_message,
        socratic_mode=socratic_mode,
        hint_level=hint_level,
        intent=intent,
        misconception_detected=misconception_detected,
        learner_profile_block=learner_profile_block,
    )


def test_default_socratic_mode_is_pinned():
    """Every tutoring entry point shares one explicit default."""
    assert AgentState().socratic_mode is EXPECTED_DEFAULT_SOCRATIC_MODE
    assert TutorRequest(question="What is a cell?").socratic_mode is EXPECTED_DEFAULT_SOCRATIC_MODE

    from src.agents.tutor_agent import TutorAgent

    agent_default = inspect.signature(TutorAgent.answer).parameters["socratic_mode"].default
    assert agent_default is EXPECTED_DEFAULT_SOCRATIC_MODE

    from src.graph.orchestrator import run_graph

    graph_default = inspect.signature(run_graph).parameters["socratic_mode"].default
    assert graph_default is EXPECTED_DEFAULT_SOCRATIC_MODE


def test_default_hint_and_reveal_are_off():
    state = AgentState()
    assert state.hint_level == 0
    assert state.reveal_answer is False

    request = TutorRequest(question="What is a cell?")
    assert request.hint_level == 0
    assert request.reveal_answer is False


def test_default_factual_question_uses_direct_explanation():
    """Until #131 flips the default, an ordinary factual question is direct."""
    assert _strategy(user_message="What is osmosis?") == TeachingStrategy.DIRECT_EXPLANATION


def test_default_mode_and_strategy_agree():
    """A partial flip (default changes but strategy does not) must fail."""
    default = AgentState().socratic_mode
    expected = TeachingStrategy.SOCRATIC if default else TeachingStrategy.DIRECT_EXPLANATION
    assert _strategy(user_message="What is osmosis?", socratic_mode=default) == expected


def test_explicit_socratic_override_wins_over_every_other_signal():
    assert (
        _strategy(
            socratic_mode=True,
            hint_level=0,
            intent="quiz",
            misconception_detected=True,
            learner_profile_block="weak_areas: genetics",
        )
        == TeachingStrategy.SOCRATIC
    )


def test_hint_level_enables_socratic_without_explicit_mode():
    assert _strategy(socratic_mode=False, hint_level=1) == TeachingStrategy.SOCRATIC
    assert _strategy(socratic_mode=False, hint_level=3) == TeachingStrategy.SOCRATIC


def test_quiz_intent_beats_conceptual_keywords():
    assert (
        _strategy(user_message="Why does mitosis happen?", intent="quiz")
        == TeachingStrategy.ASSESSMENT_PREP
    )


def test_exam_keyword_beats_conceptual_keywords():
    assert (
        _strategy(user_message="Explain how to prepare for the biology exam")
        == TeachingStrategy.ASSESSMENT_PREP
    )


def test_misconception_beats_conceptual_keywords():
    assert (
        _strategy(user_message="Why is my answer wrong?", misconception_detected=True)
        == TeachingStrategy.REMEDIATION
    )


def test_weak_areas_in_profile_beat_conceptual_keywords():
    assert (
        _strategy(
            user_message="Why is genetics hard?",
            learner_profile_block="weak_areas: genetics, meiosis",
        )
        == TeachingStrategy.REMEDIATION
    )


def test_conceptual_question_uses_guided_discovery():
    assert _strategy(user_message="Why is meiosis important?") == TeachingStrategy.GUIDED_DISCOVERY


def test_socratic_mode_does_not_depend_on_user_message_wording():
    for message in ("What is osmosis?", "I don't know", "Explain fully", ""):
        assert _strategy(user_message=message, socratic_mode=True) == TeachingStrategy.SOCRATIC

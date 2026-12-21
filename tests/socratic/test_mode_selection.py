"""Contract tests for Socratic mode selection.

The product direction is Socratic-first (see #131). To stay merge-order safe,
this file derives its expectations from ``src.schemas.conversation`` when that
policy module is present (PR #137): an omitted ``socratic_mode`` means "no
preference" and resolves to ``SOCRATIC_FIRST_DEFAULT``, while an explicit
``False`` keeps direct explanation. On a checkout without the policy module,
the currently shipped direct-answer default is pinned instead so a silent flip
in either direction still fails here.
"""

import inspect

from src.agents.tutor.models import TeachingStrategy
from src.agents.tutor.strategy import select_teaching_strategy
from src.graph.state import AgentState
from src.schemas.chat import TutorRequest

try:  # #131 / PR #137 introduces the single source of truth.
    from src.schemas.conversation import SOCRATIC_FIRST_DEFAULT
    from src.schemas.conversation import resolve_socratic_mode as _resolve_socratic_mode
except ImportError:  # pragma: no cover - exercised on pre-#131 checkouts
    SOCRATIC_FIRST_DEFAULT = False
    _resolve_socratic_mode = None

HAS_SOCRATIC_POLICY = _resolve_socratic_mode is not None
EXPECTED_POLICY_DEFAULT = SOCRATIC_FIRST_DEFAULT


def _policy_default() -> bool:
    if _resolve_socratic_mode is not None:
        return _resolve_socratic_mode(None)
    return EXPECTED_POLICY_DEFAULT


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
    request = TutorRequest(question="What is a cell?")
    assert AgentState().socratic_mode == EXPECTED_POLICY_DEFAULT
    if HAS_SOCRATIC_POLICY:
        # Omitted means "no preference"; the policy resolves it later.
        assert request.socratic_mode is None
    else:
        assert request.socratic_mode is False

    from src.agents.tutor_agent import TutorAgent

    agent_default = inspect.signature(TutorAgent.answer).parameters["socratic_mode"].default
    assert agent_default == EXPECTED_POLICY_DEFAULT

    from src.graph.orchestrator import run_graph

    graph_default = inspect.signature(run_graph).parameters["socratic_mode"].default
    assert graph_default == EXPECTED_POLICY_DEFAULT


def test_default_hint_and_reveal_are_off():
    state = AgentState()
    assert state.hint_level == 0
    assert state.reveal_answer is False

    request = TutorRequest(question="What is a cell?")
    assert request.hint_level == 0
    assert request.reveal_answer is False


def test_omitted_mode_resolves_to_policy_default():
    """An ordinary question follows the policy default, not a stale literal."""
    mode = _policy_default()
    expected = TeachingStrategy.SOCRATIC if mode else TeachingStrategy.DIRECT_EXPLANATION

    assert _strategy(user_message="What is osmosis?", socratic_mode=mode) == expected
    if HAS_SOCRATIC_POLICY:
        request = TutorRequest(question="What is osmosis?")
        assert request.socratic_mode is None
        assert _resolve_socratic_mode(request.socratic_mode) is EXPECTED_POLICY_DEFAULT


def test_explicit_false_stays_direct():
    """An explicit opt-out must not be swallowed by a Socratic-first default."""
    assert (
        _strategy(user_message="What is osmosis?", socratic_mode=False)
        == TeachingStrategy.DIRECT_EXPLANATION
    )
    if HAS_SOCRATIC_POLICY:
        assert _resolve_socratic_mode(False) is False


def test_explicit_true_stays_socratic():
    assert (
        _strategy(user_message="What is osmosis?", socratic_mode=True) == TeachingStrategy.SOCRATIC
    )
    if HAS_SOCRATIC_POLICY:
        assert _resolve_socratic_mode(True) is True


def test_reveal_answer_forces_direct_policy():
    if not HAS_SOCRATIC_POLICY:
        return
    assert _resolve_socratic_mode(None, reveal_answer=True) is False
    assert _resolve_socratic_mode(True, reveal_answer=True) is False


def test_socratic_policy_is_actually_socratic_first():
    """Do not let the guard derive its expectation from a changed constant."""
    if not HAS_SOCRATIC_POLICY:
        return
    assert SOCRATIC_FIRST_DEFAULT is True
    assert _resolve_socratic_mode(None) is True
    assert _resolve_socratic_mode(False) is False
    assert (
        _strategy(user_message="What is osmosis?", socratic_mode=_resolve_socratic_mode(False))
        == TeachingStrategy.DIRECT_EXPLANATION
    )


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

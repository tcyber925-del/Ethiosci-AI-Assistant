"""Deterministic tests for Socratic turn progression and hint escalation (#134)."""

import pytest

from src.agents.tutor.socratic_progression import (
    CONSOLIDATED,
    DIRECT_EXPLANATION,
    GUIDED_DISCOVERY,
    HINT_1,
    HINT_2,
    HINT_3,
    INFERRED_CORRECT,
    INFERRED_INCORRECT,
    INFERRED_PARTIAL,
    INFERRED_TRANSFER,
    MAX_UNDERSTANDING_LENGTH,
    OBSERVED_ATTEMPT,
    OBSERVED_STUCK,
    SUPPORT_LADDER,
    UNDERSTANDING_CHECK,
    WORKED_EXAMPLE,
    classify_learner_message,
    extract_guiding_question,
    finalize_socratic_turn,
    plan_socratic_turn,
)
from src.agents.tutor.tutor import TutorSynthesisAgent
from src.graph.nodes.tutor import TutorNode
from src.graph.state import AgentState


class CapturingRouter:
    """Minimal router that records the messages it was asked to send."""

    last_model = "test-model"
    active_model = "test-model"

    def __init__(self, content: str = "What do you already know about it?"):
        self.content = content
        self.messages: list[dict] | None = None

    async def route(self, messages, **_kwargs):
        self.messages = messages
        return {"content": self.content, "model": "test-model", "confidence": 0.9}


def _system(router: CapturingRouter) -> str:
    assert router.messages is not None
    return router.messages[0]["content"]


def _state(**overrides) -> AgentState:
    values = {
        "user_message": "What is photosynthesis?",
        "socratic_mode": True,
        "topic": "Photosynthesis",
    }
    values.update(overrides)
    return AgentState(**values)


# ---------------------------------------------------------------------------
# Learner signal classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "I don't know",
        "I do not know",
        "idk",
        "not sure",
        "I'm confused",
        "I'm stuck",
        "",
        "I need a hint",
    ],
)
def test_stuck_messages_are_observed_as_stuck(message):
    assert classify_learner_message(message).is_stuck


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("Just explain it to me", "request_explanation"),
        ("Give me the final answer", "request_answer"),
        ("Plants use sunlight to make food", "attempt"),
    ],
)
def test_explicit_requests_are_not_treated_as_stuck(message, kind):
    signal = classify_learner_message(message)
    assert signal.kind == kind
    assert not signal.is_stuck


# ---------------------------------------------------------------------------
# Support ladder
# ---------------------------------------------------------------------------


def test_repeated_confusion_escalates_one_step_at_a_time():
    stage = ""
    previous = "What is chlorophyll?"
    expected = [
        HINT_1,
        HINT_2,
        HINT_3,
        WORKED_EXAMPLE,
        DIRECT_EXPLANATION,
    ]
    for expected_stage in expected:
        plan = plan_socratic_turn(
            stage=stage,
            previous_question=previous,
            learner_message="I still don't know",
        )
        assert plan.stage == expected_stage
        # Every escalation keeps the old question visible and says not to repeat it.
        assert "do NOT repeat" in plan.guidance
        assert "What is chlorophyll?" in plan.guidance
        stage = plan.stage


def test_first_stuck_message_gets_a_guiding_question_not_a_hint():
    plan = plan_socratic_turn(stage="", learner_message="I don't know")
    assert plan.stage == GUIDED_DISCOVERY


def test_direct_explanation_is_the_ceiling_of_the_support_ladder():
    plan = plan_socratic_turn(stage=DIRECT_EXPLANATION, learner_message="I don't know")
    assert plan.stage == DIRECT_EXPLANATION


def test_client_hint_level_is_a_support_floor():
    plan = plan_socratic_turn(stage=GUIDED_DISCOVERY, hint_level=3, learner_message="")
    assert plan.stage == HINT_3


def test_hint_level_never_lowers_an_advanced_stage():
    plan = plan_socratic_turn(stage=WORKED_EXAMPLE, hint_level=1, learner_message="Green")
    assert plan.stage == WORKED_EXAMPLE


# ---------------------------------------------------------------------------
# Explicit requests and reveal-answer semantics
# ---------------------------------------------------------------------------


def test_explicit_explanation_request_is_honored():
    plan = plan_socratic_turn(
        stage=GUIDED_DISCOVERY,
        learner_message="Please explain it, I don't get it",
    )
    assert plan.stage == WORKED_EXAMPLE
    assert "explicitly asked for an explanation" in plan.guidance


def test_explicit_explanation_request_overrides_a_check_stage():
    plan = plan_socratic_turn(
        stage=UNDERSTANDING_CHECK,
        understanding=INFERRED_CORRECT,
        learner_message="Please explain it instead",
    )
    assert plan.stage == WORKED_EXAMPLE
    assert "explicitly asked for an explanation" in plan.guidance


def test_reveal_answer_overrides_hint_escalation():
    plan = plan_socratic_turn(
        stage=HINT_1,
        hint_level=3,
        reveal_answer=True,
        learner_message="Give me the answer",
    )
    assert plan.stage == UNDERSTANDING_CHECK
    assert "complete answer" in plan.guidance
    assert "Narrow the possibilities" not in plan.guidance


# ---------------------------------------------------------------------------
# Recording the tutor outcome
# ---------------------------------------------------------------------------


def test_correct_answer_moves_to_understanding_check_not_mastery():
    outcome = finalize_socratic_turn(
        stage=GUIDED_DISCOVERY,
        learner_message="Plants use sunlight, water and CO2 to make glucose.",
        answer="Exactly right! You connected the inputs to the products. Now, what would "
        "happen to the plant if you moved it to a dark room?",
    )
    assert outcome.stage == UNDERSTANDING_CHECK
    assert outcome.understanding == INFERRED_CORRECT
    assert outcome.stage != CONSOLIDATED


def test_transfer_check_can_consolidate_after_a_second_correct_answer():
    outcome = finalize_socratic_turn(
        stage=UNDERSTANDING_CHECK,
        learner_message="It would stop making glucose because light is needed.",
        answer="Perfect, that is the transfer. You applied the idea to a new situation.",
    )
    assert outcome.stage == CONSOLIDATED
    assert outcome.understanding == INFERRED_TRANSFER


def test_misconception_escalates_support_and_records_incorrect():
    outcome = finalize_socratic_turn(
        stage=HINT_1,
        learner_message="Plants eat soil.",
        answer="That's not quite right. Plants make food from light, water and CO2.",
        misconception_detected=True,
    )
    assert outcome.stage == HINT_2
    assert outcome.understanding == INFERRED_INCORRECT


def test_partial_answer_gets_targeted_support_without_mastery():
    outcome = finalize_socratic_turn(
        stage=GUIDED_DISCOVERY,
        learner_message="It makes oxygen.",
        answer="You are partially right: oxygen is a product, but what is the plant's "
        "main product?",
    )
    assert outcome.understanding == INFERRED_PARTIAL
    assert outcome.stage == HINT_1


def test_stuck_learner_never_gets_a_mastery_claim_from_a_positive_reply():
    outcome = finalize_socratic_turn(
        stage=HINT_2,
        learner_message="I don't know",
        answer="Good question! Here is a hint: think about the green pigment.",
    )
    assert outcome.understanding == OBSERVED_STUCK
    assert outcome.stage == HINT_2


def test_repeating_the_same_question_escalates_next_turn():
    outcome = finalize_socratic_turn(
        stage=HINT_1,
        previous_question="What is chlorophyll?",
        learner_message="I don't know",
        answer="What is chlorophyll?",
    )
    assert outcome.stage == HINT_2
    assert outcome.understanding == OBSERVED_STUCK


def test_reveal_answer_does_not_count_as_learner_mastery():
    outcome = finalize_socratic_turn(
        stage=UNDERSTANDING_CHECK,
        learner_message="Give me the final answer",
        answer="Correct, the answer is that chlorophyll absorbs red and blue light.",
    )
    assert outcome.stage == UNDERSTANDING_CHECK
    assert outcome.understanding != INFERRED_TRANSFER


def test_a_question_in_the_reply_is_not_an_affirmation():
    outcome = finalize_socratic_turn(
        stage=GUIDED_DISCOVERY,
        learner_message="Chlorophyll?",
        answer="Is that correct? What makes you say chlorophyll?",
    )
    assert outcome.stage == GUIDED_DISCOVERY
    assert outcome.understanding == OBSERVED_ATTEMPT


def test_guiding_question_extraction():
    answer = "Good thinking. First, recall the chloroplast. Which pigment absorbs light?"
    assert extract_guiding_question(answer) == "Which pigment absorbs light?"
    assert extract_guiding_question("No question here.") == ""


# ---------------------------------------------------------------------------
# Continuity, topic changes, and compatibility
# ---------------------------------------------------------------------------


def test_state_survives_follow_up_turn():
    first = plan_socratic_turn(stage="", learner_message="I don't know")
    first_outcome = finalize_socratic_turn(
        stage=first.stage,
        previous_question="",
        learner_message="I don't know",
        answer="Let's start simple. Chlorophyll absorbs light. What color is it?",
    )
    assert first_outcome.stage == GUIDED_DISCOVERY
    assert first_outcome.next_question == "What color is it?"

    second = plan_socratic_turn(
        stage=first_outcome.stage,
        previous_question=first_outcome.next_question,
        learner_message="I still don't know",
    )
    second_outcome = finalize_socratic_turn(
        stage=second.stage,
        previous_question=second.previous_question,
        learner_message="I still don't know",
        answer="Let's try a smaller step. Chlorophyll is the green pigment. "
        "Which part of the plant cell holds it?",
    )
    assert second_outcome.stage == HINT_1
    assert second_outcome.understanding == OBSERVED_STUCK
    assert second_outcome.next_question == "Which part of the plant cell holds it?"

    follow_up = plan_socratic_turn(
        stage=second_outcome.stage,
        understanding=second_outcome.understanding,
        previous_question=second_outcome.next_question,
        learner_message="I think the chloroplast?",
    )
    assert follow_up.stage == HINT_1
    assert "Which part of the plant cell holds it?" in follow_up.guidance


def test_topic_switch_does_not_inherit_other_topic_support():
    photosynthesis_stage = HINT_3
    # A new topic has no persisted row, so the graph passes empty state.
    respiration_plan = plan_socratic_turn(
        stage="",
        focus="",
        previous_question="",
        learner_message="How do mitochondria make ATP?",
        topic="Cellular Respiration",
    )
    assert photosynthesis_stage == HINT_3
    assert respiration_plan.stage == GUIDED_DISCOVERY
    assert respiration_plan.focus == "Cellular Respiration"


@pytest.mark.asyncio
async def test_graph_socratic_turn_escalates_and_persists_new_question():
    router = CapturingRouter("Let's narrow it down. Chlorophyll is a pigment. What color is it?")
    state = await TutorNode(router)(
        _state(
            user_message="I still don't know",
            socratic_stage=HINT_1,
            socratic_focus="chlorophyll",
            socratic_understanding=OBSERVED_ATTEMPT,
            socratic_next_question="What is chlorophyll?",
        )
    )

    system = _system(router)
    assert "## Socratic turn guidance" in system
    assert HINT_2 in system
    assert "What is chlorophyll?" in system
    assert state.socratic_stage == HINT_2
    assert state.socratic_understanding == OBSERVED_STUCK
    assert state.socratic_next_question == "What color is it?"
    assert state.guiding_question == "What color is it?"


@pytest.mark.asyncio
async def test_non_socratic_tutor_leaves_socratic_state_untouched():
    router = CapturingRouter("A direct answer.")
    state = await TutorNode(router)(
        _state(
            socratic_mode=False,
            socratic_stage=HINT_2,
            socratic_next_question="What is chlorophyll?",
        )
    )

    assert state.socratic_stage == HINT_2
    assert state.socratic_next_question == "What is chlorophyll?"
    assert "Socratic turn guidance" not in _system(router)


@pytest.mark.asyncio
async def test_agentic_tutor_receives_turn_guidance():
    router = CapturingRouter("What do you think?")
    await TutorSynthesisAgent(router).generate(
        user_message="I don't know",
        evidence_items=[],
        evidence_synthesis="",
        grade_level=9,
        language="en",
        socratic_mode=True,
        hint_level=0,
        reveal_answer=False,
        learner_profile_block="",
        messages=[],
        intent="tutor",
        misconception_detected=False,
        student_misconceptions=[],
        turn_guidance="## Socratic turn guidance\n- Do NOT repeat the previous question.",
    )
    assert "## Socratic turn guidance" in _system(router)


# ---------------------------------------------------------------------------
# Persisted values fit the database columns
# ---------------------------------------------------------------------------


def test_persisted_values_fit_their_columns():
    for stage in SUPPORT_LADDER + (UNDERSTANDING_CHECK, CONSOLIDATED):
        assert len(stage) <= 30
    for understanding in (
        OBSERVED_STUCK,
        OBSERVED_ATTEMPT,
        INFERRED_PARTIAL,
        INFERRED_CORRECT,
        INFERRED_INCORRECT,
        INFERRED_TRANSFER,
    ):
        assert len(understanding) <= MAX_UNDERSTANDING_LENGTH

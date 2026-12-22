"""Deterministic tests for Socratic turn progression and hint escalation (#134)."""

from uuid import uuid4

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
from src.agents.tutor.tutor import HINT_PROMPTS as AGENT_HINT_PROMPTS
from src.agents.tutor.tutor import TutorSynthesisAgent
from src.core.memory.socratic_manager import SocraticManager
from src.graph.nodes.tutor import HINT_PROMPTS as GRAPH_HINT_PROMPTS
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
        ("I can't explain it", "attempt"),
        ("Can you explain it?", "request_explanation"),
        ("Please explain this", "request_explanation"),
        ("Explain the difference", "request_explanation"),
        ("What is the answer I gave before?", "attempt"),
        ("What is the answer?", "request_answer"),
        ("What is the answer to question 2?", "request_answer"),
        ("Tell me the answer I gave before?", "attempt"),
    ],
)
def test_explicit_requests_are_not_treated_as_stuck(message, kind):
    signal = classify_learner_message(message)
    assert signal.kind == kind
    assert not signal.is_stuck


def test_hint_request_has_an_explicit_classification():
    signal = classify_learner_message("I need a hint")
    assert signal.kind == "hint_request"
    assert signal.is_stuck


@pytest.mark.parametrize(
    "message",
    [
        "I think the answer is glucose",
        "my answer is oxygen",
        "The answer is 42",
        "I think the final answer is glucose",
        "The final answer is 42",
    ],
)
def test_declarative_attempts_are_not_answer_requests(message):
    assert classify_learner_message(message).kind == "attempt"


@pytest.mark.parametrize(
    "message",
    [
        "Give me the answer",
        "What is the answer?",
        "Show me the final answer",
        "Tell me the answer",
        "Final answer?",
        "Reveal the answer",
    ],
)
def test_imperative_answer_requests_are_recognized(message):
    assert classify_learner_message(message).kind == "request_answer"


@pytest.mark.parametrize(
    "message",
    [
        "The reveal happens in the next chapter",
        "I think the reveal is later",
    ],
)
def test_declarative_reveal_is_not_an_answer_request(message):
    assert classify_learner_message(message).kind == "attempt"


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


@pytest.mark.parametrize(
    ("message", "reveal"),
    [
        ("I don't know", True),
        ("Give me the answer", False),
    ],
)
def test_direct_answer_guidance_has_no_check_or_transfer_instruction(message, reveal):
    plan = plan_socratic_turn(
        stage=HINT_2,
        hint_level=3,
        reveal_answer=reveal,
        learner_message=message,
    )
    guidance = plan.guidance.lower()
    assert "complete answer" in guidance
    assert "transfer" not in guidance
    assert "understanding-check question" not in guidance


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
        answer="You are partially right: oxygen is a product. What is the plant's " "main product?",
    )
    assert outcome.understanding == INFERRED_PARTIAL
    assert outcome.stage == HINT_1


def test_affirmation_contrast_inside_a_question_is_not_partial():
    outcome = finalize_socratic_turn(
        stage=GUIDED_DISCOVERY,
        learner_message="Light is needed.",
        answer="You're right that light matters, but what are the products?",
    )
    assert outcome.understanding == OBSERVED_ATTEMPT


def test_generic_misconception_explanation_does_not_escalate():
    outcome = finalize_socratic_turn(
        stage=HINT_1,
        learner_message="What is photosynthesis?",
        answer="A common misconception is that plants eat soil. They actually make "
        "glucose from light, water and carbon dioxide.",
        misconception_detected=True,
    )
    assert outcome.stage == HINT_1
    assert outcome.understanding != INFERRED_INCORRECT


def test_generic_misconception_with_meta_sentence_does_not_escalate():
    outcome = finalize_socratic_turn(
        stage=HINT_1,
        learner_message="How do plants get food?",
        answer="A common misconception is that plants eat soil. This is incorrect - "
        "plants make glucose from light, water and carbon dioxide.",
        misconception_detected=True,
    )
    assert outcome.stage == HINT_1
    assert outcome.understanding != INFERRED_INCORRECT


@pytest.mark.parametrize(
    ("stage", "learner_message", "answer"),
    [
        (
            HINT_2,
            "It makes oxygen.",
            "Not exactly. The correct answer is that plants make glucose and oxygen.",
        ),
        (
            GUIDED_DISCOVERY,
            "Maybe water?",
            "The correct equation is 6CO2 + 6H2O -> C6H12O6 + 6O2.",
        ),
        (
            UNDERSTANDING_CHECK,
            "Energy?",
            "The correct way to think about it is light energy in, chemical energy out.",
        ),
    ],
)
def test_explanatory_correct_wording_is_not_learner_affirmation(stage, learner_message, answer):
    outcome = finalize_socratic_turn(
        stage=stage,
        learner_message=learner_message,
        answer=answer,
    )
    assert outcome.understanding == OBSERVED_ATTEMPT
    assert outcome.stage == stage


def test_consolidated_stage_is_not_demoted_by_a_further_affirmation():
    outcome = finalize_socratic_turn(
        stage=CONSOLIDATED,
        learner_message="It would stop making glucose.",
        answer="Exactly right, you applied the idea correctly.",
    )
    assert outcome.stage == CONSOLIDATED
    assert outcome.understanding == INFERRED_TRANSFER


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


@pytest.mark.parametrize(
    ("stage", "expected"),
    [
        (UNDERSTANDING_CHECK, WORKED_EXAMPLE),
        (CONSOLIDATED, UNDERSTANDING_CHECK),
    ],
)
def test_stuck_at_a_check_stage_escalates_support(stage, expected):
    plan = plan_socratic_turn(
        stage=stage,
        previous_question="What is the product?",
        learner_message="I don't know",
    )
    assert plan.stage == expected


@pytest.mark.parametrize(
    ("stage", "expected"),
    [
        (UNDERSTANDING_CHECK, WORKED_EXAMPLE),
        (CONSOLIDATED, UNDERSTANDING_CHECK),
    ],
)
def test_repeated_question_escalates_out_of_a_check_stage(stage, expected):
    outcome = finalize_socratic_turn(
        stage=stage,
        previous_question="What is the product?",
        learner_message="I think glucose",
        answer="What is the product?",
    )
    assert outcome.stage == expected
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
async def test_topic_switch_uses_real_per_topic_state(db_session):
    manager = SocraticManager()
    user_id = uuid4()
    await manager.update_state(
        user_id=user_id,
        topic="Photosynthesis",
        db=db_session,
        updates={"socratic_stage": HINT_3, "current_focus": "chlorophyll"},
    )
    await manager.update_state(
        user_id=user_id,
        topic="Cellular Respiration",
        db=db_session,
        updates={"socratic_stage": GUIDED_DISCOVERY, "current_focus": "mitochondria"},
    )

    photosynthesis = await manager.get_state(user_id, "Photosynthesis", db_session)
    respiration = await manager.get_state(user_id, "Cellular Respiration", db_session)
    assert photosynthesis is not None
    assert photosynthesis.socratic_stage == HINT_3
    assert respiration is not None
    assert respiration.socratic_stage == GUIDED_DISCOVERY

    plan = plan_socratic_turn(
        stage=respiration.socratic_stage,
        focus=respiration.current_focus or "",
        previous_question="",
        learner_message="How do mitochondria make ATP?",
        topic="Cellular Respiration",
    )
    assert plan.stage == GUIDED_DISCOVERY
    assert plan.focus == "mitochondria"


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
async def test_graph_hint_prompt_follows_the_planned_stage():
    router = CapturingRouter("Let's work one example. If 2 x 3 = 6, what is 2 x 4?")
    await TutorNode(router)(
        _state(
            user_message="Maybe glucose?",
            socratic_stage=WORKED_EXAMPLE,
            hint_level=1,
        )
    )
    system = _system(router)
    assert "worked example" in system.lower()
    assert GRAPH_HINT_PROMPTS[1] not in system


@pytest.mark.asyncio
async def test_agentic_hint_prompt_follows_the_planned_stage():
    router = CapturingRouter("Let's work one example. If 2 x 3 = 6, what is 2 x 4?")
    await TutorNode(router)(
        _state(
            user_message="Maybe glucose?",
            socratic_stage=WORKED_EXAMPLE,
            hint_level=1,
            evidence_items=[{"id": "1", "content": "Example evidence"}],
        )
    )
    system = _system(router)
    assert "worked example" in system.lower()
    assert AGENT_HINT_PROMPTS[1] not in system


@pytest.mark.asyncio
async def test_answer_request_suppresses_a_stale_client_hint():
    router = CapturingRouter("The answer is that plants make glucose.")
    await TutorNode(router)(
        _state(
            user_message="Give me the answer",
            socratic_stage=HINT_1,
            hint_level=3,
        )
    )
    system = _system(router)
    assert GRAPH_HINT_PROMPTS[3] not in system
    assert "complete answer" in system.lower()


@pytest.mark.asyncio
async def test_revise_pass_does_not_advance_socratic_state_twice():
    router = CapturingRouter(
        "Exactly right! You connected light to glucose. Now apply it: what would "
        "happen to the plant in a dark room?"
    )
    node = TutorNode(router)
    state = _state(
        user_message="Plants use light, water and CO2 to make glucose.",
        socratic_stage=GUIDED_DISCOVERY,
        socratic_next_question="What do plants need to make food?",
    )

    state = await node(state)
    assert state.socratic_stage == UNDERSTANDING_CHECK
    assert state.socratic_understanding == INFERRED_CORRECT

    # The graph's revise -> tutor edge runs the node again with the same
    # learner message. It must not re-plan or re-finalize that turn.
    state = await node(state)
    assert state.socratic_stage == UNDERSTANDING_CHECK
    assert state.socratic_understanding == INFERRED_CORRECT
    # Re-entry reuses the pre-finalization stage snapshot, not the finalized
    # state, so the prompt guidance stays consistent across the revise pass.
    assert "Support stage: guided_discovery" in _system(router)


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
async def test_agentic_misconception_is_recorded_in_non_socratic_mode():
    router = CapturingRouter("That's not quite right. Plants make glucose, they do not eat soil.")
    state = await TutorNode(router)(
        _state(
            socratic_mode=False,
            user_message="Plants eat soil.",
            evidence_items=[{"id": "1", "content": "Example evidence"}],
        )
    )
    assert state.misconception_detected is True
    assert "not quite right" in state.misconception_correction.lower()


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

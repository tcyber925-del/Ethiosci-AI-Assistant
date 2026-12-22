"""Deterministic Socratic turn progression and hint escalation.

The graph already persists a small Socratic state per ``(user, topic)``
(``MemorySocraticState``), but nothing advanced it: the tutor read the stage
back and wrote the same value out again. This module is the missing policy. It
is deliberately a pure state machine so every transition is testable without
an LLM:

    guided_discovery -> hint_1 -> hint_2 -> hint_3
        -> worked_example -> direct_explanation
    any of the above --correct answer--> understanding_check
    understanding_check --correct answer--> consolidated

Support only ever increases while the learner stays stuck, and the previous
question is always carried forward so the tutor is told not to repeat it.
Understanding is recorded as *evidence*: ``observed:*`` values come from what
the learner explicitly said, ``inferred:*`` values are the tutor's reading of
its own reply. A single correct answer never marks a topic as mastered.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Stages persisted in MemorySocraticState.socratic_stage (String(30)).
GUIDED_DISCOVERY = "guided_discovery"
HINT_1 = "hint_1"
HINT_2 = "hint_2"
HINT_3 = "hint_3"
WORKED_EXAMPLE = "worked_example"
DIRECT_EXPLANATION = "direct_explanation"
UNDERSTANDING_CHECK = "understanding_check"
CONSOLIDATED = "consolidated"

#: Ordered support ladder used while a learner is stuck.
SUPPORT_LADDER: tuple[str, ...] = (
    GUIDED_DISCOVERY,
    HINT_1,
    HINT_2,
    HINT_3,
    WORKED_EXAMPLE,
    DIRECT_EXPLANATION,
)

# Understanding values persisted in MemorySocraticState.student_understanding
# (String(20)). The prefix separates observed learner evidence from inference.
UNDERSTANDING_NONE = "none"
OBSERVED_STUCK = "observed:stuck"
OBSERVED_ATTEMPT = "observed:attempt"
OBSERVED_REQUEST = "observed:request"
INFERRED_PARTIAL = "inferred:partial"
INFERRED_CORRECT = "inferred:correct"
INFERRED_INCORRECT = "inferred:incorrect"
INFERRED_TRANSFER = "inferred:transfer"

#: Every value is shorter than the database column limit.
MAX_UNDERSTANDING_LENGTH = 20

_STUCK_PATTERNS = (
    r"\b(?:do not|don't|dont)\s*know\b",
    r"\bidk\b",
    r"\bnot\s+sure\b",
    r"\bno\s+idea\b",
    r"\bconfus(?:ed|ing)\b",
    r"\bstuck\b",
    r"\b(?:do not|don't|dont)\s*understand\b",
    r"\bgive\s+up\b",
    r"\bhelp\s+me\b",
)

_EXPLANATION_REQUEST_PATTERNS = (
    r"^\s*(?:just\s+|please\s+)?explain\b",
    r"\b(?:can|could|would)\s+you\s+explain\b",
    r"\bplease\s+explain\b",
    r"\bworked\s+example\b",
    r"\bshow\s+me\s+(?:an?\s+)?example\b",
    r"\bjust\s+tell\s+me\b",
    r"\btell\s+me\s+(?:how|why)\b",
    r"\btell\s+me\s+the\s+(?:difference|reason|steps?)\b",
    r"\bwalk\s+me\s+through\b",
)

_ANSWER_REQUEST_PATTERNS = (
    r"\b(?:give|show|tell)\s+me\s+(?:the\s+)?(?:final\s+|correct\s+)?answer"
    r"(?:\s+to\s+(?:question|q)\s*\d+)?\s*\??\s*$",
    # Anchored to the end: "What is the answer I gave before?" is a meta
    # question, not a request for the tutor's answer.
    r"\bwhat(?:'s|\s+is)\s+the\s+(?:final\s+|correct\s+)?answer"
    r"(?:\s+to\s+(?:question|q)\s*\d+)?\s*\??\s*$",
    # Standalone form only: "The final answer is 42" is a declarative attempt.
    r"^\s*(?:the\s+)?final\s+answer\s*\??\s*$",
    r"\banswer\s+it\s+for\s+me\b",
    # Likewise, require an imperative/standalone reveal rather than any
    # sentence that happens to contain the word.
    r"^\s*(?:please\s+)?reveal(?:\s+(?:the\s+)?answer)?\s*\??\s*$",
)

_AFFIRMATION_PATTERNS = (
    r"\bexactly\b",
    r"^\s*(?:yes,?\s+)?correct\b",
    r"\bthat'?s\s+correct\b",
    r"\byou'?re\s+correct\b",
    r"\byou\s+are\s+correct\b",
    r"\bthat'?s\s+right\b",
    r"\byou'?re\s+right\b",
    r"\byou\s+got\s+it\b",
    r"\bwell\s+done\b",
    r"\bgood\s+(?:job|reasoning|thinking|answer|work)\b",
    r"\bgreat\s+(?:job|reasoning|thinking|answer|work)\b",
    r"\bnice\s+(?:work|reasoning)\b",
    r"\bperfect\b",
    r"\bspot\s+on\b",
    r"\byes\b",
)

#: Explanatory wording that happens to contain an affirmation word but says
#: nothing about the learner's answer.
_META_EXPLANATION_PATTERNS = (
    r"\bthe\s+correct\s+(?:answer|equation|way|formula|response|value|option|choice|statement)\b",
    r"\bnot\s+exactly\b",
)

_NEGATION_CUES = (
    "not",
    "n't",
    "incorrect",
    "wrong",
    "never",
    "no,",
    "cannot",
    "can't",
)

_PARTIAL_PATTERNS = (
    r"\bpartially\b",
    r"\bpartly\b",
    r"\bhalf\s+right\b",
    r"\byou'?re\s+close\b",
    r"\balmost\b",
    r"\bsome\s+of\s+that\b",
    r"\bgood\s+start\b",
    r"\bincomplete\b",
    r"\byou'?re\s+right\s+that\b",
)

_CONTRAST_CUES = ("but", "however", "although", "though")

_EXPLANATORY_MISCONCEPTION = re.compile(r"\b(?:a|the)\s+common\s+misconception\s+is\b")
_LEARNER_REFERENCE = re.compile(r"\b(?:you|your|you're|you are)\b")


@dataclass(frozen=True)
class LearnerSignal:
    """What the latest learner message explicitly tells us."""

    kind: str  # empty | stuck | hint_request | request_explanation | request_answer | attempt

    @property
    def is_stuck(self) -> bool:
        return self.kind in ("empty", "stuck", "hint_request")


@dataclass(frozen=True)
class SocraticTurnPlan:
    """The support decision for the current turn, before the tutor answers."""

    stage: str
    focus: str
    previous_question: str
    signal: LearnerSignal
    guidance: str


@dataclass(frozen=True)
class SocraticTurnOutcome:
    """The state written back after the tutor has answered."""

    stage: str
    understanding: str
    next_question: str


def _matches(text: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(pattern, text) for pattern in patterns)


def classify_learner_message(message: str | None) -> LearnerSignal:
    """Classify explicit learner intent with deterministic phrase rules."""
    text = (message or "").strip().lower()
    if not text:
        return LearnerSignal("empty")
    # An explicit request outranks "stuck": a learner who says
    # "I don't know, just explain" asked for an explanation.
    if _matches(text, _ANSWER_REQUEST_PATTERNS):
        return LearnerSignal("request_answer")
    if _matches(text, _EXPLANATION_REQUEST_PATTERNS):
        return LearnerSignal("request_explanation")
    # Check hints before the generic stuck patterns so "I need a hint" has an
    # explicit, stable classification.
    if _matches(text, (r"\b(?:a\s+)?hint\b", r"\bclue\b")):
        return LearnerSignal("hint_request")
    if _matches(text, _STUCK_PATTERNS):
        return LearnerSignal("stuck")
    return LearnerSignal("attempt")


def normalize_stage(stage: str | None) -> str:
    value = (stage or "").strip().lower()
    if value in SUPPORT_LADDER or value in (UNDERSTANDING_CHECK, CONSOLIDATED):
        return value
    return GUIDED_DISCOVERY


_HINT_LEVEL_BY_STAGE = {HINT_1: 1, HINT_2: 2, HINT_3: 3}


def hint_level_for_stage(stage: str | None) -> int:
    """Map a resolved support stage to the legacy hint prompt level.

    Only the three hint stages have a hint prompt. Explanations, worked
    examples and check stages return 0 so a stale client hint cannot
    contradict the planned stage.
    """
    return _HINT_LEVEL_BY_STAGE.get(normalize_stage(stage), 0)


def escalate_stage(stage: str | None) -> str:
    """Increase support by exactly one step, never cycling backwards.

    ``CONSOLIDATED`` deliberately falls back to ``UNDERSTANDING_CHECK``: a
    learner who needs more support after a transfer pass is checked again
    rather than being pushed into a re-teach ladder they may not need.
    """
    normalized = normalize_stage(stage)
    if normalized in SUPPORT_LADDER:
        index = SUPPORT_LADDER.index(normalized)
        return SUPPORT_LADDER[min(index + 1, len(SUPPORT_LADDER) - 1)]
    if normalized == CONSOLIDATED:
        return UNDERSTANDING_CHECK
    return WORKED_EXAMPLE  # understanding_check -> re-teach differently


def _stage_after_incorrect(stage: str) -> str:
    if stage in (UNDERSTANDING_CHECK, CONSOLIDATED):
        return WORKED_EXAMPLE
    return escalate_stage(stage)


def _floor_by_hint(stage: str, hint_level: int) -> str:
    """Respect a client hint level as a minimum support step."""
    if hint_level <= 0 or stage in (UNDERSTANDING_CHECK, CONSOLIDATED):
        return stage
    desired = SUPPORT_LADDER[min(hint_level, len(SUPPORT_LADDER) - 1)]
    return SUPPORT_LADDER[max(SUPPORT_LADDER.index(stage), SUPPORT_LADDER.index(desired))]


def _at_least(stage: str, minimum: str) -> str:
    if stage not in SUPPORT_LADDER:
        return stage
    return SUPPORT_LADDER[max(SUPPORT_LADDER.index(stage), SUPPORT_LADDER.index(minimum))]


def _truncate(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def build_turn_guidance(
    *,
    stage: str,
    signal: LearnerSignal,
    previous_question: str,
    understanding: str,
    direct_answer: bool = False,
) -> str:
    """Build the prompt block that tells the tutor how to respond this turn."""
    lines = ["## Socratic turn guidance", f"- Support stage: {stage}."]
    if previous_question:
        lines.append(
            "- Previous question (do NOT repeat it verbatim): "
            f'"{_truncate(previous_question, 240)}"'
        )

    if direct_answer:
        # One instruction only: never mix this with a check/transfer step.
        lines.append(
            "- The learner asked for the answer. Give the complete answer with a full "
            "explanation and do not escalate hints or ask another open-ended question."
        )
        return "\n".join(lines)

    if signal.kind == "request_explanation":
        lines.append(
            "- The learner explicitly asked for an explanation. Provide it (and a worked "
            "example when useful) instead of asking another guiding question."
        )
    elif signal.is_stuck:
        lines.append(
            "- The learner is stuck. Increase support instead of repeating the question: "
            "give a smaller step, a concrete example, or one simpler question."
        )

    if stage in SUPPORT_LADDER and stage != DIRECT_EXPLANATION:
        lines.append(
            "- If the learner's latest message is a correct answer, say briefly why it is "
            "right and ask a transfer question; do not declare the topic mastered."
        )

    if stage == GUIDED_DISCOVERY:
        lines.append("- Ask ONE focused guiding question about the learner's latest message.")
    elif stage == HINT_1:
        lines.append("- Give a broad nudge toward the right concept, without the answer.")
    elif stage == HINT_2:
        lines.append(
            "- Narrow the possibilities: point at the relevant process, structure, or principle."
        )
    elif stage == HINT_3:
        lines.append(
            "- Give a very specific clue that nearly reaches the answer, but let the "
            "learner state the conclusion."
        )
    elif stage == WORKED_EXAMPLE:
        lines.append(
            "- Give a short prerequisite explanation and a worked example, then ask one "
            "simple check question."
        )
    elif stage == DIRECT_EXPLANATION:
        lines.append(
            "- Explain directly and concisely. End with one simple check question instead "
            "of another open-ended question."
        )
    elif stage == UNDERSTANDING_CHECK:
        if understanding == INFERRED_CORRECT:
            lines.append(
                "- The learner's last answer was correct. Say briefly why, then ask a "
                "transfer question that applies the idea to a new situation. Do not claim "
                "mastery from one correct answer."
            )
        else:
            lines.append(
                "- Ask ONE short understanding-check question about the idea just "
                "explained. Do not introduce a new topic."
            )
    elif stage == CONSOLIDATED:
        lines.append(
            "- The learner transferred the idea successfully. Confirm briefly and offer "
            "one harder extension; do not repeat the same question."
        )

    return "\n".join(lines)


def plan_socratic_turn(
    *,
    stage: str = "",
    focus: str = "",
    understanding: str = "",
    previous_question: str = "",
    learner_message: str = "",
    hint_level: int = 0,
    reveal_answer: bool = False,
    topic: str = "",
) -> SocraticTurnPlan:
    """Decide the support stage for this turn from explicit signals only.

    Correctness is *not* guessed from the learner's free text here. The tutor's
    reply is assessed after generation by :func:`finalize_socratic_turn`.
    """
    normalized = normalize_stage(stage)
    signal = classify_learner_message(learner_message)
    previous = (previous_question or "").strip()
    resolved_focus = (focus or topic or "").strip()
    understanding = understanding or UNDERSTANDING_NONE
    direct_answer = reveal_answer or signal.kind == "request_answer"

    if direct_answer:
        normalized = UNDERSTANDING_CHECK
    elif signal.kind == "request_explanation":
        if normalized == DIRECT_EXPLANATION:
            pass
        elif normalized in SUPPORT_LADDER:
            normalized = _at_least(normalized, WORKED_EXAMPLE)
        else:
            # An explicit request outranks a check/consolidation stage.
            normalized = WORKED_EXAMPLE
    elif signal.is_stuck:
        # On the very first turn there is no question to repeat yet, so ask
        # one guiding question before escalating.
        if normalized != GUIDED_DISCOVERY or previous:
            normalized = escalate_stage(normalized)
        normalized = _floor_by_hint(normalized, hint_level)
    else:
        normalized = _floor_by_hint(normalized, hint_level)

    guidance = build_turn_guidance(
        stage=normalized,
        signal=signal,
        previous_question=previous,
        understanding=understanding,
        direct_answer=direct_answer,
    )
    return SocraticTurnPlan(
        stage=normalized,
        focus=resolved_focus,
        previous_question=previous,
        signal=signal,
        guidance=guidance,
    )


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if s.strip()]


def _has_affirmation(text: str) -> bool:
    for sentence in _sentences(text):
        lower = sentence.lower()
        if sentence.endswith("?"):
            # A question such as "Is that correct?" is not an affirmation.
            continue
        if _matches(lower, _META_EXPLANATION_PATTERNS):
            # "The correct answer is..." explains, it does not praise.
            continue
        if any(cue in lower for cue in _NEGATION_CUES):
            continue
        if _matches(lower, _AFFIRMATION_PATTERNS):
            return True
    return False


def _has_partial(text: str) -> bool:
    for sentence in _sentences(text):
        lower = sentence.lower()
        if sentence.endswith("?"):
            continue
        if _matches(lower, _META_EXPLANATION_PATTERNS):
            continue
        if _matches(lower, _PARTIAL_PATTERNS):
            return True
        if any(cue in lower for cue in _CONTRAST_CUES) and _matches(lower, _AFFIRMATION_PATTERNS):
            return True
    return False


def _misconception_targets_learner(answer: str) -> bool:
    """False for a generic explanatory aside ("a common misconception is...").

    The tutor often explains a misconception that the learner did not express.
    That should not be recorded as evidence that the learner answered wrongly.
    A generic explanation is only attributed to the learner when the same
    sentence also addresses them directly ("your answer", "you said").
    """
    if not _EXPLANATORY_MISCONCEPTION.search((answer or "").lower()):
        return True
    for sentence in _sentences(answer):
        if _LEARNER_REFERENCE.search(sentence.lower()):
            return True
    return False


def extract_guiding_question(answer: str) -> str:
    """Return the last question the tutor asked, if any."""
    matches = re.findall(r"[^.!?\n]{1,500}\?", answer or "")
    if not matches:
        return ""
    question = matches[-1].strip()
    question = re.sub(r"^[\s>*#\-–\d.)]+", "", question).strip()
    return _truncate(question, 500)


def _same_question(left: str, right: str) -> bool:
    def normalized(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()

    a, b = normalized(left), normalized(right)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    return len(shorter) >= 20 and shorter in longer


def finalize_socratic_turn(
    *,
    stage: str,
    previous_question: str = "",
    learner_message: str = "",
    answer: str = "",
    misconception_detected: bool = False,
) -> SocraticTurnOutcome:
    """Assess the tutor reply and return the state to persist for next turn."""
    normalized = normalize_stage(stage)
    signal = classify_learner_message(learner_message)
    question = extract_guiding_question(answer)

    if signal.is_stuck:
        # Repeated confusion is escalation, never a mastery claim.
        understanding = OBSERVED_STUCK
    elif misconception_detected and _misconception_targets_learner(answer):
        understanding = INFERRED_INCORRECT
        normalized = _stage_after_incorrect(normalized)
    elif signal.kind in ("request_explanation", "request_answer"):
        # The learner asked for content; the tutor's affirmation is not
        # evidence that the learner answered anything.
        understanding = OBSERVED_REQUEST
    elif signal.kind == "attempt" and _has_partial(answer):
        understanding = INFERRED_PARTIAL
        normalized = _at_least(normalized, HINT_1)
    elif signal.kind == "attempt" and _has_affirmation(answer):
        if normalized == UNDERSTANDING_CHECK:
            understanding = INFERRED_TRANSFER
            normalized = CONSOLIDATED
        elif normalized == CONSOLIDATED:
            # Already consolidated: a further correct answer must not demote
            # the stage back to a check.
            understanding = INFERRED_TRANSFER
        else:
            understanding = INFERRED_CORRECT
            normalized = UNDERSTANDING_CHECK
    else:
        understanding = OBSERVED_ATTEMPT

    if question and _same_question(question, previous_question):
        # The tutor repeated itself; the next turn must increase support.
        normalized = escalate_stage(normalized)
        understanding = OBSERVED_STUCK

    return SocraticTurnOutcome(
        stage=normalized,
        understanding=understanding,
        next_question=question or (previous_question or "").strip(),
    )

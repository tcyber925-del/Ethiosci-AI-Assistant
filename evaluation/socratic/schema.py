"""Versioned schema for the compact Socratic-first evaluation set.

Deterministic expectations live in ``TurnExpectation``: the teaching strategy,
whether a hint prompt is applied, and whether the reveal-answer prompt is
applied. Quality expectations are *not* encoded as booleans here; they are
listed per turn as ``judged_dimensions`` and scored by a model judge using the
rubric in :mod:`evaluation.socratic.scorer`.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class SocraticLanguage(str, Enum):
    EN = "en"
    AM = "am"


class TurnExpectation(BaseModel):
    """Deterministic contract for one tutor turn."""

    strategy: str
    hint_prompt: int | None = None
    reveal_prompt: bool = False


class SocraticTurn(BaseModel):
    id: str
    learner_message: str
    topic: str | None = None
    # True/False is an explicit client choice; None means "omitted" and is
    # resolved by the policy default when #131 is present. Omitted is the
    # default so the dataset only encodes a mode it actually means to pin.
    socratic_mode: bool | None = None
    hint_level: int = 0
    reveal_answer: bool = False
    intent: str = "tutor"
    misconception_detected: bool = False
    learner_profile_block: str = ""
    expect: TurnExpectation
    judged_dimensions: list[str] = Field(default_factory=list)


class SocraticCase(BaseModel):
    id: str
    title: str
    topic: str
    subject: str = "biology"
    grade_level: int = 9
    language: SocraticLanguage = SocraticLanguage.EN
    evidence_items: list[dict] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    turns: list[SocraticTurn] = Field(min_length=1)
    notes: str = ""


class JudgedTurnResult(BaseModel):
    case_id: str
    turn_id: str
    dimension: str
    score: float
    passed: bool
    rationale: str = ""


class SocraticEvalSummary(BaseModel):
    total_cases: int = 0
    total_turns: int = 0
    deterministic_passed: int = 0
    deterministic_failed: int = 0
    deterministic_failures: list[str] = Field(default_factory=list)
    coverage_missing: list[str] = Field(default_factory=list)
    # Dataset invariant errors (duplicate ids, tag contradictions, unknown
    # dimensions, out-of-scope subject/grade). Kept apart from missing tags so
    # the report and the log say which kind of problem was found.
    semantic_failures: list[str] = Field(default_factory=list)
    judged_pending: int = 0
    judged_results: list[JudgedTurnResult] = Field(default_factory=list)
    judged_failed: int = 0

    @property
    def deterministic_ok(self) -> bool:
        """True when every turn and every dataset invariant passed."""
        return (
            self.deterministic_failed == 0
            and not self.coverage_missing
            and not self.semantic_failures
        )

    @property
    def quality_ok(self) -> bool:
        """True only when every judged dimension was actually judged and passed."""
        return self.judged_pending == 0 and self.judged_failed == 0

    @property
    def passed(self) -> bool:
        """A full pass: deterministic checks and model-judged quality both pass.

        With no judge configured the judged dimensions stay pending, so a
        deterministic pass is reported as exactly that, never as a quality pass.
        """
        return self.deterministic_ok and self.quality_ok

    @property
    def verdict(self) -> str:
        """Explicit verdict for the written report."""
        if not self.deterministic_ok or self.judged_failed:
            return "failed"
        if self.judged_pending:
            return "deterministic_pass_quality_pending"
        return "passed"

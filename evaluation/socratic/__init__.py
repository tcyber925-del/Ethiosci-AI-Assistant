"""Socratic-first tutoring evaluation: schema, deterministic checks, rubric."""

from evaluation.socratic.runner import (
    load_socratic_cases,
    run_socratic_eval,
    write_socratic_report,
)
from evaluation.socratic.schema import (
    SocraticCase,
    SocraticEvalSummary,
    SocraticTurn,
    TurnExpectation,
)
from evaluation.socratic.scorer import (
    REQUIRED_SCENARIO_TAGS,
    SOCRATIC_QUALITY_RUBRIC,
    TurnContract,
    build_judge_prompt,
    check_coverage,
    evaluate_case,
    resolve_turn_contract,
)

__all__ = [
    "REQUIRED_SCENARIO_TAGS",
    "SOCRATIC_QUALITY_RUBRIC",
    "SocraticCase",
    "SocraticEvalSummary",
    "SocraticTurn",
    "TurnContract",
    "TurnExpectation",
    "build_judge_prompt",
    "check_coverage",
    "evaluate_case",
    "load_socratic_cases",
    "resolve_turn_contract",
    "run_socratic_eval",
    "write_socratic_report",
]

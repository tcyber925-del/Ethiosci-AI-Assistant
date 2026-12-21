"""Offline runner for the Socratic-first evaluation set.

Repeatable command::

    python -m evaluation.run_all --socratic

That runs the deterministic contract checks only. Model-judged quality checks
are opt-in through :func:`run_socratic_eval` with a ``judge`` callable and a
mapping of tutor responses; they are non-deterministic and never run in CI.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from evaluation.socratic.schema import (
    JudgedTurnResult,
    SocraticCase,
    SocraticEvalSummary,
)
from evaluation.socratic.scorer import (
    JUDGE_SCORE_THRESHOLD,
    build_judge_prompt,
    check_coverage,
    check_turn,
)

DEFAULT_DATASET = Path("evaluation/datasets/socratic.json")

Judge = Callable[[str], Any]


def response_key(case_id: str, turn_id: str) -> str:
    """Key for a tutor response: turn ids are only unique within a case."""
    return f"{case_id}/{turn_id}"


def load_socratic_cases(path: str | Path = DEFAULT_DATASET) -> list[SocraticCase]:
    dataset_path = Path(path)
    with open(dataset_path, encoding="utf-8") as handle:
        raw = json.load(handle)
    return [SocraticCase.model_validate(entry) for entry in raw]


def _parse_judge_output(output: Any) -> tuple[dict[str, float], str]:
    """Parse a judge reply without trusting its shape.

    A judge is a model: it can return a list, a scalar, ``{"scores": null}`` or
    a score that is not a number. Anything unparseable is dropped, which the
    runner reports as pending rather than crashing the whole run.
    """
    if not isinstance(output, dict):
        return {}, ""

    raw_rationale = output.get("rationale", "")
    rationale = raw_rationale if isinstance(raw_rationale, str) else ""

    raw_scores = output.get("scores", output)
    if not isinstance(raw_scores, dict):
        return {}, rationale

    parsed: dict[str, float] = {}
    for name, value in raw_scores.items():
        if name == "rationale" or isinstance(value, bool):
            continue
        try:
            parsed[str(name)] = float(value)
        except (TypeError, ValueError):
            continue
    return parsed, rationale


def run_socratic_eval(
    datasets_dir: str | Path = "evaluation/datasets",
    judge: Judge | None = None,
    responses: dict[str, str] | None = None,
) -> SocraticEvalSummary:
    """Run deterministic checks, then optional model-judged checks.

    ``responses`` maps ``f"{case_id}/{turn_id}"`` (see :func:`response_key`) to
    tutor responses. A turn is judged only when both a judge and a response
    exist; everything else is reported as pending so the deterministic result
    is never silently presented as a quality pass.
    """
    cases = load_socratic_cases(Path(datasets_dir) / "socratic.json")
    summary = SocraticEvalSummary(
        total_cases=len(cases),
        total_turns=sum(len(case.turns) for case in cases),
    )

    coverage = check_coverage(cases)
    summary.coverage_missing = coverage.missing_tags
    summary.semantic_failures = coverage.invariant_errors

    for case in cases:
        for turn in case.turns:
            failures = check_turn(case.id, turn)
            if failures:
                summary.deterministic_failed += 1
                summary.deterministic_failures.extend(failures)
            else:
                summary.deterministic_passed += 1

            if not turn.judged_dimensions:
                continue
            response = (responses or {}).get(response_key(case.id, turn.id))
            if judge is None or response is None:
                summary.judged_pending += len(turn.judged_dimensions)
                continue

            prompt = build_judge_prompt(case, turn, response)
            scores, rationale = _parse_judge_output(judge(prompt))
            for dimension in turn.judged_dimensions:
                score = scores.get(dimension)
                if score is None:
                    summary.judged_pending += 1
                    continue
                passed = score >= JUDGE_SCORE_THRESHOLD
                if not passed:
                    summary.judged_failed += 1
                summary.judged_results.append(
                    JudgedTurnResult(
                        case_id=case.id,
                        turn_id=turn.id,
                        dimension=dimension,
                        score=score,
                        passed=passed,
                        rationale=rationale,
                    )
                )

    return summary


def write_socratic_report(
    summary: SocraticEvalSummary,
    report_dir: str | Path = "evaluation/reports",
) -> Path:
    report_path = Path(report_dir)
    report_path.mkdir(parents=True, exist_ok=True)
    filepath = report_path / "socratic_report.json"
    payload = summary.model_dump()
    # Properties are not part of model_dump; write the verdict explicitly so
    # "deterministic pass, quality pending" cannot be read as a full pass.
    payload["deterministic_ok"] = summary.deterministic_ok
    payload["quality_ok"] = summary.quality_ok
    payload["verdict"] = summary.verdict
    with open(filepath, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
    return filepath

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
    evaluate_case,
)

DEFAULT_DATASET = Path("evaluation/datasets/socratic.json")

Judge = Callable[[str], dict[str, Any]]


def load_socratic_cases(path: str | Path = DEFAULT_DATASET) -> list[SocraticCase]:
    dataset_path = Path(path)
    with open(dataset_path) as handle:
        raw = json.load(handle)
    return [SocraticCase.model_validate(entry) for entry in raw]


def _parse_judge_output(output: dict[str, Any]) -> tuple[dict[str, float], str]:
    scores = output.get("scores", output)
    parsed: dict[str, float] = {}
    for name, value in scores.items():
        if name == "rationale":
            continue
        try:
            parsed[name] = float(value)
        except (TypeError, ValueError):
            continue
    return parsed, str(output.get("rationale", ""))


def run_socratic_eval(
    datasets_dir: str | Path = "evaluation/datasets",
    judge: Judge | None = None,
    responses: dict[str, str] | None = None,
) -> SocraticEvalSummary:
    """Run deterministic checks, then optional model-judged checks.

    ``responses`` maps turn ids to tutor responses. A turn is judged only when
    both a judge and a response exist; everything else is reported as pending
    so the deterministic result is never silently presented as a quality pass.
    """
    cases = load_socratic_cases(Path(datasets_dir) / "socratic.json")
    summary = SocraticEvalSummary(
        total_cases=len(cases),
        total_turns=sum(len(case.turns) for case in cases),
    )

    summary.coverage_missing = check_coverage(cases)

    for case in cases:
        failures = evaluate_case(case)
        if failures:
            summary.deterministic_failed += len(failures)
            summary.deterministic_failures.extend(failures)
        else:
            summary.deterministic_passed += len(case.turns)

        for turn in case.turns:
            if not turn.judged_dimensions:
                continue
            response = (responses or {}).get(turn.id)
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
    with open(filepath, "w") as handle:
        json.dump(summary.model_dump(), handle, indent=2)
    return filepath

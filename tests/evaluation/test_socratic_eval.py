"""Tests for the Socratic-first evaluation set and deterministic scorer."""

from pathlib import Path

import pytest

from evaluation.socratic import (
    REQUIRED_SCENARIO_TAGS,
    SOCRATIC_QUALITY_RUBRIC,
    SocraticCase,
    SocraticTurn,
    TurnExpectation,
    build_judge_prompt,
    check_coverage,
    load_socratic_cases,
    resolve_turn_contract,
    run_socratic_eval,
)
from evaluation.socratic.runner import write_socratic_report
from evaluation.socratic.scorer import (
    check_turn,
    evaluate_case,
)

DATASETS_DIR = Path("evaluation/datasets")


def _turn(**overrides) -> SocraticTurn:
    data = {
        "id": "t1",
        "learner_message": "What is photosynthesis?",
        "socratic_mode": True,
        "expect": TurnExpectation(strategy="socratic"),
        "judged_dimensions": ["correctness"],
    }
    data.update(overrides)
    return SocraticTurn(**data)


def _case(**overrides) -> SocraticCase:
    data = {
        "id": "c1",
        "title": "case",
        "topic": "Photosynthesis",
        "tags": ["initial_question", "english", "evidence_present"],
        "evidence_items": [{"id": "e1", "content": "..."}],
        "turns": [_turn()],
    }
    data.update(overrides)
    return SocraticCase(**data)


def test_dataset_loads_and_satisfies_schema():
    cases = load_socratic_cases(DATASETS_DIR / "socratic.json")

    assert len(cases) >= 5
    assert all(case.turns for case in cases)
    assert all(1 <= case.grade_level <= 12 for case in cases)


def test_dataset_covers_every_required_scenario():
    cases = load_socratic_cases(DATASETS_DIR / "socratic.json")
    assert check_coverage(cases) == []


def test_required_tags_include_both_languages_and_all_learner_replies():
    assert {"english", "amharic"} <= REQUIRED_SCENARIO_TAGS
    assert {
        "learner_correct",
        "learner_partial",
        "learner_incorrect",
        "learner_empty",
    } <= REQUIRED_SCENARIO_TAGS


def test_deterministic_dataset_run_passes():
    summary = run_socratic_eval(datasets_dir=DATASETS_DIR)

    assert summary.deterministic_failures == []
    assert summary.coverage_missing == []
    assert summary.semantic_failures == []
    assert summary.deterministic_passed == summary.total_turns
    assert summary.deterministic_failed == 0


def test_no_judge_means_quality_checks_are_pending_not_passed():
    summary = run_socratic_eval(datasets_dir=DATASETS_DIR)

    assert summary.judged_pending > 0
    assert summary.judged_results == []


def test_hint_and_reveal_contract_precedence():
    hinted = _turn(hint_level=3, socratic_mode=True)
    contract = resolve_turn_contract(hinted)
    assert contract.hint_prompt == 3
    assert contract.reveal_prompt is False

    revealed = _turn(hint_level=3, reveal_answer=True, socratic_mode=True)
    contract = resolve_turn_contract(revealed)
    assert contract.hint_prompt is None
    assert contract.reveal_prompt is True


def test_unknown_hint_level_applies_no_prompt():
    contract = resolve_turn_contract(_turn(hint_level=4))
    assert contract.hint_prompt is None


def test_contract_mismatch_is_reported():
    turn = _turn(
        socratic_mode=False,
        expect=TurnExpectation(strategy="direct_explanation"),
    )
    # A factual question without Socratic signals is direct.
    assert check_turn("c1", turn) == []

    wrong = _turn(expect=TurnExpectation(strategy="direct_explanation"))
    failures = check_turn("c1", wrong)
    assert failures
    assert "strategy" in failures[0]


def test_evaluate_case_reports_every_bad_turn():
    case = _case(
        turns=[
            _turn(id="ok"),
            _turn(id="bad", expect=TurnExpectation(strategy="direct_explanation")),
        ]
    )
    failures = evaluate_case(case)
    assert len(failures) == 1
    assert "bad" in failures[0]


def test_coverage_detects_tag_contradictions():
    case = _case(tags=["evidence_absent"], evidence_items=[{"id": "e1", "content": "x"}])
    failures = check_coverage([case])
    assert any("evidence_absent" in failure for failure in failures)


def test_coverage_detects_unknown_judged_dimension():
    case = _case(turns=[_turn(judged_dimensions=["vibes"])])
    failures = check_coverage([case])
    assert any("unknown judged dimensions" in failure for failure in failures)


def test_judge_prompt_uses_rubric_and_evidence_without_question_mark_metric():
    case = load_socratic_cases(DATASETS_DIR / "socratic.json")[0]
    turn = case.turns[0]

    prompt = build_judge_prompt(case, turn, "What do you already know about chloroplasts?")

    for dimension in turn.judged_dimensions:
        assert dimension in prompt
        assert SOCRATIC_QUALITY_RUBRIC[dimension] in prompt
    assert case.evidence_items[0]["id"] in prompt
    assert "containing a question mark" in prompt


def test_judge_runs_only_with_judge_and_response():
    cases = load_socratic_cases(DATASETS_DIR / "socratic.json")
    first = cases[0]
    turn = first.turns[0]

    judge_calls: list[str] = []

    def judge(prompt: str) -> dict:
        judge_calls.append(prompt)
        return {"scores": {"correctness": 0.9, "question_relevance": 0.8}, "rationale": "ok"}

    summary = run_socratic_eval(
        datasets_dir=DATASETS_DIR,
        judge=judge,
        responses={turn.id: "What do you already know about chloroplasts?"},
    )

    assert len(judge_calls) == 1
    assert summary.judged_results
    assert all(result.passed for result in summary.judged_results)
    assert summary.judged_failed == 0


def test_failing_judge_marks_summary_failed():
    cases = load_socratic_cases(DATASETS_DIR / "socratic.json")
    turn = cases[0].turns[0]

    summary = run_socratic_eval(
        datasets_dir=DATASETS_DIR,
        judge=lambda _prompt: {"scores": {"correctness": 0.1, "question_relevance": 0.1}},
        responses={turn.id: "The answer is 42."},
    )

    assert summary.judged_failed > 0
    assert summary.passed is False


@pytest.mark.parametrize("language", ["en", "am"])
def test_dataset_has_both_languages(language):
    cases = load_socratic_cases(DATASETS_DIR / "socratic.json")
    assert any(case.language.value == language for case in cases)


def test_report_writer_creates_json(tmp_path):
    summary = run_socratic_eval(datasets_dir=DATASETS_DIR)
    path = write_socratic_report(summary, tmp_path)

    assert path.exists()
    assert path.name == "socratic_report.json"


def test_cli_flag_parses_without_enabling_everything():
    from evaluation.run_all import parse_args

    args = parse_args(["--socratic"])

    assert args.socratic is True
    assert args.all is False

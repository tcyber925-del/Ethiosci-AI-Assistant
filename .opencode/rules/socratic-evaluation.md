# Socratic evaluation — EthioSci AI Assistant

Read when: changing `evaluation/socratic/`, `evaluation/datasets/socratic.json`,
`tests/socratic/` or `tests/evaluation/test_socratic_eval.py`.

Full guide: `docs/socratic-evaluation.md`.

## Layout

- `evaluation/socratic/schema.py` — `SocraticCase` / `SocraticTurn` /
  `SocraticEvalSummary`. `SocraticTurn.socratic_mode` defaults to `None`
  ("omitted, resolved by policy"); dataset turns pin it only when they mean to.
- `evaluation/socratic/scorer.py` — deterministic contract checks against the
  real `select_teaching_strategy()` and hint table, the quality rubric,
  `check_coverage()` (returns `CoverageReport`) and `build_judge_prompt()`.
- `evaluation/socratic/runner.py` — loads the dataset, counts each turn once,
  runs the optional judge, writes the report.
- `evaluation/datasets/socratic.json` — 9 cases across biology, chemistry,
  physics and mathematics, Grades 7-12.

## Rules

- Responses for the judge are keyed by `response_key(case_id, turn_id)`
  (`"<case>/<turn>"`); turn ids are only unique within a case.
- `deterministic_passed + deterministic_failed == total_turns`; failure detail
  lives in `deterministic_failures`.
- `passed` requires both `deterministic_ok` and `quality_ok`; with no judge the
  verdict is `deterministic_pass_quality_pending`. The CLI gates on
  `deterministic_ok` because judging is opt-in.
- Coverage splits `missing_tags` (a scenario disappeared) from
  `invariant_errors` (dataset contradicts itself; stored in
  `summary.semantic_failures`).
- Judge output is untrusted: `_parse_judge_output()` never raises, and learner
  message / tutor response are fenced as data in the prompt.
- Dataset files are UTF-8 (Ethiopic script): read/write with
  `encoding="utf-8"` and `ensure_ascii=False`.

## Commands

```bash
python -m evaluation.run_all --socratic
pytest tests/socratic tests/evaluation/test_socratic_eval.py -v
```

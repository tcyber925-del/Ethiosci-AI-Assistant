# Socratic evaluation — EthioSci AI Assistant

Read when: changing `evaluation/socratic/`, `evaluation/datasets/socratic.json`,
`tests/socratic/`, `tests/evaluation/test_socratic_eval.py`, or
`src/agents/tutor/socratic_progression.py`.

Full guide: `docs/socratic-evaluation.md`.

## Turn progression

`src/agents/tutor/socratic_progression.py` is the deterministic state machine
behind the persisted `MemorySocraticState` row (one row per user + topic). The
tutor node plans the turn before building its prompt and records the outcome
after answering; the conversation service persists the resulting fields.

| From | Trigger | To |
|------|---------|----|
| `guided_discovery` | stuck / incorrect | `hint_1` |
| `hint_1` | stuck / incorrect | `hint_2` |
| `hint_2` | stuck / incorrect | `hint_3` |
| `hint_3` | stuck / incorrect | `worked_example` |
| `worked_example` | stuck / incorrect | `direct_explanation` |
| `direct_explanation` | stuck | `direct_explanation` (ceiling) |
| any support stage | correct answer | `understanding_check` |
| `understanding_check` | correct answer | `consolidated` (transfer passed) |
| `understanding_check` | stuck / incorrect | `worked_example` (re-teach) |
| any | explicit explanation request | `worked_example` or `direct_explanation` |
| any | explicit answer request in Socratic mode | `understanding_check` (direct-answer prompt) |

Note: `reveal_answer=True` resolves to **non-Socratic** mode in
`run_graph`/`resolve_socratic_mode`, so on the service path it never reaches this
state machine. The reveal branch of `plan_socratic_turn` exists for callers that
invoke `TutorNode` directly with both flags; the service path keeps the existing
direct-answer prompt. "Explicit answer request" is matched only for imperative
phrasing ("give me the answer", "what is the answer"), not declarative attempts
("I think the answer is glucose").

Rules:

- Support only increases while the learner stays stuck; the previous question
  is carried into the prompt with a "do NOT repeat it" instruction.
- A repeated question also escalates the next turn.
- `student_understanding` stores evidence, not a mastery score:
  `observed:*` comes from the learner's message, `inferred:*` from the tutor's
  reply. A single correct answer moves to `understanding_check`, never to
  `consolidated`.
- Explicit hint levels from the client are a floor, not a ceiling.
- State is per topic, so a topic switch starts from `guided_discovery` unless
  a row already exists for that topic.
- Known follow-up: learner-signal phrase matching is English-only. Amharic
  (and mixed-language) parity is deferred until the learner-signal classifier
  is localized.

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

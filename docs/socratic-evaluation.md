# Socratic-first tutoring evaluation

Regression tests and a compact, version-controlled evaluation set for
Socratic-first tutoring (issue #133). The product direction is Socratic-first
(#131). `tests/socratic/test_mode_selection.py` derives its expectations from
`src.schemas.conversation.SOCRATIC_FIRST_DEFAULT` when that policy module is
present, and otherwise pins the currently shipped direct-answer default, so the
tests pass whichever of #131/#133 merges first and still fail on a silent flip.

## What is covered

Deterministic tests live in `tests/socratic/`:

| File | Covers |
|------|--------|
| `test_mode_selection.py` | Policy-derived default guard, explicit Socratic/direct overrides, hint-triggered Socratic mode, strategy priority order |
| `test_prompt_paths.py` | Graph tutor (`TutorNode`) and agent tutor (`TutorSynthesisAgent`): prompt selection, hint levels 1-3, unknown hint level, reveal-answer precedence, Socratic state injection, memory precedence, evidence present/absent, English/Amharic, misconception detection |
| `test_state_and_misconception.py` | `SocraticManager` round-trip, partial updates, topic isolation, topic switch, clear-one-topic, context formatting, misconception detection in both tutor paths |

The evaluation set is `evaluation/datasets/socratic.json` (schema in
`evaluation/socratic/schema.py`). It covers:

- an initial science question;
- correct, partially correct, incorrect and empty/"I don't know" learner replies;
- misconception repair;
- an explicit direct-explanation request and an explicit final-answer request;
- escalating hints (1 -> 2 -> 3) and an eventual worked explanation;
- a topic switch, a follow-up in the new topic, and a return to the first topic;
- curriculum evidence present and absent;
- English and Amharic.

Every required scenario is a tag, and `check_coverage()` fails if a tag
disappears or a case contradicts its tag (for example `evidence_absent` with
evidence items).

## Deterministic vs model-judged

The run has two deliberately separate layers:

1. **Deterministic** (runs in CI, no model): `evaluation/socratic/scorer.py`
   resolves each turn through the shared mode policy when it exists (#131),
   then the real `select_teaching_strategy()` and the real hint-prompt table,
   and compares strategy, applied hint level and reveal-answer precedence with
   the dataset expectation. These are flags, state transitions and contracts.
2. **Model-judged** (opt-in, non-deterministic): the rubric in
   `SOCRATIC_QUALITY_RUBRIC` scores correctness, groundedness, hint helpfulness,
   question relevance, whether the follow-up checks understanding, and
   misconception handling. "Contains a question mark" is explicitly not a
   quality metric. Judge scores depend on the judge model and are never part of
   the default command.

## Commands

```bash
# Deterministic evaluation set (writes evaluation/reports/socratic_report.json)
python -m evaluation.run_all --socratic

# Regression tests
pytest tests/socratic tests/evaluation/test_socratic_eval.py -v
```

Model-judged checks are invoked from Python with a judge callable and tutor
responses keyed by turn id:

```python
from evaluation.socratic import run_socratic_eval

summary = run_socratic_eval(
    judge=lambda prompt: {"scores": {"correctness": 0.9}, "rationale": "..."},
    responses={"initial": "What do you already know about ...?"},
)
```

Any judged dimension without a response is reported as `judged_pending`, so a
deterministic pass is never presented as a quality pass.

## When the default changes

`tests/socratic/test_mode_selection.py` has no hardcoded default. When
`src.schemas.conversation.SOCRATIC_FIRST_DEFAULT` is importable (#131), it
expects:

- `TutorRequest(...).socratic_mode is None` (omitted means "no preference");
- `AgentState`, `run_graph` and `TutorAgent.answer` defaults equal to
  `SOCRATIC_FIRST_DEFAULT`;
- `resolve_socratic_mode(None)` equals the policy default, with an explicit
  assertion that it is `True` while Socratic-first is the policy (so changing
  the constant itself cannot silently weaken the guard);
- an explicit `False` still selects direct explanation and `reveal_answer`
  still forces direct explanation.

On a checkout without the policy module it pins the shipped `False` default at
the same entry points. A change to the default therefore has to be a deliberate
policy change, not a silent flip.

`socratic_mode` values in the evaluation dataset are explicit per turn except
where a turn exercises the omitted-mode path (`null` + `reveal_answer`, which
must resolve to direct explanation under either default). Revisit them only if
a turn's intent changes.

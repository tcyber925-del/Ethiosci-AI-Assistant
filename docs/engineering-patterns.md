# Engineering Patterns

Reviewed, reusable patterns extracted from the historical `progress.txt` log.
Each entry has a source, an evidence pointer, and a condition for retirement.

This is not an execution log. Current Ralph runs append to
`scripts/ralph/progress.txt`; unreviewed observations stay there until someone
verifies them.

## Testing async SQLAlchemy

**Pattern:** For one `session.execute()` call, use `AsyncMock(return_value=...)`.
For sequential calls, set `session.execute.side_effect` to plain `MagicMock`
results. Set `session.add = MagicMock()` and `session.commit = AsyncMock()`
explicitly.

**Why:** AsyncMock wraps plain values into awaitable returns, while synchronous
`add()` needs a synchronous mock.

**Evidence:** Historical `progress.txt` entries for recovery and spaced
repetition tests; current tests under `tests/` still use this shape.

**Retire when:** The test suite adopts a shared SQLAlchemy mock fixture that
encodes this setup.

## Weak-topic analysis ordering

**Pattern:** Call `analyze_quiz_attempt()` after gamification updates and before
`session.commit()` in quiz submission.

**Why:** The analysis updates mastery and misconception records in the same
transaction as the quiz result.

**Evidence:** `src/agents/weak_topic_detection.py`; `AGENTS.md` cross-cutting
gotcha 5; `.opencode/rules/gotchas.md` item 15.

**Retire when:** Weak-topic analysis becomes an event subscriber with its own
transaction boundary.

## Mastery history at every mastery change

**Pattern:** `_update_mastery()` records a `TopicMasteryHistory` snapshot.
Other mastery-changing sources call `record_mastery_history()`.

**Why:** Recovery trends and dashboards need a consistent timeline regardless of
which feature changed mastery.

**Evidence:** `src/agents/weak_topic_detection.py`;
`src/database/models.py` (`TopicMasteryHistory`).

**Retire when:** Mastery changes emit one domain event consumed by a history
projector.

## `QuizAttempt.answers` is a dict at rest

**Pattern:** Treat `QuizAttempt.answers` as `Mapped[dict]` for SQLAlchemy, but
cast it to `list[Any]` when the stored payload is a list.

**Why:** The column is typed as a dict while older rows store list data.

**Evidence:** `src/database/models.py`; historical `progress.txt` entries;
`.opencode/rules/gotchas.md` item 16.

**Retire when:** A migration normalizes the column type and all stored rows.

## Register both halves of a router

**Pattern:** When adding an API router, add both the import and
`app.include_router(...)` in `src/main.py`.

**Why:** Importing alone leaves every endpoint unreachable.

**Evidence:** `AGENTS.md`; `.opencode/rules/modules.md`;
`src/main.py`.

**Retire when:** Routers are registered through one centralized discovery
mechanism.

## Use the shared schema base

**Pattern:** API schemas inherit from `SchemaModel` in `src/schemas/base.py`
unless there is a documented reason not to.

**Why:** Shared configuration keeps validation and serialization consistent.

**Evidence:** `src/schemas/base.py`; historical `progress.txt` entries.

**Retire when:** The schema layer is replaced.

## Ralph’s state lives under `scripts/ralph/`

**Pattern:** The active PRD is `scripts/ralph/prd.json`; the execution log is
`scripts/ralph/progress.txt`; task PRDs are under `scripts/ralph/tasks/`.

**Why:** `scripts/ralph/ralph.sh` resolves these paths relative to its own
directory. Root `progress.txt` is historical and is not read by the loop.

**Evidence:** `scripts/ralph/ralph.sh:34-39`; `scripts/ralph/RALPH.md`.

**Retire when:** Ralph’s state layout changes and the script plus docs change
together.

## Dashboard API rewrites

**Pattern:** A new dashboard API path needs a matching rewrite in
`dashboard/next.config.js` before the page can reach the backend.

**Why:** The dashboard and API run as separate services.

**Evidence:** `dashboard/next.config.js`; `dashboard/CONTEXT.md`.

**Retire when:** The dashboard calls the API through a typed client with a
single base URL and no rewrite list.

## Export code has its own guide

**Pattern:** Do not repeat DOCX/PDF export conventions here. Read
`src/export/AGENTS.md` when working in that module.

**Why:** Nested instructions load when the directory is explored, and one copy
is enough.

**Evidence:** `src/export/AGENTS.md`.

**Retire when:** The export module is removed or its guide is moved.

## Promotion rule

A pattern moves here only after it is checked against current source or a
passing test. Add the evidence and a `Retire when` condition. A quarterly review
removes entries that no longer match the code.

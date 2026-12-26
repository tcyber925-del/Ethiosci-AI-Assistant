# Implementation Reference

Completed plans and specifications are **reference material**, not active
requirements. This index is the lookup layer: open one relevant package, not the
whole plan/spec library. Related indexes: `docs/engineering-patterns.md` for
reviewed reusable patterns and `docs/adr/README.md` for decisions.

## How to use this index

1. Find the closest feature area below.
2. Read the canonical specification or PRD first for intent.
3. Read one implementation plan for sequencing and worked examples.
4. Re-check the current code and tests. Old plans contain stale paths and
   replaced architecture.
5. For new work, write a new active plan and link the old package as prior art.

Do not reopen or edit an archived plan. Do not copy acceptance criteria from an
old plan without checking them against the current product.

## Status rules

- Documents do not self-declare reliable status. This index and the owning PRD
  index do.
- `Reference-only` means implemented or superseded; it is never a current task.
- `Active` means a current branch or PRD is still driving work.
- `Unverified` means the owner must confirm before the package is treated as
  complete.

## Feature reference map

### Tutor and Agentic RAG

- **Reference:** `docs/superpowers/archive/specs/2026-06-09-{evidence-graph-node,iterative-retrieval-loop,real-retrievers,search-fanout-agent,tutor-synthesis-agent}-design.md`; `docs/superpowers/archive/specs/2026-06-10-hallucination-detection-design.md`; matching plans in `docs/superpowers/archive/plans/`; `docs/prd/agentic-rag-phase2.md`; `docs/user-guide/agentic-rag.md`.
- **Code entry:** `src/graph/nodes/`, `src/core/evidence/`, `src/agents/planner/`, `src/agents/query_rewriter/`, `src/agents/search_fanout/`, `src/agents/tutor/`.
- **Decisions:** ADR-0001, ADR-0002, ADR-0003, ADR-0004.
- **Status:** Reference-only; per-agent PRDs still carry stale “Planned” labels.

### Evaluation, tracing and governance

- **Reference:** `docs/superpowers/archive/{plans,specs}/2026-06-10-{agent-tracing,evaluation-pipeline,governance-dashboard}.md`; `evaluation/reports/PRD-010{A,B,C}-results.md`; [`docs/socratic-evaluation.md`](socratic-evaluation.md) (Socratic-first tutoring evaluation set and regression tests).
- **Code entry:** `src/evaluation/`, `src/observability/`, `evaluation/`, dashboard governance pages.
- **Status:** Reference-only; evaluation evidence lives in the reports.

### Curriculum ingestion, diagrams and citations

- **Reference:** the May 25 diagram package (`textbook-extraction`, `storage-retrieval`, `auto-label`, `ground-truth`, `rag-diagram`); `2026-08-06-pipeline-page-number-metadata`; `2026-08-06-openrouter-reranker`.
- **Code entry:** `src/ingestion/`, `src/api/diagram.py`, `scripts/ingest_curriculum.py`, `scripts/index_diagrams.py`.
- **Status:** Reference-only; verify old dashboard paths before reusing a plan.

### Retrieval and streaming

- **Reference:** `docs/superpowers/archive/{plans,specs}/2026-07-03-program-c-retrieval-intelligence.md`; `docs/superpowers/archive/specs/2026-07-20-llm-streaming-response.md`; `docs/superpowers/archive/{plans,specs}/2026-07-20-multi-endpoint-streaming.md`; `docs/superpowers/archive/specs/2026-07-29-live-mic-streaming-design.md`.
- **Code entry:** `src/core/retrieval/`, `src/retrieval/`, `src/api/chat.py`, `src/schemas/streaming.py`, `src/voice/`.
- **Status:** Reference-only.

### Memory, learning intelligence, recommendations and readiness

- **Reference:** `docs/superpowers/archive/plans/2026-05-26-recovery-*`; `docs/superpowers/archive/specs/2026-05-26-recovery-plan-enhancements-design.md`; `docs/superpowers/archive/{plans,specs}/2026-06-04-session-message-window-*`; `01-Planning/PRD's/Learning Intelligence/`; `01-Planning/PRD — Learner Snapshot Builder.md`.
- **Code entry:** `src/core/memory/`, `src/core/learning_intelligence/`, `src/api/recovery.py`, `src/api/intelligence/`.
- **Decisions:** ADR-0005, ADR-0006, ADR-0009, ADR-0014.
- **Status:** Reference-only; `CONTEXT.md` still lists some missing memory pieces as gaps.

### Teacher, parent, classroom and interventions

- **Reference:** `01-Planning/PRD's/Learning Intelligence/PRD — Teacher Intelligence & Classroom Intervention Platform.md`; `docs/superpowers/archive/plans/2026-06-03-telegram-parent-notifications.md`; `docs/superpowers/archive/specs/2026-06-03-telegram-parent-notifications-design.md`; `docs/adr/0011-intervention-analytics.md`.
- **Code entry:** `src/core/intervention/`, `src/core/teacher_copilot/`, `src/api/teacher.py`, `src/api/parent.py`.
- **Status:** Reference-only.

### Assessment and lesson planning

- **Reference:** `docs/adr/0010-assessment-studio.md`; `docs/adr/0012-adaptive-lesson-planning.md`; `tasks/prd-multi-period-lesson-planning.md`.
- **Code entry:** `src/api/diagnostic.py`, `src/agents/lesson_planner.py`, dashboard assessment pages.
- **Status:** Assessment references are historical. Multi-period lesson planning is **Active** on its branch/PRD.

### Authentication, i18n and onboarding

- **Reference:** `docs/prd/auth-landing-redesign-spec.md`; `docs/adr/0013-role-first-signup-wizard.md`; `docs/superpowers/archive/{plans,specs}/2026-06-04-*i18n*`; `2026-06-05-telegram-bot-i18n`; the old Telegram OTP package.
- **Code entry:** `src/api/auth.py`, `src/auth/`, `dashboard/src/app/(auth)/`, dashboard message catalogs.
- **Status:** Reference-only. The Telegram OTP plan/spec is **superseded** by Clerk and role-first signup.

### Deployment, operations and hardening

- **Reference:** `docs/superpowers/archive/plans/2026-08-03-render-migration.md`; four `2026-07-22-track*` plans; `docs/superpowers/archive/specs/2026-07-22-production-hardening-design.md`; `docs/runbook.md`; `docs/prd/deployment-spec.md`.
- **Code entry:** `.github/workflows/`, `render.yaml`, `docker-compose.yml`.
- **Status:** Render migration and hardening are reference-only. `docs/prd/deployment-spec.md` describes the older Railway plan and should be treated as superseded.

### Error handling

- **Reference:** `docs/superpowers/archive/specs/2026-08-11-error-handling-design.md`; `docs/superpowers/archive/plans/2026-08-11-error-handling.md`; `docs/error-handling-audit.md`; `docs/error-handling-final-report.md`; `dashboard/docs/error-handling.md`.
- **Code entry:** dashboard error layer and API clients.
- **Status:** Reference-only. The final report records the verification evidence; the plan checklist is not maintained.

### Voice and TTS

- **Reference:** `docs/superpowers/archive/{plans,specs}/2026-08-06-edge-tts-en-us-voice*`; `docs/superpowers/archive/specs/2026-07-29-live-mic-streaming-design.md`; `docs/research/addis-ai-voice-integration.md`; `01-Planning/Architectures/EthioBio Voice Platform Engineering Design Pack v2.0.md` (local-only); `01-Planning/ChatGPT Voice Technical Overview.md` (reference).
- **Code entry:** `src/voice/`.
- **Status:** Addis AI integration (issue #102) is implemented: `src/llm/providers/addis_ai.py`, `src/voice/catalog.py`, `src/voice/providers/addis.py`, `src/voice/providers/addis_realtime.py`, `src/api/voice.py`, Telegram `/voice` menu, and `format=audio` export. Earlier Edge TTS / live-mic notes are reference-only.

### Worktree and agent tooling

- **Reference:** `docs/superpowers/archive/{plans,specs}/2026-07-07-gt-worktree-orchestrator*`; `.opencode/plans/2026-05-24-ralph-update.md`; `scripts/ralph/RALPH.md`.
- **Code entry:** `scripts/Git-Worktree/`, `scripts/ralph/`.
- **Status:** Reference-only; Ralph state needs cleanup before another run.

### Knowledge platform

- **Reference:** `01-Planning/Architectures/Ethibio Knowledge platform Architecture Specification/`; `01-Planning/PRD's/ Ethiobio Knowledge platform-PRD's/`; `01-Planning/PRD's/ Ethiobio Knowledge platform-PRD's/Master Implementation Roadmap (MIR).md`.
- **Code entry:** `src/core/knowledge_registry/`, `src/core/workspace/`, `src/core/pipeline/`, `src/core/storage/`, `src/api/knowledge.py`, `dashboard/src/app/(dashboard)/workspace/`.
- **Status:** Implemented baseline. MIR calls it complete; Program PRDs still say “Ready for Implementation.” Treat completion as verification pending.

### Educational intelligence

- **Reference:** `01-Planning/Architectures/Educational Intelegence-Architecture/`; `01-Planning/PRD's/Educational Intelligence Platform-PRD's/`; `01-Planning/PRD's/Learning Intelligence/Learning Intelligence Architecture Blueprint (LIAB).md`.
- **Code entry:** spread across `src/core/learning_intelligence/`, `src/core/memory/`, `src/core/misconception_intelligence/`, `src/core/digital_twin/`.
- **Status:** Mixed; PRD-004, PRD-009 and PRD-010 are explicitly planned, while others claim as-built status.

### Product, dashboard design and rename

- **Reference:** `PRODUCT.md`; `README.md`; `dashboard/CONTEXT.md`; `dashboard/DESIGN.md`; `dashboard/DESIGN-dashboard.md`; `dashboard/docs/adr/0001-cutover-strategy.md`; `docs/superpowers/archive/specs/2026-08-25-ethiosci-rename-design.md`.
- **Code entry:** `dashboard/src/`.
- **Status:** Current reference; the rename is implemented in the brand and retained `ethiobio_*` infrastructure identifiers.

## Active or unverified work

- `docs/superpowers/plans/2026-09-30-motion-graphics-workflow.md` — active worktree; the plan’s referenced spec is missing and its skills are installed in a non-discovered tree.
- `tasks/prd-multi-period-lesson-planning.md` — active PRD on its branch.
- `docs/superpowers/plans/2026-12-15-opencode-review-workflow.md` — workflow appears merged; plan status is unverified.
- `scripts/ralph/prd.json` / `.last-branch` — stale and must be reset before any Ralph run.

## Archive rule

When a reference package is no longer active, move the spec, plan and verification
report together under `docs/superpowers/archive/` with a status banner. Do not
delete the history.

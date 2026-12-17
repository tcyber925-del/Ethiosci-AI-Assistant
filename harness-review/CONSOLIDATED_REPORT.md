# EthioSci AI Assistant — Consolidated Agent Harness Review

**Review type:** read-only source inspection and reconciliation against the current checkout.
**Review timestamp:** 2026-12-16 (local).
**Reviewed repository:** `tcyber925-del/EthioSci-AI-Assistant` (remote configured as `https://github.com/tcyber925-del/Ethiosci-AI-Assistant.git`).
**Reviewed revision:** `main` at `d41e55c64b40faa2e95e0d267c209bf87df9099e`.
**Historical inputs:** `REPORT.md` (ZIP-snapshot review) and `UPSTREAM_REPORT.md` (upstream `main` at `ec0d4f545bdcca41ce98bd7461e8dd3c123fae30`). Neither was present under `harness-review/` in this checkout; both were supplied as attachments and are preserved unchanged outside the repository. This document is the only file created by the review.

**Evidence convention:** every material code claim cites `path:line`. Statements marked **[verified]** come from the current checkout and commands recorded in §9. Statements marked **[reasoned]** are conclusions from that evidence. Recommendations are marked as such.

---

## 1. Executive summary

### 1.1 Current repository baseline

- Branch `main` tracks `origin/main`. Local `HEAD` and the local `origin/main` ref both resolve to `d41e55c64b40faa2e95e0d267c209bf87df9099e` ("chore: stop tracking .env.production (keep local file)", 2026-12-15 21:08:59 +0300) **[verified]**. No `git fetch` was performed, so remote freshness beyond the local ref cannot be verified.
- The checkout is **9 commits ahead of the revision reviewed by `UPSTREAM_REPORT.md`** (`ec0d4f5`) **[verified]**. Most of those commits are CI/review-workflow changes; `d41e55c` also removed `.env.production` from tracking.
- Working tree is **not clean** (pre-existing user state, preserved): ` M .gt/config.json` and two untracked plan files under `docs/superpowers/plans/` **[verified]**. None of these touch the reviewed harness code.

### 1.2 Overall runtime harness assessment

The runtime architecture is a deliberate, finite LangGraph workflow with strong retrieval hygiene, real provider fallback, and layered safety. The structure is sound; the weaknesses are concentrated in four areas: **model-aware context budgeting and overflow recovery** (RUNTIME-001/002/003/022), **guardrail parity across entry points** (RUNTIME-011/012/023), **memory data governance** (RUNTIME-006/007), and **evaluation as a release gate** (RUNTIME-014/015). Tool calling is intentionally absent (fixed workflow), so it is a documentation/dead-code issue rather than a missing capability (RUNTIME-008).

One prior HIGH finding is now genuinely fixed: **streaming provider failover no longer duplicates output**, because the manager raises after the first emitted token (`src/llm/manager.py:283-286`) **[verified]**.

### 1.3 Overall development harness assessment

The development harness is rich but over-layered. `AGENTS.md` is a usable entry point, but it coexists with `CONTEXT.md` (452 lines), `progress.txt` (514 lines), `PRODUCT.md`, `ANCHORED_SUMMARY.md`, 119 files under `01-Planning/`, and six `.opencode/rules/` files. The `.claude/skills` directory is now a 42-entry symlink farm into `.agents/skills` (not empty), while `agent/skills` remains a divergent 207-file copy. `AGENTS.md` still contains no explicit read-only/secrets-approval boundary and its deployment section contradicts the actual CI (Render vs. Railway).

### 1.4 Most significant changes since the previous reviews

1. `.env.production` is **no longer tracked at HEAD** (`git ls-files` shows only `railway-login.yml` and `railway-tokens.yml`), and `.gitignore:15` now ignores it. It remains in history (commits `f5ae2e6` and `8c479ee`, both ancestors of HEAD) **[verified]**.
2. Streaming fallback was hardened to fail rather than switch providers mid-stream (`src/llm/manager.py:283-286`) **[verified]**.
3. OpenRouter now retries 429 responses with backoff and falls back to a free model on 402/429 (`src/llm/providers/openrouter.py:65-99`, `145-170`). Retry logic is still provider-specific.
4. `.claude/skills` changed from "zero files" to 42 symlinks into `.agents/skills`; `agent/skills` is still a separate, differing tree.
5. The graph still has **no checkpointer and no explicit recursion limit** (`src/graph/orchestrator.py:222-234`, `:410`) **[verified]**.

### 1.5 Three highest-priority findings

1. **SEC-001** — `.env.production` remains in Git history, and its values were not inspected for liveness. Deletion at HEAD does not remove history exposure. Verify with a secret scanner, rotate any live credential, and plan history cleanup.
2. **RUNTIME-011** — the input guardrail (sanitize + prompt-injection + multi-turn check) runs only on the web `/chat` handler (`src/api/chat.py:334-356`). Telegram calls `run_graph` directly (`src/telegram/bot.py:636`, `755`, `1139`, `2553`, `2640`) and voice routes bypass `_validate_input` (`src/api/chat.py:51-112`, `238-254`).
3. **RUNTIME-001 / RUNTIME-002** — prompt assembly is still character-estimate based with a fixed 3,000-token history budget (`src/core/memory/truncation.py:1-33`, `src/graph/nodes/tutor.py:263`), with no per-model context window and no context-overflow classification/recovery (`src/llm/manager.py:114-205`, `274-315`).

---

## 2. Repository baseline and project map

### 2.1 Git baseline

| Item | Value | Source |
|---|---|---|
| Working directory | `/mnt/data/tcyber/Projects/Tcyberobs/1-Projects/p000-Active/EthioBio AI Assistant` | `pwd` |
| Branch | `main` | `git status --branch` |
| Local `HEAD` | `d41e55c64b40faa2e95e0d267c209bf87df9099e` | `git rev-parse HEAD` |
| Upstream tracking ref | `origin/main` = `d41e55c64b40faa2e95e0d267c209bf87df9099e` | `git rev-parse origin/main` |
| Ahead/behind upstream | 0/0 against the local `origin/main` ref (no fetch) | `git status --branch` |
| Latest known upstream commit | `ec0d4f5` in `UPSTREAM_REPORT.md`; local `origin/main` is 9 commits newer | `git rev-list --count ec0d4f5..HEAD` |
| Working tree | ` M .gt/config.json`; untracked `docs/superpowers/plans/2026-09-30-motion-graphics-workflow.md`, `docs/superpowers/plans/2026-12-15-opencode-review-workflow.md` | `git status --porcelain` |
| Remote | `origin https://github.com/tcyber925-del/Ethiosci-AI-Assistant.git` (fetch/push) | `git remote -v` |
| Review timestamp | 2026-12-16 | environment date |

**Safety note:** no secret values were printed. Secret-bearing paths were inspected with `git ls-files`, `git log -- <path>`, `git check-ignore`, and pattern **counts only**.

### 2.2 Component map (current checkout)

| Component | Path | Role / current status |
|---|---|---|
| FastAPI app | `src/main.py` | Lifespan, startup checks, health registry, trace-completion callback, router mounts. |
| Chat routes | `src/api/chat.py`, `src/api/graph.py` | `/chat` and `/graph/chat` converge on `handle_chat_request`; voice routes are separate. |
| Conversation service | `src/core/conversation/service.py` | Context assembly, `run_graph`, output guardrails, persistence, gamification. |
| Graph runner | `src/graph/orchestrator.py` | `run_graph()` and `build_unified_graph()`; legacy `build_agentic_graph()` is deprecated. |
| Graph state | `src/graph/state.py` | `AgentState` (180 lines) and `GraphOutput`. |
| Graph nodes | `src/graph/nodes/` | Orchestrator, planner, plan executor, fan-out, evidence graph, sufficiency, synthesis, tutor, hallucination, claim verifier, safety. |
| LLM layer | `src/llm/` | `ModelRouter`, `ProviderManager`, circuit breaker, registry, providers (Ollama, OpenRouter, OpenAI, Anthropic). |
| Memory | `src/core/memory/` | Session manager, summarizer, context assembler, truncation, cross-session recall, semantic facts, safety. |
| Guardrails | `src/guardrails/` | Input sanitizer/injection/rate limit, output PII/topic/toxicity, action guard, startup checks. |
| Retrieval | `src/retrieval/`, `src/core/evidence/` | Adapter, BM25, evidence graph/selector/scoring/dedup. |
| Telegram bot | `src/telegram/bot.py` (3,868 lines) | Direct `run_graph` callers; own 20-message history caps. |
| Observability | `src/core/monitoring.py`, `src/core/tracing/`, `src/observability/` | In-memory pipeline traces, DB trace repository, LangSmith/OTel. |
| Evaluation | `evaluation/`, `src/evaluation/`, `src/observability/evaluation/` | Datasets, scorers, LangSmith runner, online judge. |
| CI | `.github/workflows/ci.yml`, `evaluate.yml`, `review.yml` | Lint/type/test/security/dashboard/docker/deploy; evaluation is scheduled/manual/labeled. |
| Development harness | `AGENTS.md`, `CONTEXT.md`, `PRODUCT.md`, `ANCHORED_SUMMARY.md`, `progress.txt`, `tasks/`, `.opencode/`, `opencode.jsonc`, `.cursor/plans/`, `00-Overview/`…`04-Output/`, `.agents/skills/`, `agent/skills/`, `.claude/skills/` | See §4. |

### 2.3 Requested paths: present, absent, or unverified

| Requested path | Result |
|---|---|
| `src/main.py`, `src/api/graph.py`, `src/api/chat.py`, `src/graph/`, `src/agents/`, `src/llm/`, `src/core/memory/`, `src/api/memory.py`, `src/retrieval/`, `src/core/evidence/`, `src/guardrails/`, `src/telegram/bot.py`, `src/observability/`, `src/core/monitoring.py`, `evaluation/`, `tests/`, `.github/workflows/` | Present **[verified]** |
| `src/core/tracing.py` | Absent as a file; `src/core/tracing/` package exists (matches both historical reports). |
| `src/guardrails/tool_guard.py` | Absent; `src/guardrails/action/guard.py` exists. |
| `AGENTS.md`, `CONTEXT.md`, `ANCHORED_SUMMARY.md`, `progress.txt`, `PRODUCT.md`, `tasks/`, `.opencode/`, `opencode.jsonc`, `.cursor/plans/`, `00-Overview/`…`04-Output/`, `.agents/skills/`, `agent/skills/` | Present **[verified]** |
| `.claude/skills/` | Present as 42 **symlinks** to `../../.agents/skills/*`; 0 regular files **[verified]**. The historical "zero files / unusable" conclusion is not accurate for the current checkout. |
| `harness-review/REPORT.md`, `harness-review/UPSTREAM_REPORT.md` | Absent from this checkout; historical reports supplied as attachments. |

---

## 3. Runtime harness — current implementation

### 3.1 Context management

**Conversation history storage and delivery.**
- Web chat loads the active session's messages (`src/core/conversation/service.py:459-465`) and passes them into `run_graph` (`src/core/conversation/service.py:77-102`, `211-233`, `325`).
- Persistence is still capped at the last 20 message objects: `session_manager.set_messages(mem_session, conversation_messages[-20:])` (`src/core/conversation/service.py:543-546`).
- Telegram handlers apply the same `[-20:]` cap in five places (`src/telegram/bot.py:664`, `780`, `1184`, `2577`, `2668`).
- The tutor prompt truncates history to a 3,000-token estimate (`src/graph/nodes/tutor.py:263`; `src/agents/tutor_agent.py:189-193`).
- **[reasoned]** There is still no single canonical history cap shared by every caller; the 20-message cap and the 3,000-token prompt cap are independent policies.

**History truncation and token budgeting.**
- `estimate_tokens()` is `len(text) // 4` (`src/core/memory/truncation.py:4-6`); `truncate_messages()` drops oldest pairs until the estimate fits (`:9-33`). No tokenizer, no per-model window, no output-token reservation.
- `ContextAssembler` allocates a fixed `MEMORY_TOKEN_BUDGET` and skips a section that would not fit (`src/core/memory/context_assembler.py:14-17`, `34-59`).
- Provider calls accept `max_tokens` (`src/llm/manager.py:114-163`, `207-257`) but no provider/model context-window lookup exists in the routing path **[verified by inspection]**.

**Summarization / compaction.**
- Summaries are produced by `Summarizer.summarize_session()` (`src/core/memory/summarizer.py:46-183`), invoked by `SessionManager.close_session()` (`src/core/memory/session_manager.py:71-91`).
- Expired sessions (30-minute inactivity) are closed and summarized when a new active session is resolved (`src/core/memory/session_manager.py:13`, `51-62`).
- **[reasoned]** There is no active-conversation compaction trigger: long sessions are truncated at prompt time (`tutor.py:263`), not summarized and replaced. The summary is a structured learning summary, not verbatim-history compaction.

**AgentState growth.**
- `AgentState` carries ~60 fields including unbounded lists: `retrieved_chunks`, `evidence_items`, `retrieval_source_results`, `subtasks`, `coverage_history`, `tool_call_history`, `messages` (`src/graph/state.py:40-146`).
- `max_iterations` defaults to 3 (`src/graph/state.py:143`), enforced by `RetrievalLoopController.decide()` (`src/core/loops/controller.py:30-60`) along with no-progress and no-new-evidence stops.
- Bounds are partial: fan-out caps ranked chunks at `TOTAL_MAX_RESULTS = 15` (`src/graph/nodes/search_fanout.py:24`, `360`) and revisions at 2 (`src/graph/nodes/claim_verifier.py:25`, `src/graph/nodes/safety.py:36`, `186-193`). No serialized-size or per-collection budget exists.

**Evidence selection and prompt construction.**
- Fan-out deduplicates by the first 100 characters, filters low-quality text, ranks, and caps at 15 (`src/graph/nodes/search_fanout.py:326-360`); `asyncio.gather(..., return_exceptions=True)` isolates failures (`:310`).
- `EvidenceGraphNode` persists deduplicated chunks and selects evidence (`src/graph/nodes/evidence_graph.py:63-130`).
- `EvidenceSelector.select_for_generation()` still documents `max_tokens` as "not yet used" (`src/core/evidence/selector.py:174-192`, especially `:187`).
- The verifier prompt clips evidence to 8,000 characters (`src/graph/nodes/claim_verifier.py:174`).

**Cross-session memory and PII.**
- Raw turns are stored verbatim in `ConversationTurn` (`src/core/memory/cross_session_recall.py:24-34`) and recalled newest-first with a default cap of 10 (`:9`, `78-123`).
- Summary text is the only content passed through email/phone redaction (`src/core/memory/safety.py:15-24`).
- No TTL, decay, or conflict-resolution policy exists for `SemanticFact`: `SemanticFactManager` overwrites a matching fact's confidence and orders by `updated_at` (`src/core/memory/semantic_manager.py:12-109`); `ContextAssembler` simply takes the five most recent active facts (`src/core/memory/context_assembler.py:101-127`).
- No retention/cleanup job for conversation turns or summaries was found (`grep` for retention/cleanup/TTL in `src/core/memory`, `src/database`, `src/main.py` returned only unrelated model columns) **[verified]**.

**Prompt caching.** No `cache_control`, `cached_tokens`, or equivalent prompt-cache handling exists anywhere under `src/` (`grep`) **[verified]**. Prompts are rebuilt per request.

**When context limits are hit.** `ProviderManager.route()` treats every exception the same: record a breaker failure and try the next provider (`src/llm/manager.py:184-205`); `route_stream()` does the same (`:274-287`). There is no context-length error classification, no targeted truncation, and no one-shot retry with a reduced prompt **[verified]**.

### 3.2 Tool use and control flow

**Fixed workflow, not model-selected tools.**
- `build_unified_graph()` registers fixed nodes and conditional edges and compiles them (`src/graph/orchestrator.py:323-410`).
- No `ToolNode` or `bind_tools` exists in `src/` or `tests/` (`grep`) **[verified]**.
- `ToolGuard` defines an allow-list, call/step limits, and response checks (`src/guardrails/action/guard.py:7-112`), but it is never instantiated outside its own module (`grep` shows only `src/guardrails/action/__init__.py:1`). `src/main.py:228` registers the **name** `tool_guard` in the health registry, which is not evidence of a dispatcher (`src/main.py:217-234`).
- **[reasoned]** This is an intentional architectural choice (deterministic tutoring workflow), not a missing feature. The gap is dead code plus any documentation that implies function calling.

**Routing and loop limits.**
- Entry routing: `_route_after_orchestrator()` selects planner, retrieve, or skip-retrieval (`src/graph/orchestrator.py:413-428`).
- Retrieval loop: sufficiency routes to synthesis/rewrite/replan (`src/graph/nodes/sufficient_context.py:138-161`) after the controller's stop decision (`src/core/loops/controller.py:30-60`).
- Revision loops: claim verifier (`src/graph/nodes/claim_verifier.py:247-259`), safety (`src/graph/nodes/safety.py:186-193`).
- **No explicit LangGraph recursion limit** is passed in the invocation config (`src/graph/orchestrator.py:222-234`) and the graph is compiled without a checkpointer (`:410`). LangGraph's framework default recursion limit still applies, but the application neither configures it nor handles `GraphRecursionError`; an overrun would surface as an unhandled request failure **[reasoned]**.

**Planner / fan-out execution.**
- Subtasks run sequentially (`src/graph/nodes/plan_executor.py:74-90`); each subtask rewrites the query and calls fan-out (`:104-139`).
- Fan-out runs unique source/query pairs concurrently (`src/graph/nodes/search_fanout.py:295-310`).
- No per-search timeout, concurrency semaphore, or overall fan-out deadline exists (`src/graph/nodes/search_fanout.py:268-310`) **[verified]**. `_safe_search` catches exceptions but cannot interrupt a hung coroutine (`:268-287`).

### 3.3 Provider management

- Fallback chain is Ollama-first plus configured OpenRouter/OpenAI/Anthropic/OpenAI-compatible providers (`src/llm/manager.py:36-63`). Requested provider is tried first, then the rest (`:136-151`, `227-244`).
- Circuit breaker: threshold 5, 30-second recovery, half-open max 3 (`src/llm/circuit_breaker.py:14-25`); open circuits are skipped (`src/llm/manager.py:145-148`, `238-241`).
- **Retries:** OpenRouter retries 429 with delays and falls back to a free model on 402/429 (`src/llm/providers/openrouter.py:65-99`, `145-170`). `ProviderManager` itself has no retry/backoff, no `Retry-After` handling, and no error taxonomy (`src/llm/manager.py:114-205`, `207-315`) **[verified]**.
- **Streaming:** after any token is emitted, a provider exception is re-raised instead of failing over (`src/llm/manager.py:283-286`); an empty stream falls back to a non-streaming completion (`:289-307`). This resolves the historical mid-stream duplication risk.
- **Structured outputs:** no provider-level schema enforcement. Nodes parse JSON locally and fall back: planner (`src/agents/planner/planner.py:60-111`), orchestrator (`src/graph/nodes/orchestrator.py:178-189`), claim verifier (`src/graph/nodes/claim_verifier.py:178-195`), safety (`src/graph/nodes/safety.py:140-158`).
- Registry HTTP client timeout: 10 s total / 5 s connect (`src/llm/registry.py:15`).

### 3.4 Guardrails

- **Input gate (web only):** `_validate_input()` sanitizes, validates length, checks prompt injection, and checks multi-turn attack confidence ≥ 0.7; it returns 403 on block (`src/api/chat.py:334-356`).
- **Telegram:** no sanitizer or injection check is invoked; the bot calls `run_graph` directly (`src/telegram/bot.py:636`, `755`, `1139`, `2553`, `2640`) or `conversation_service.process` (`:848`) **[verified by grep]**.
- **Voice:** `/chat/voice`, `/chat/voice/chunk`, `/chat/voice/turn` route through `_voice_stream`/`_voice_turn_stream` (`src/api/chat.py:51-112`, `238-272`) without `_validate_input`.
- **Output guardrails:** `OutputGuardrailRunner.check()` runs PII redaction, toxicity, and topic enforcement after generation (`src/core/conversation/service.py:104-109`; runner `src/guardrails/output/__init__.py:23-47`). A blocked result raises HTTP 422 (`src/core/conversation/service.py:107-109`).
- **Graph-level checks:** hallucination node, claim verifier, and safety node run for all graph paths (`src/graph/orchestrator.py:393-408`).
- **Safety node fails open:** if the LLM safety check raises on all retries, it sets `state.safe = True`, no issues, score 1.0 (`src/graph/nodes/safety.py:151-158`) **[verified]**.
- **[reasoned]** The layers have different semantics and no documented ordering contract; the 422 output block occurs before persistence (`service.py:104-109`, `543-546`), so a blocked response is not stored, but the graph-level safety verdict and the output runner are not reconciled.

### 3.5 Persistence, observability, and evaluation

- **Tracing:** `PipelineMonitor` keeps at most 1,000 in-memory traces and evicts the oldest (`src/core/monitoring.py:120-146`). On completion, `_save_trace_from_pipeline()` persists request/response/status/error/user/grade/language/intent/node visits/timings/metadata/duration (`src/main.py:129-153`; `src/core/tracing/trace_repository.py:160-178`). Sampled online evaluation runs through `_evaluate_trace()` (`src/main.py:161-186`).
- **Replay completeness:** persisted traces contain node transitions and timings but not prompt versions/hashes, provider attempts, or selected evidence IDs (`trace_repository.py:160-178`) **[verified]**. In-memory traces are evicted, so full reconstruction depends on DB rows and optional LangSmith.
- **Persistence/recovery:** conversation turns, session context, summaries, and evidence are DB-backed (`src/core/memory/session_manager.py:93-108`; `src/core/memory/summarizer.py:142-155`; `src/graph/nodes/evidence_graph.py:103-133`). In-flight graph state is not checkpointed (`src/graph/orchestrator.py:222-234`, `:410`).
- **Evaluation:** offline datasets include biology, chemistry, context, evidence, fanout, integration matrix, loop, misconceptions, multihop, personalization, planner, rewriter, and tutor (`evaluation/datasets/`) **[verified]**. Amharic content appears only in `evaluation/datasets/tutor.json` (`grep -rli`), not as a dedicated benchmark or gate.
- **CI:** `ci.yml` runs Ruff, mypy, pytest (`-m "not slow"`), smoke tests, dashboard i18n/build, Dockerfile lint, and deploy (`.github/workflows/ci.yml:16-135`). Security scans are advisory (`:60-65`). Evaluation is scheduled/manual/labeled-PR (`.github/workflows/evaluate.yml:10-16`), and the PR smoke step ends with `|| true` (`:52-58`), so it cannot fail a PR.

---

## 4. Development harness — current implementation

### 4.1 Context loading and authority

| File/dir | Actual scope and use | Assessment |
|---|---|---|
| `AGENTS.md` (153 lines) | Mandatory agent instructions and module index (`AGENTS.md:1-153`). This is the file OpenCode loads automatically from the repository root; `opencode.jsonc` declares no `instructions` list (`opencode.jsonc:1-10`). | Good entry point; lacks explicit context-load order, status labels, and a safety boundary. |
| `CONTEXT.md` (452 lines) | Glossary plus roadmap/architecture vocabulary; two "Glossary" sections (`CONTEXT.md:1-105`, `105-452`). | Mixes implemented behavior, deferred items ("Conflict Resolution (deferred)" at `:51`), and UI descriptions without status tags. |
| `ANCHORED_SUMMARY.md` (44 lines) | Handoff for streaming/persistence/sidebar; open issue is the Railway `ConversationTurn` FK failure (`:29-34`). | Stale operational note: the code now has an explicit workaround/retry (`src/core/memory/cross_session_recall.py:42-58`) and the note lacks a date/issue close state. |
| `progress.txt` (514 lines) | Append-only engineering log from May 2026 onward (`:1-20`, `:500-514`). | Historical, not a current status index; overlaps `02-Execution/` and task PRDs. |
| `PRODUCT.md` (88 lines) | Product intent, users, positioning, principles (`PRODUCT.md:1-88`). | Clearly product intent; should be labeled as such, not implementation evidence. |
| `tasks/` | One file: `prd-multi-period-lesson-planning.md`. | Overlaps `00-Overview/` and `01-Planning/`; no canonical task index. |
| `00-Overview/`, `01-Planning/`, `02-Execution/`, `03-Review/`, `04-Output/` | 2/119/2/1/1 files. | Planning artifacts dominate; status authority is unclear. |
| `.opencode/` | 17 tracked files: 6 rules, 6 commands, goals state, package manifests (`git ls-files .opencode`). `node_modules/` is local/ignored. | Rules are referenced from `AGENTS.md:96-110`; they are not auto-loaded by OpenCode. |
| `opencode.jsonc` (10 lines) | Model `opencode/deepseek-v4-flash-free`; plugin path `/home/tcyber/.config/opencode/goal-plugin` (`:3-8`). | Machine-specific absolute path; the path exists on this host but is not portable. |
| `.cursor/plans/` | One Cursor plan (`auth_redesign_phases_2-4_a02574f5.plan.md`). | Host-specific, no completion index. |

### 4.2 Agent configuration and skill duplication

- `.agents/skills/`: 46 skill directories, 210 files, tracked.
- `agent/skills/`: 42 directories, 207 files, tracked, and **many same-named `SKILL.md` files differ** (`diff -rq` reported differences for essentially every shared skill) **[verified]**.
- `.claude/skills/`: 42 symlinks into `.agents/skills`, 0 regular files, tracked **[verified]**.
- `skills-lock.json` pins upstream skill sources and hashes (`skills-lock.json:1-20`), but there is no sync rule tying the three trees to it.
- `opencode.jsonc` references a host-specific plugin path (`:4-8`).

**Authority conclusion [reasoned]:** `.agents/skills` is the de-facto canonical tree (`.claude` symlinks to it); `agent/skills` is an unsynchronized divergent copy. No configuration inspected makes `agent/skills` load-bearing.

### 4.3 Task and progress tracking

`tasks/` (PRD), `01-Planning/` (119 files), `02-Execution/`, `progress.txt`, `.opencode/plans/`, `.cursor/plans/`, and `docs/superpowers/plans/` all carry task/plan state. There is no single index that says which plan is current, accepted, or abandoned. `AGENTS.md` points to module rules but not to a task board (`AGENTS.md:96-110`).

### 4.4 Test and validation instructions

- `AGENTS.md:53-68` documents pytest, Ruff, mypy, and pre-commit.
- `.opencode/rules/testing.md` (54 lines) gives targeted test patterns.
- Actual CI: `ruff check src/`, `mypy src/`, `pytest tests/ -m "not slow" --timeout=120 --cov=src`, then smoke tests (`.github/workflows/ci.yml:28-48`).
- `pyproject.toml:16-38` configures pytest markers, coverage source/omit, and `fail_under = 50`; `:40-87` configures Ruff and mypy.
- `.pre-commit-config.yaml:1-14` runs Ruff with `--fix` and `ruff-format`, which **mutate files** when invoked.

### 4.5 Safety boundaries

`AGENTS.md` documents deployment commands (`AGENTS.md:69-82`) but contains no rule such as "read-only by default", "never print secrets", or "require approval before deploy/secret changes" (`grep` for secret/approval/read-only/credential found only the deployment heading, the SECRET_KEY gotcha at `:118`, and the runbook reference at `:137`) **[verified]**. Agents are therefore told how to deploy without a stated approval boundary.

---

## 5. Historical finding reconciliation

The two historical reports cover the same evidence base at different points (ZIP snapshot vs. upstream `main` at `ec0d4f5`) and reach nearly identical findings. "Original report" is `REPORT` (ZIP), `UPSTREAM`, or `Both`. Status vocabulary: `CONFIRMED_OPEN`, `PARTIALLY_RESOLVED`, `RESOLVED`, `REGRESSED`, `SUPERSEDED`, `UNVERIFIED`, `NOT_APPLICABLE`.

### 5.1 Security

| ID | Original report | Original severity | Current status | Current severity | Evidence | Required follow-up |
|---|---|---|---|---|---|---|
| SEC-001 | Both (`REPORT` was CRITICAL; `UPSTREAM` was LOW) | CRITICAL / LOW | **PARTIALLY_RESOLVED** | HIGH (UNVERIFIED liveness) | `.env.production` removed from tracking at HEAD (`d41e55c`; `.gitignore:15`). It remains in history via `f5ae2e6` and `8c479ee`, both ancestors of HEAD. `railway-tokens.yml` and `railway-login.yml` are still tracked (`git ls-files`). Counts-only inspection found 0 `eyJ` markers and 0 long token-like strings in the Railway YAMLs; the historical env file had 21 assignment lines and 3 placeholder-style markers. No values were printed. | Run a secret scanner over tree **and history**; if any live value is found, rotate it and purge history (`git filter-repo`); keep `.env.production` ignored; review the Railway YAML provenance. |
| SEC-002 | Both | HIGH | **RESOLVED** | None | The exact baseline is now recorded: `main` at `d41e55c`, `origin/main` equal, tracked paths verified without printing values (§2.1). | None; keep the baseline in future reviews. |

### 5.2 Runtime

| ID | Original report | Original severity | Current status | Current severity | Evidence | Required follow-up |
|---|---|---|---|---|---|---|
| RUNTIME-001 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | `src/core/memory/truncation.py:1-33`; `src/graph/nodes/tutor.py:263`; `src/llm/manager.py:114-163` has no model context-window logic. | Shared prompt-budget service with model metadata/tokenizer adapters, output reservation, and diagnostics. |
| RUNTIME-002 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | `src/llm/manager.py:184-205`, `274-287` treat all provider errors alike; no context-length classification or prompt reduction. | Classify context errors, trim low-priority context, retry once, keep latest user turn/system policy. |
| RUNTIME-003 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | `src/core/evidence/selector.py:174-192` (`max_tokens` unused at `:187`); `src/graph/nodes/search_fanout.py:360`; `src/graph/nodes/claim_verifier.py:174` (8,000-char clip). | One token-aware evidence budget after ranking, with omitted-evidence provenance. |
| RUNTIME-004 | Both | HIGH | **CONFIRMED_OPEN** | MEDIUM | `src/graph/orchestrator.py:222-234` has no `recursion_limit`; `:410` compiles without one; finite counters exist (`src/graph/state.py:143`; `src/core/loops/controller.py:30-60`). LangGraph's default limit still applies, but no graceful terminal handling exists. | Set an explicit limit, handle `GraphRecursionError` with a terminal fallback, persist the termination reason, and test an adversarial loop. |
| RUNTIME-005 | Both | HIGH | **CONFIRMED_OPEN** | MEDIUM | `src/graph/orchestrator.py:222-234` passes `thread_id`; `:410` compiles with no checkpointer. Whether resumability is a product requirement is **UNVERIFIED**. | Add a durable checkpointer if required; otherwise document no-resume semantics and make retries idempotent. |
| RUNTIME-006 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | Raw turns stored verbatim (`src/core/memory/cross_session_recall.py:24-34`); only summaries are redacted (`src/core/memory/safety.py:15-24`); no retention policy found. | Define retention/redaction for turns, facts, traces, and logs; add deletion/export tests and access controls. |
| RUNTIME-007 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | No TTL/decay/conflict resolution in `src/core/memory/semantic_manager.py:12-109`; context assembly merges newest facts without provenance (`src/core/memory/context_assembler.py:101-127`); recall is newest-first (`src/core/memory/cross_session_recall.py:78-123`). | Store source/time/confidence, apply TTL/decay and conflict resolution, expose provenance to prompts. |
| RUNTIME-008 | Both | HIGH | **CONFIRMED_OPEN** | MEDIUM | Fixed workflow (`src/graph/orchestrator.py:323-410`); no `ToolNode`/`bind_tools` anywhere; `ToolGuard` never instantiated (`src/guardrails/action/guard.py:38-112`; only export at `src/guardrails/action/__init__.py:1`); health registry only registers a name (`src/main.py:217-234`). | Keep the fixed workflow; document that there is no model-selected tool calling, or wire a scoped tool registry with schema, permission, timeout, and result caps. |
| RUNTIME-009 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | `src/graph/nodes/search_fanout.py:268-310`: concurrent gather, exception isolation, but no timeout, semaphore, or deadline. | Per-source timeout, concurrency cap, partial-result reporting, overall deadline. |
| RUNTIME-010 | Both | HIGH | **RESOLVED** | None | `src/llm/manager.py:283-286` re-raises after emitted tokens; `:289-307` handles empty streams via non-streaming fallback. | Keep a regression test for partial-stream failure. |
| RUNTIME-011 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | Only `src/api/chat.py:334-356` validates input. Telegram calls `run_graph` directly (`src/telegram/bot.py:636`, `755`, `1139`, `2553`, `2640`); voice routes bypass validation (`src/api/chat.py:51-112`, `238-272`); `ConversationService` instantiates detectors but never calls them (`src/core/conversation/service.py:33-34`). | Centralize input validation for every public entry point and add bypass tests. |
| RUNTIME-012 | Both | MEDIUM | **CONFIRMED_OPEN** | MEDIUM | Separate layers: `src/api/chat.py:334-356`, `src/core/conversation/service.py:104-109`, graph nodes (`src/graph/orchestrator.py:393-408`), and a fail-open safety node (`src/graph/nodes/safety.py:151-158`). | Document one guardrail contract; test ordering, fail-open/closed behavior, redaction, and blocked output end to end. |
| RUNTIME-013 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | Heuristic quote/citation matching (`src/graph/nodes/claim_verifier.py:90-143`); LLM verifier with 8,000-char evidence clip (`:160-195`); fixed thresholds (`:18-25`, `247-259`). | Claim-level entailment scoring, mandatory citations for curriculum claims, source spans, and separate English/Amharic evaluation. |
| RUNTIME-014 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | `ci.yml` has no evaluation job; `evaluate.yml:10-16` runs only on schedule/manual/labeled PR; PR smoke step ends with `\|\| true` (`:52-58`). | Run a fast deterministic gold subset on every PR and make core safety/retrieval/citation regressions blocking. |
| RUNTIME-015 | Both | HIGH | **CONFIRMED_OPEN** | HIGH | Amharic appears only in `evaluation/datasets/tutor.json`; no language-specific benchmark or gate in `evaluate.yml`/`ci.yml`. | Curated Amharic science benchmark with human-reviewed answers and CI scoring of fidelity, correctness, and citation faithfulness. |
| RUNTIME-016 | Both | MEDIUM | **PARTIALLY_RESOLVED** | MEDIUM | `tests/test_agentic_e2e.py:1-49` exercises the real `build_unified_graph`/`run_graph` with mocked `ModelRouter`/`VectorStoreAdapter`; `tests/contracts/test_llm_provider.py` covers provider contracts; no live-provider path in CI. Validation: 113 targeted tests passed (§9). | Add a deterministic fake-provider compiled-graph suite with DB-backed memory and label unit/integration tiers. |
| RUNTIME-017 | Both | MEDIUM | **PARTIALLY_RESOLVED** | MEDIUM | OpenRouter retries 429 and falls back on 402/429 (`src/llm/providers/openrouter.py:65-99`, `145-170`); `ProviderManager` has no retry/backoff or `Retry-After` (`src/llm/manager.py:114-205`). | Provider error taxonomy, bounded jittered retries, `Retry-After`, structured telemetry. |
| RUNTIME-018 | Both | LOW | **CONFIRMED_OPEN** | LOW | No prompt-cache handling anywhere in `src/` (`grep` for `cache_control`/`cached_tokens`). | Benchmark first; then provider-native caching for stable prefixes with versioned keys. |
| RUNTIME-019 | Both | MEDIUM | **CONFIRMED_OPEN** | MEDIUM | Unbounded state lists (`src/graph/state.py:40-146`); only fan-out (15) and revision (2) caps exist. | Max lengths and serialized-size budgets per collection, with invariant tests. |
| RUNTIME-020 | Both | MEDIUM | **CONFIRMED_OPEN** | MEDIUM | Persisted trace fields (`src/core/tracing/trace_repository.py:160-178`); in-memory eviction (`src/core/monitoring.py:143-145`). No prompt/version hashes or provider attempts. | Persist node transitions, provider attempts, evidence IDs, prompt/version hashes, sanitized error codes. |
| RUNTIME-021 | Both | MEDIUM | **CONFIRMED_OPEN** | MEDIUM | `pip-audit` and Bandit both use `continue-on-error: true` (`.github/workflows/ci.yml:60-65`). | Establish a baseline, then make findings blocking with expiring suppressions. |
| RUNTIME-022 | Both (narrative §2) | MEDIUM | **CONFIRMED_OPEN** | MEDIUM | Summaries only on close/expiry (`src/core/memory/session_manager.py:51-91`; `src/core/memory/summarizer.py:46-54`); active history is truncated (`src/graph/nodes/tutor.py:263`). | Add an active-session compaction trigger or explicitly document truncate-only behavior. |
| RUNTIME-023 | New (this review) | — | **CONFIRMED_OPEN** | MEDIUM | On safety-check failure after retries, `src/graph/nodes/safety.py:151-158` sets `safe=True`, `safety_score=1.0`. | Fail closed, or record an explicit degraded verdict and test it. |
| RUNTIME-024 | New (this review) | — | **CONFIRMED_OPEN** | MEDIUM | `src/graph/nodes/evidence_graph.py:48` creates an `AsyncSession` from the factory, commits at `:133`, and never closes it. | Use `async with`/`finally: await session.close()`. |

### 5.3 Development harness

| ID | Original report | Original severity | Current status | Current severity | Evidence | Required follow-up |
|---|---|---|---|---|---|---|
| DEV-001 | Both | MEDIUM | **CONFIRMED_OPEN** | MEDIUM | `AGENTS.md` 153 lines; `CONTEXT.md` 452; `progress.txt` 514; `PRODUCT.md` 88; `ANCHORED_SUMMARY.md` 44; `01-Planning/` 119 files; `.opencode/rules/` 360 lines. | Make `AGENTS.md` a concise index; tag each doc with status/owner/last-verified; archive stale progress and close stale handoffs. |
| DEV-002 | Both | MEDIUM | **PARTIALLY_RESOLVED** | MEDIUM | `.claude/skills` is now 42 symlinks into `.agents/skills` (210 files); `agent/skills` is a separate 207-file tree whose shared `SKILL.md` files differ (`diff -rq`). | Pick one canonical tree, generate/symlink the rest, prune unrelated skills, and add a sync check. |
| DEV-003 | Both | MEDIUM | **CONFIRMED_OPEN** | MEDIUM | `AGENTS.md:69-82` gives deploy commands; no read-only/secrets-approval rule (`grep`). | Add read-only-by-default, secrets never printed, deploy/secret changes require approval, and validation/diff requirements. |
| DEV-004 | Both | LOW | **PARTIALLY_RESOLVED** | LOW | `opencode.jsonc:4-8` still has a machine-specific absolute plugin path (exists on this host only). The previously suspect test paths now exist (`tests/agents/test_planner.py`, `tests/test_guardrails`). | Document the plugin as optional local config; validate referenced paths in CI. |
| DEV-005 | Both (narrative) | LOW | **CONFIRMED_OPEN** | LOW | `.pre-commit-config.yaml:5-7` runs Ruff `--fix` and `ruff-format`. | Document that hooks mutate files; require diff inspection after running them. |
| DEV-006 | New (this review) | — | **CONFIRMED_OPEN** | MEDIUM | `AGENTS.md:69-82` says Render/GHCR for the API, but CI deploys the API to Railway (`.github/workflows/ci.yml:118-135`); both `render.yaml` and `railway.toml` exist. | Make `AGENTS.md` match the actual deployment path(s) and name the authoritative one. |

---

## 6. Current gap register

Severity criteria: **CRITICAL** = confirmed active credential exposure, exploitable authorization flaw, or severe learner-data exposure; **HIGH** = substantial reliability/safety/privacy/correctness/development-control weakness likely to affect production; **MEDIUM** = meaningful weakness with a practical workaround; **LOW** = limited impact or low-urgency improvement. Effort: **S** ≤ 1–2 days, **M** several days, **L** multi-week/multi-system.

| ID | Harness | Area | Current state | Gap and unmet criterion | Severity | Recommended fix | Effort | Status |
|---|---|---|---|---|---|---|---|---|
| SEC-001 | Runtime/repo | Secrets | `.env.production` untracked at HEAD, still in history; Railway YAMLs tracked | Exposure is unverified but not eliminated; deletion at HEAD does not purge history | HIGH | Secret-scan tree+history; rotate if live; purge history; review YAML provenance | S–M | PARTIALLY_RESOLVED |
| RUNTIME-001 | Runtime | Context budgeting | 4-char estimate, fixed 3,000 history budget | No model-aware budgeting or output reservation | HIGH | Shared budget service | M–L | CONFIRMED_OPEN |
| RUNTIME-002 | Runtime | Overflow recovery | Generic provider fallback only | No context-length classification or prompt reduction | HIGH | Classify, trim, retry once | M | CONFIRMED_OPEN |
| RUNTIME-003 | Runtime | Evidence budget | Count/char caps; selector `max_tokens` unused | Prompt fit and coverage are not guaranteed | HIGH | Token-aware evidence budget with provenance | M | CONFIRMED_OPEN |
| RUNTIME-004 | Runtime | Termination | Finite node counters; no explicit recursion limit/handler | No configured graph-wide stop or graceful terminal state | MEDIUM | Explicit limit + `GraphRecursionError` fallback + test | S | CONFIRMED_OPEN |
| RUNTIME-005 | Runtime | Recovery | No checkpointer | In-flight state is lost on restart; no-resume semantics undocumented | MEDIUM | Checkpointer if required, else document + idempotent retry | M–L | CONFIRMED_OPEN |
| RUNTIME-006 | Runtime | Memory privacy | Raw turns persisted; summary-only redaction; no retention | Learner PII lacks a complete lifecycle policy | HIGH | Retention/redaction/access controls + deletion tests | M–L | CONFIRMED_OPEN |
| RUNTIME-007 | Runtime | Memory correctness | No TTL/decay/conflict resolution | Stale/contradictory facts can be presented as current | HIGH | Provenance, TTL/decay, conflict resolution | M | CONFIRMED_OPEN |
| RUNTIME-008 | Runtime | Tool control | Fixed graph; ToolGuard dead; no tool dispatch | Docs/dead code may imply a capability that does not exist | MEDIUM | Document fixed workflow; remove/rename dead guard, or wire scoped tools | M–L | CONFIRMED_OPEN |
| RUNTIME-009 | Runtime | Retrieval deadlines | Concurrent gather without timeout | A hung retriever stalls the request | HIGH | Per-source timeout, concurrency cap, overall deadline | S–M | CONFIRMED_OPEN |
| RUNTIME-010 | Runtime | Streaming | Fail after first token; empty-stream fallback | None (historical issue fixed) | None | Keep regression test | S | RESOLVED |
| RUNTIME-011 | Runtime | Input guardrails | Only `/chat` validates | Telegram and voice bypass the same contract | HIGH | Centralize validation + bypass tests | M | CONFIRMED_OPEN |
| RUNTIME-012 | Runtime | Guardrail orchestration | Multiple layers, no documented contract; safety fails open | Inconsistent block/redact/fail behavior | MEDIUM | Contract + end-to-end ordering tests | M | CONFIRMED_OPEN |
| RUNTIME-013 | Runtime | Claim verification | Quote/citation heuristics + LLM with 8,000-char clip | Not claim-level entailment; language quality unmeasured | HIGH | Entailment scoring, spans, per-language eval | L–M | CONFIRMED_OPEN |
| RUNTIME-014 | Runtime | Evaluation gate | Eval is scheduled/manual/labeled; PR smoke `\|\| true` | High-risk regressions cannot fail a PR | HIGH | Blocking gold subset on every PR | M | CONFIRMED_OPEN |
| RUNTIME-015 | Runtime | Multilingual eval | Amharic only in `tutor.json` | No proof of Amharic quality/safety/citation fidelity | HIGH | Curated Amharic benchmark + CI score | M–L | CONFIRMED_OPEN |
| RUNTIME-016 | Runtime | Test confidence | Real compiled graph, mocked providers; provider contracts only | No deterministic fake-provider end-to-end in CI | MEDIUM | Fake-provider graph suite + tier labels | M | PARTIALLY_RESOLVED |
| RUNTIME-017 | Runtime | Provider retries | OpenRouter-only 429 retry; no manager-level policy | No common taxonomy/backoff/`Retry-After` | MEDIUM | Manager-level bounded retry policy | M | PARTIALLY_RESOLVED |
| RUNTIME-018 | Runtime | Prompt caching | None | Repeated static context cost/latency | LOW | Benchmark, then versioned provider caching | M | CONFIRMED_OPEN |
| RUNTIME-019 | Runtime | State bounds | Unbounded collections | Memory/trace/prompt growth | MEDIUM | Per-collection budgets + invariant tests | S–M | CONFIRMED_OPEN |
| RUNTIME-020 | Runtime | Trace replay | Selected metadata persisted | Cannot reconstruct provider/evidence decisions fully | MEDIUM | Persist transitions, attempts, evidence IDs, hashes | M | CONFIRMED_OPEN |
| RUNTIME-021 | CI | Security checks | pip-audit/Bandit advisory | Findings cannot block a merge | MEDIUM | Baseline then blocking | S–M | CONFIRMED_OPEN |
| RUNTIME-022 | Runtime | Compaction | Summary only on close/expiry | Long active sessions truncate rather than compact | MEDIUM | Active-session compaction or documented policy | M | CONFIRMED_OPEN |
| RUNTIME-023 | Runtime | Safety fail-open | LLM failure ⇒ safe=True | A failed check is reported as a pass | MEDIUM | Fail closed or explicit degraded verdict | S | CONFIRMED_OPEN |
| RUNTIME-024 | Runtime | DB resources | EvidenceGraph session never closed | Connection leak under load | MEDIUM | `finally` close / context manager | S | CONFIRMED_OPEN |
| DEV-001 | Dev | Context duplication | Overlapping AGENTS/CONTEXT/progress/planning docs | Stale or contradictory context for fresh agents | MEDIUM | Concise index + status tags + archive | M | CONFIRMED_OPEN |
| DEV-002 | Dev | Skill duplication | `.claude` symlinks `.agents`; `agent/skills` diverges | Tool-dependent skill drift | MEDIUM | One canonical tree + sync check | M | PARTIALLY_RESOLVED |
| DEV-003 | Dev | Safety boundary | No secrets/deploy approval rule in `AGENTS.md` | Agents can deploy or touch secrets without a stated boundary | MEDIUM | Add explicit boundary rules | S | CONFIRMED_OPEN |
| DEV-004 | Dev | Path drift | Absolute plugin path in `opencode.jsonc` | Machine-specific config breaks elsewhere | LOW | Optional local config + CI path validation | S | PARTIALLY_RESOLVED |
| DEV-005 | Dev | Pre-commit mutation | Ruff `--fix`/format hooks | Agent runs can modify files unexpectedly | LOW | Document and require diff inspection | S | CONFIRMED_OPEN |
| DEV-006 | Dev | Deployment truth | AGENTS says Render; CI deploys Railway | Agents may follow the wrong deploy path | MEDIUM | Reconcile docs with CI and name the authority | S | CONFIRMED_OPEN |

---

## 7. What works well

1. **Deterministic, bounded graph structure.** Nodes and conditional edges are explicit (`src/graph/orchestrator.py:323-410`), and retrieval/revision loops have real counters and a controller (`src/graph/state.py:143`; `src/core/loops/controller.py:30-60`).
2. **Retrieval hygiene.** Fan-out deduplicates, filters garbled text, ranks, caps at 15, and isolates source failures (`src/graph/nodes/search_fanout.py:310-360`).
3. **Rich learner memory.** Context assembly combines session, Socratic state, preferences, mastery, misconceptions, semantic facts, summaries, and cross-session turns under a shared budget (`src/core/memory/context_assembler.py:25-70`, `101-243`), with DB and best-effort vector persistence (`src/core/memory/summarizer.py:122-155`).
4. **Provider resilience and trace foundations.** Fallback, circuit breakers, post-first-token stream protection, and persisted pipeline traces all exist (`src/llm/manager.py:136-205`, `283-286`; `src/llm/circuit_breaker.py:14-66`; `src/main.py:129-153`).
5. **Real automated quality pipeline.** CI runs Ruff, mypy, pytest with coverage, smoke tests, dashboard i18n/build, and Dockerfile lint (`.github/workflows/ci.yml:16-116`), and the local checkout passes Ruff and 113 targeted tests (§9).

---

## 8. Top five priorities

1. **Resolve the secret exposure question (SEC-001).**
   - Why first: it is the only finding with a possible immediate security impact, and it is cheap to verify.
   - Acceptance: a full tree+history secret scan has run; any live credential is rotated and purged; `.env.production` is ignored; the Railway YAML provenance is documented. No values are printed.

2. **Centralize input validation across entry points (RUNTIME-011).**
   - Why second: prompt-injection and multi-turn checks currently protect only the web chat route; Telegram and voice are unguarded.
   - Acceptance: Telegram, voice, and web all call one validation function; bypass tests for each entry point exist and pass.

3. **Introduce a model-aware prompt budget and overflow recovery (RUNTIME-001, RUNTIME-002, RUNTIME-003).**
   - Why third: this is the largest cross-cutting reliability risk and it depends on the provider/model metadata that already exists in the LLM layer.
   - Acceptance: a single budget service accounts for system prompt, memory, history, evidence, and reserved output; a simulated context-length error triggers deterministic trimming and one retry; unit tests cover the budget and the recovery path.

4. **Make a small gold evaluation suite blocking, including Amharic (RUNTIME-014, RUNTIME-015).**
   - Why fourth: it protects every later change, including priorities 2–3, from silent regressions.
   - Acceptance: a fast deterministic subset runs on every PR; retrieval grounding, citation validity, injection, PII, provider fallback, and Amharic items are scored; the workflow fails on regression.

5. **Define memory data governance (RUNTIME-006, RUNTIME-007).**
   - Why fifth: it is a learner-privacy and correctness issue that requires a policy decision before code; it benefits from the retention hooks added alongside the eval work.
   - Acceptance: a documented retention/redaction policy covers turns, facts, summaries, and traces; facts carry provenance and an expiry/confidence policy; deletion and export paths are tested.

---

## 9. Validation record

### Commands run (read-only unless noted)

| Command | Result |
|---|---|
| `pwd`, `git status --branch`, `git log -1`, `git branch -vv`, `git remote -v` | Baseline recorded in §2.1 |
| `git ls-files -- .env.production .env.prod .env railway-tokens.yml railway-login.yml` | Only `railway-login.yml`, `railway-tokens.yml` tracked |
| `git check-ignore -v .env.production .env.prod .env` | Ignored by `.gitignore:15-17` |
| `git log --all --oneline -- .env.production` | `f5ae2e6`, `8c479ee`, `d41e55c`; first two are ancestors of HEAD |
| Counts-only scans (`grep -c 'eyJ'`, long-token count, placeholder-marker count) | 0 token markers in Railway YAMLs; 3 placeholder markers / 21 assignments in the historical env file. No values printed |
| `git rev-parse HEAD origin/main`; `git rev-list --count ec0d4f5..HEAD` | Equal refs; 9 commits since the upstream review |
| `find`/`wc -l` over skills trees; `diff -rq .agents/skills agent/skills`; `find .claude -type l` | 210 vs 207 files, widespread differences; 42 `.claude` symlinks |
| `grep` for `recursion_limit`, `checkpointer`, `ToolNode`, `bind_tools`, `cache_control`, timeouts, truncation, sanitizer usage | Findings in §3 |
| `.venv/bin/ruff check src/` | **All checks passed** |
| `pytest tests/test_truncation.py tests/test_agentic_e2e.py tests/test_evidence_graph_node.py -q` | **27 passed** (48.5 s) |
| `pytest tests/test_memory.py tests/test_llm.py tests/contracts tests/test_conversation_service.py -q` | **86 passed** (89.5 s) |

Total targeted tests: **113 passed**. One environment warning: `asyncio_default_test_loop_scope` is unknown to the installed pytest-asyncio version.

### Checks not run, and why

- **Full `pytest tests/` and `mypy src/`:** the full suite is long and may need external services; mypy is a CI gate and was not needed to establish the findings. Both are safe to run in CI.
- **Live provider, Postgres, Redis, Docker, dashboard, and LangSmith evaluation:** require external services/credentials; out of scope for a read-only review.
- **`pre-commit run`:** its hooks modify files (`--fix`), which conflicts with the no-write constraint.
- **`git fetch`:** not run, so upstream freshness beyond the local `origin/main` ref is unverified.

### Remaining uncertainty

- `.env.production` values were deliberately not inspected; liveness of any credential is **UNVERIFIED**.
- `railway-tokens.yml` / `railway-login.yml` content was inspected only by pattern counts.
- Whether mid-turn graph resumability is a product requirement is **UNVERIFIED**.
- The test subset does not prove full-suite or live-provider behavior.
- Line numbers refer to `d41e55c`; other branches/worktrees may differ.

---

## 10. Recommended next implementation sequence

These are proposed slices only; nothing was implemented in this review.

1. **Documentation-only: harness baseline and safety boundary.**
   - Add the baseline (HEAD, branch, report date) and a status table to `AGENTS.md`; add read-only-by-default, never-print-secrets, and deploy/secret-approval rules; reconcile the Render/Railway deployment text (DEV-001, DEV-003, DEV-006).
   - Acceptance: a fresh agent can name the authoritative docs and the forbidden actions from `AGENTS.md` alone.

2. **Security verification: secret scan and history decision (SEC-001).**
   - Run a scanner over tree and history without printing values; rotate and purge only if live values are confirmed; document the outcome.
   - Acceptance: a recorded clean scan or a completed rotation/purge; `.env.production` remains ignored.

3. **Test-first: input guardrail parity (RUNTIME-011).**
   - Write failing tests for Telegram, voice, and web entry points, then centralize validation.
   - Acceptance: all entry points share one function; bypass tests pass.

4. **Test-first: prompt budget and overflow recovery (RUNTIME-001/002/003).**
   - Add budget unit tests and a simulated context-length error, then implement the budget service and one-shot trim/retry.
   - Acceptance: budget includes output reservation; overflow retries once with a reduced prompt; evidence omissions are recorded.

5. **Implementation: retrieval deadlines (RUNTIME-009).**
   - Per-source timeout, concurrency cap, and an overall fan-out deadline with partial-result reporting.
   - Acceptance: a hanging fake retriever cannot hold the request beyond the deadline.

6. **Implementation: graph termination and resource cleanup (RUNTIME-004/024).**
   - Explicit recursion limit, `GraphRecursionError` terminal fallback, and closing the evidence-graph session.
   - Acceptance: adversarial-loop test ends gracefully; no unclosed-session warning in the evidence test.

7. **Test-first: blocking gold evaluation, including Amharic (RUNTIME-014/015).**
   - Build a fast deterministic subset, remove `|| true` from the PR eval step, and add Amharic items.
   - Acceptance: a deliberately regressed retrieval/citation case fails the PR workflow.

8. **Policy then implementation: memory governance (RUNTIME-006/007).**
   - Write the retention/redaction/provenance policy first, then implement TTL/conflict handling and deletion tests.
   - Acceptance: facts carry provenance and expiry; a deletion request removes turns, summaries, and derived facts.

9. **Documentation-only: tool-calling truthfulness (RUNTIME-008).**
   - State that the tutoring harness is a fixed workflow with no model-selected tools, and either remove or clearly label `ToolGuard` as unwired.
   - Acceptance: no document implies a dispatcher exists; the dead code is labeled or deleted.

---

**Review limitation:** this is a static review plus targeted local tests at `d41e55c`, not a release sign-off. Secret liveness, live-provider behavior, and upstream freshness remain unverified as noted in §9.

# Architecture Decision Records

This is the index for root-level ADRs. Records are immutable history: a later
record supersedes an earlier one rather than rewriting it.

Decision dates are not recorded consistently. Git first-seen dates are not
included here because they are not the date a decision was made.

## Root ADRs

| ID | Decision | Status | Relationships |
|----|----------|--------|---------------|
| [0001](0001-evidence-graph-full-content.md) | Evidence Graph stores full chunk content | Accepted | Related to 0004 |
| [0002](0002-hybrid-orchestrator-routing.md) | Hybrid Orchestrator routing | Accepted | Governs the unified graph routing |
| [0003](0003-agentic-rag-architecture.md) | Agentic RAG architecture | Accepted | Platform-level decision |
| [0004](0004-evidence-graph-persistence-model.md) | Evidence Graph persistence model | Accepted | Depends on 0001 |
| [0005](0005-memory-event-flat-json.md) | Memory event storage: flat JSONB over normalized tables | Accepted | Implemented by the memory event store |
| [0006](0006-event-bus-evolutionary-approach.md) | Event bus: evolutionary approach over PRD-002 | Accepted | Implemented in part by 0009 |
| [0007](0007-knowledge-graph-adjacency-tables.md) | Knowledge graph: named adjacency tables | Accepted | Extended by 0008 |
| [0008](0008-topic-prerequisite-adjacency-table.md) | Topic-prerequisite adjacency table | Accepted | Extends 0007 |
| [0009](0009-event-logger-schema-subscriber.md) | EventLogger schema validation and subscriber registry | Accepted (implemented) | Implements 0006 |
| [0010](0010-assessment-studio.md) | Assessment Studio: diagnostics and exit tickets | Accepted | Related to 0012 |
| [0011](0011-intervention-analytics.md) | Intervention analytics and effectiveness | Accepted | Distinct from recovery plans |
| [0012](0012-adaptive-lesson-planning.md) | Adaptive lesson planning: differentiation and diagram suggestions | Accepted | Includes the exit-ticket work from 0010 |
| [0013](0013-role-first-signup-wizard.md) | Role-first, URL-driven signup wizard | Accepted | Implemented in auth code and tests |
| [0014](0014-snapshot-partial-degradation.md) | LearnerSnapshot uses partial degradation on source failure | Accepted | Formerly misnumbered as a second 0001 |

## Dashboard ADRs

The dashboard has its own ADR namespace under `dashboard/docs/adr/`.

| ID | Decision | Status |
|----|----------|--------|
| [0001](../../dashboard/docs/adr/0001-cutover-strategy.md) | Dashboard redesign cutover strategy: build alongside, swap atomically | Not recorded in the record |

## Status vocabulary

Use `Proposed`, `Accepted`, `Superseded`, `Deprecated`, or `Rejected`.
Record implementation state separately (for example, “Accepted; implemented”).

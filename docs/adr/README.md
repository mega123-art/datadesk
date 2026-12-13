# Architecture decision records

A short note for each long-lived decision, so it isn't argued again from scratch.

## Accepted

| ADR | Decision | Date |
|---|---|---|
| [0001](0001-phase-order-and-stack.md) | Memory-first phase order, Postgres + pgvector, modular monolith, teaching protocol | 2026-12-08 |
| [0002](0002-search-stack-and-models.md) | Postgres 17, `pg_textsearch` BM25, Voyage models | 2026-12-13 |
| [0003](0003-models-memory-schema-and-open-decisions.md) | Reranker, embedding size, Claude model, memory schema rules, remaining open decisions | 2026-12-13 |

## Still to decide

From the blueprint's proposed register (L68672–68692). A record is written when the decision
is made, with the next free number.

| Area | What must be established | Where it comes up (roadmap) |
|---|---|---|
| Event delivery | Outbox, idempotent consumers, delivery guarantees | 1.9 |
| Authorization model | Tenant, workspace, resource, row and column scope | 1.14, 5.2 |
| Workflow durability | Checkpoint and recovery guarantees | 2.3, 4.7 |
| Model gateway | Fallback behaviour, retries on provider rate limits, per-task routing (model chosen in ADR-0003) | 2.6 |
| Artifact storage | Size, lifecycle, retention, access | 3.3 |
| Deployment topology | API, worker, scheduler and dispatcher roles | 5.17 |

Overall architecture, domain dependency rules and persistence are covered by ADR-0001
(dependency rules are enforced by `tests/test_architecture.py`).

## Template

File name: `NNNN-short-title.md`

```markdown
# ADR-NNNN: Title

- Status: Proposed | Accepted | Superseded by ADR-NNNN
- Date: YYYY-MM-DD

## Context
What problem forces a decision?

## Options considered

## Decision

## Consequences
What gets easier, what gets harder.

## Revisit if
```

# ADR-0001: Phase order, stack, and teaching protocol

- Status: Accepted
- Date: 2026-12-08

## Context

The DataDesk blueprint (ChatGPT export, ~68.8k lines) designs a full AI data-analyst platform but contains no code. The goal is to learn AI engineering deeply — memory and LLM systems first, then the agent harness/core, then the analytical engine, then multi-agent — without producing a junk project of loose scripts, ad-hoc seeds, and unexplained code dumps.

## Decisions

1. **Learning order: memory-first.**
   Phases: 0 setup → 1 memory+LLM → 2 harness core → 3 analytical core → 4 multi-agent + adaptive routing.
   This deliberately deviates from Lesson 11.1's suggested analytical-core-first build order (blueprint L68697–68725). Rationale: memory is self-contained and testable without the analytical engine; the analytical core (Phase 3) then consumes a working memory system. Trade-off accepted: the "defensible answer" vertical slice arrives later.

2. **Multi-agent is committed, not skipped.**
   Phase 4 implements the blueprint's Option C (hybrid adaptive architecture, L656–740): one shared harness with deterministic, single-agent, and multi-agent execution modes. Follows the blueprint's own order — harness first, multi-agent only where experiments show it helps (L508, L726) — and ends with a single-vs-multi benchmark on identical eval scenarios.

3. **PostgreSQL + pgvector as the single engine initially.**
   One database for memory, metric registry, run state, and the Olist analytical data. This matches the blueprint's memory baseline (L3627) and its "no extra infrastructure until a measured requirement justifies it" rule (L3647). DuckDB was only ever suggested for the local Olist warehouse (L9368); it may be added later behind a database-adapter boundary. Olist (~1M rows) is well within Postgres's capability. SQLAlchemy + Alembic for persistence and migrations; Pydantic for contracts.

4. **Modular monolith, src layout, inward dependencies.**
   Per Lesson 11.1 (L68302–68789): domain modules (memory, retrieval, harness, analytics), ports/interfaces, infrastructure adapters. No microservices, no graph database, no separate vector store, no message broker initially.

5. **No junk artifacts.**
   All schema changes are Alembic migrations. Seed data loads through typed CLI commands (`datadesk seed olist`), idempotent and versioned. Experiments are eval tests in `tests/`, never throwaway scripts or notebooks. Raw CSVs live gitignored in `data/`.

6. **Teaching protocol.**
   Before each task: read the referenced blueprint line ranges (see `docs/roadmap.md`) and explain the concepts. Code is then written incrementally, file by file, with every line explained — no large unexplained dumps. Every task ships with tests/evals. Edge-case subsections inside covered lessons are read and summarized; deferred implementation is tracked explicitly in the roadmap, never silently dropped.

7. **AI-specific security (Lesson 8.5) is core, not deferred.**
   Prompt injection, memory poisoning, goal hijack, action gates, and agent-to-agent trust are distributed into Phases 1, 2, and 4. Only enterprise security (8.1–8.4) is deferred.

8. **Memory integrity is non-negotiable.**
   The memory model is never simplified for convenience: claims + evidence separation, bitemporal versioning, three status dimensions (epistemic/lifecycle/review), governance/approval, tenant isolation, and poisoning defense all land in Phase 1. The minimal versioned metric registry (`metrics` + `metric_versions`) moves from Phase 3 into Phase 1 (blueprint L3264–3313 treats it as part of the memory architecture); Phase 3 expands it. Any future deviation from the blueprint's memory design requires a new ADR plus benchmark evidence that quality is unharmed.

## Consequences

- One engine to operate; transactions span memory + projections; pgvector HNSW filtering caveats must be tested with tenant isolation (blueprint L1792).
- Phase 2's harness must run *workflows* with per-agent context isolation and scoped permissions from day one, so Phase 4 adds a supervisor workflow + routing policy rather than a rewrite.
- Evaluation is cross-cutting from Phase 1 (memory benchmarks, baselines A–E) instead of a final add-on.
- Revisit this ADR if: analytics performance demands DuckDB, or Phase 3 reveals memory-first ordering blocked a critical dependency.

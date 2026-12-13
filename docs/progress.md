# DataDesk Progress Log

How we run sessions — read this at the start of every session.

## Session ritual

1. **Resume**: read this file (last session entry + next task) and `docs/roadmap.md`.
2. **Read**: open the blueprint at the task's line range. Read it together, explain concepts. No skipping.
3. **Check understanding**: answer the blueprint's knowledge-check questions (or 2–3 questions I ask) before writing code.
4. **Build**: code file-by-file, every line explained. Small steps, run as we go.
5. **Verify**: tests/evals for the task pass.
6. **Record**: tick the roadmap checkbox, append a session entry below, `git commit`.

Rules:
- Reading tasks ≈ 1 session. Build tasks may span 2–3 sessions — split at natural boundaries and note the stopping point.
- Never start coding a task whose blueprint reading isn't done.
- If a session goes sideways, write down where we stopped; the next session resumes from this file, not from memory.

## Session commands

- **Start**: say `start session` (or paste the kickoff prompt below in a fresh chat).
- **End**: say `end session` — the agent runs tests, ticks the roadmap checkbox, appends a log entry (incl. exact stopping point if mid-task), and git commits.
- Anytime: `why?`, `explain this line`, `slow down`, `quiz me`, `I type, you review`.

## Kickoff prompt (paste into a new session)

> Read docs/progress.md and docs/roadmap.md in /Users/parthagrawal99/Desktop/datadesk.
> Continue with the next unchecked task. Follow the working agreement in the roadmap:
> read the referenced blueprint lines first, explain, then code line-by-line with tests.
> No script dumps. Update the roadmap checkbox and progress log when done.

## Task status

Current phase: **1 — Memory + LLM core**
Next task: **1.10 — Build: hybrid retrieval engine** (pass 1a order: 1.6 → 1.10 → 1.12 → 1.15a → 1.15)

## Session log

<!-- Append entries below. Template:

### Session N — YYYY-MM-DD — Task X.Y
- Read: blueprint L####–#### (key ideas: ...)
- Built: files touched, what each does
- Verified: tests/evals run + result
- Stopped at: (if mid-task, exact stopping point)
- Next: task X.Z
-->

### Session 1 — 2026-12-09 — Task 0.1 (Repo scaffold) ✅
- Read: blueprint L68302–68789 (Lesson 11.1: twelve domains, control vs execution plane, state ownership, inward dependency direction, trust boundaries, ADRs). General primer taught: modular monolith vs microservices, src layout, pyproject/entry points, ports & adapters, schema-as-code. Knowledge check answered; Q3 (state ownership) and Q4 (vector-DB rationale: transactional consistency, not "same row") re-taught.
- Built (file-by-file, all lines explained):
  - `pyproject.toml`, `.python-version` (3.12), `.gitignore`, `uv.lock` — uv-managed editable install; `datadesk` entry point.
  - `src/datadesk/`: `__init__.py` (version), `cli.py` (Typer, `--version`), `config.py` (pydantic-settings, `DATADESK_*` env), `db.py` (engine factory, pool_pre_ping).
  - Domain skeletons `shared/ memory/ semantic/ harness/ analytics/` — ownership contracts in docstrings.
  - `docker-compose.yml` — pgvector/pgvector:pg16, healthcheck, named volume, host port **54320**.
  - Alembic: `alembic.ini` + `migrations/` wired to `get_settings()` (no hardcoded URL); migration `5db0a11de417` enables pgvector (idempotent).
  - `tests/`: package, CLI, config, **architecture test** (AST-enforced import rules), DB integration tests (skip when DB unreachable).
- Verified: 12/12 tests pass; ruff check/format clean; `alembic upgrade head` applied; `vector 1.0.0` enabled; `datadesk --version` → 0.1.0.
- Environment notes: host ports 5432/5433/5434 are occupied by pre-existing Postgres instances on this machine → DataDesk DB published on **54320** (compose + config default + tests moved together). Docker Desktop must be running for integration tests; they skip gracefully otherwise.
- Next: task 0.2 — Olist seed command. Read blueprint L9368 and L7721–7727 first.

### Session 2 — 2026-12-12 — Task 0.2 (Olist seed) ✅
- Read: blueprint L7700–7760 (measure / metric / dimension / grain); L9368 (DuckDB suggestion, superseded by ADR-0001). Taught: join fan-out, idempotency, transactions, keys. Check questions: fan-out answered; the other two were explained instead.
- Built:
  - Migrations `8c1f4a2b9d07` (nine `olist` tables, source copied as-is) and `b47d9e1c5a32` (`olist.seed_receipts`).
  - `src/datadesk/seed.py` — COPY loader, one transaction, SHA-256 receipts; `datadesk seed olist` in `cli.py`.
  - `tests/test_seed.py` (rolled back, real data untouched); `seed` added to infrastructure modules in the architecture test.
- Data notes: `review_id` repeats; 2 categories have no translation and 610 products no category; some zip prefixes are absent from geolocation; `customer_id` is per order (use `customer_unique_id` for a person).
- Verified: 16/16 tests pass; real load succeeded and a rerun was a no-op.
- Environment: this machine needed `uv` installed; CSVs are in `data/olist/`.
- Next: task 0.3 — read blueprint L68615–68692.

### Session 2 (cont.) — 2026-12-12 — Task 0.3 (ADR register) ✅
- Read: blueprint L68615–68692 (what an ADR captures; don't pick technology before a requirement).
- Built: `docs/adr/README.md` — accepted records, open decisions mapped to roadmap tasks, template.
- Next: task 1.0 — memory primer; then contrast with blueprint L16239–16467.

### Session 2 (cont.) — 2026-12-12 — Task 1.0 (Memory primer) ✅
- Read: blueprint L16239–16467 (memory is not chat history; five categories; memory is not execution authority).
- Taught: why models are stateless, strategies and real systems, the memory cycle, failure modes, evaluation.
- Next: task 1.1 — read blueprint L1085–1479.

### Session 2 (cont.) — 2026-12-12 — Task 1.1 (Context engineering) ✅
- Read: blueprint L1085–1479 (memory vs context, assembly steps, just-in-time context, hybrid approach C, design principles).
- Next: task 1.2 — retrieval primer, then blueprint L1512–1869.

### Session 3 — 2026-12-13 — Task 1.2 (Retrieval) — ✅
- Read: blueprint L1512–1869 (four search methods, RRF, reranking, evaluation). Worked example taught step by step.
- Decided: ADR-0002 — Postgres 17 + `pg_textsearch` (BM25), Voyage for embeddings and reranking.
- Built: `docker/db/Dockerfile`, compose change, migration `c93a6f0e2d18`, BM25 test. Database recreated and Olist reseeded.
- Verified: 17/17 tests pass.
- Next: task 1.3 in parts, starting with L1874–2628.

### Session 3 (cont.) — 2026-12-13 — Task 1.3 (Persistent memory architecture) ✅
- Read in four parts: L1874–2628 (memory model), L2628–3061 (six components), L3062–3313 (bitemporal, conflicts, trust, metric registry), L3313–3719 (memory types, ingestion, consolidation, event sourcing, retrieval targets, entities, warehouse boundary, security, build order, evaluation, open decisions); 10.1 §4.7 L48790–48815.
- Found: status values mixed across fields (fixed by three status fields); two-row correction table leaves earlier dates unanswered (three rows needed); 10.1 puts context preparation in the memory domain, Lesson 2 in the agent runtime (decide at 1.12).
- Next: task 1.4 — embeddings primer, metric/grain note, then a field-by-field checklist from every referenced range before writing migrations.

#### To include when building task 1.4 (found while reading 1.3)
- Review status as its own column, next to epistemic and lifecycle status (7.13 §7, L20558–20659).
- Tenant column on every memory table, not only on claims (isolation, task 1.14).
- Rule for closing the old version's recorded period when a new version is added (bitemporal, L3126–3177).
- A correction needs three rows, not two: close the old row's recorded period, restate the old value with its corrected valid end, add the new value. The blueprint's two-row table (L3157–3160) leaves dates before the change with no current answer.

### Session 3 (cont.) — 2026-12-13 — Task 1.4 (Memory schema) ✅
- Read (new for this task): 7.11 Part 3 L16467–16727, Part 8 L17494–17566, Part 12 L17961–18067; rest read in 1.3.
- Decided: ADR-0003 — `rerank-3`, `voyage-4` at 1024 dims, Claude Opus 5.5, schema rules, context-package split, open items assigned to their tasks.
- Built: migrations `d2a8f61c4b90` (tenants, append-only guard, audit log) and `e5b3c07a9f21` (memory + metric registry); `docs/memory-schema-checklist.md`; `tests/test_memory_schema.py`. The "to include" items above are all built.
- Verified: 26/26 tests pass; migrations upgrade, downgrade and re-upgrade cleanly.
- Next: task 1.5 — read 10.5 §7 L57600–57707 and gateway basics L57245–57363.

### Session 3 (cont.) — 2026-12-13 — Task 1.5 (Model gateway + structured output) ✅
- Read: 10.5 §3 L57245–57363 (gateway: responsibilities, non-responsibilities, interface), §7 L57600–57707 (structured output, three validation layers). Primer: prompt-only vs tool calling vs constrained output; provider differences.
- Decided (ADR-0003 update): OpenRouter as optional second provider; server-side refusal fallback; three checks always in our code; sync calls for now.
- Built: `shared/model_gateway.py` (port), `llm/` (capabilities, strict schema, `StructuredGateway`, Anthropic/OpenRouter/fake adapters, factory), `memory/contracts.py` (claim extraction v1 + meaning check), settings for provider/model/OpenRouter key; `anthropic` and `httpx` added; architecture test extended.
- Verified: 40 passed, 1 skipped (live test, needs DATADESK_LIVE_LLM=1 and credentials).
- Next: task 1.6 — read Lesson 6 §3 L4685–4814 and 7.11 Part 4 L16727–16945.

### Session 3 (cont.) — 2026-12-13 — Task 1.6 (Ingestion + claim extraction) ✅
- Read: Lesson 6 §3 L4685–4814 (seven pipeline stages), 7.11 Part 4 L16727–16945 (admission policy, extraction, normalisation, consolidation preview). Concept notes: idempotency; ingested text is untrusted data.
- Built: migration `f1c6a92d3e57` (`memory.source_contents`); `memory/contracts.py` v2 (classification + extraction with date evidence, confidence, ambiguities); `memory/prompts.py`; `memory/ingestion.py` (pipeline, admission policy, normalisation); `persistence/memory_store.py` (Postgres port); CLI `datadesk tenant create`, `datadesk memory ingest`.
- Verified: 50 passed, 1 skipped (live). Database container had stopped; restarted with `docker compose up -d`.
- Next: task 1.10 — read 7.12 L18202–19626 (in parts).

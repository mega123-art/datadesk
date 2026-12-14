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

> Read docs/progress.md and docs/roadmap.md in /home/parth/datadesk.
> Continue with the next unchecked task. Follow the working agreement in the roadmap:
> read the referenced blueprint lines first, explain, then code line-by-line with tests.
> No script dumps. Update the roadmap checkbox and progress log when done.

## Task status

Current phase: **1 — Memory + LLM core**
Next task: **1.15 — Eval: memory benchmark engine** (pass 1a order: 1.6 → 1.10 → 1.12 → 1.15a → 1.15)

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

### Session 4 — 2026-12-14 — Task 1.10 (Hybrid retrieval engine) — in progress, session A of 2 done
- Read: 7.12 L18202–19626 in four parts (pipeline; query understanding and decomposition; four search methods; RRF; hard filters vs ranking signals; recency ≠ authority; bitemporal queries and edge cases; multi-hop bounds and paths; reranking and evidence-aware groups; context package, budgets, summaries; poisoning and the secure path; caching keys and invalidation; retrieval metrics and the business checks; failure catalogue and traces; components, output contract, the 11-step lifecycle). The 5 checkpoint questions are not in the file.
- Found: claims with no dates are stored as "always valid" (label them, don't filter); `approved_by` is free text (authority check is 1.8 / 1.14); a source's sensitivity can be raised after its claims copied it (recheck evidence on the source); filtering must be inside each search, not after; rejection counts would reveal hidden records (trace only).
- Decided (ADR-0003, Retrieval section): source chunks searchable; one-call interpreter; content-free trace table; Voyage via MongoDB Atlas endpoint; development LLM is OpenRouter `anthropic/claude-haiku-5.5`; keys in `.env` (gitignored).
- Built (session A):
  - `memory/retrieval_contracts.py` — interpretation contract + meaning check, `AccessScope` (no default access), `RetrievalRequest`, `RetrievedItem`, `RetrievalResult`.
  - `shared/retrieval_models.py` (port), `llm/adapters/voyage.py` (embedder + reranker), `llm/adapters/fake_retrieval.py`, settings + `build_retrieval_models`; OpenRouter Haiku in the capability list.
  - Migration `a7d4e2b91c08`: chunk columns on `search_projections`, `memory.retrieval_traces`.
  - `memory/indexing.py` (chunking, text recipes, idempotent loop), `persistence/index_store.py`, CLI `datadesk memory index`.
  - `tests/conftest.py` now holds the shared rolled-back `conn` fixture.
- Verified: 86 passed, 2 skipped (live tests; both pass when enabled). Real run: tenant `demo` created, one message ingested (Haiku via OpenRouter), indexed with Voyage; rerun indexed nothing.
- Built (session B, steps 5–6):
  - `memory/retrieval.py` — `RetrievalStore` port and `Candidate`; engine: `fuse` (RRF k=60), `group_for` (status → group), `build_request` (code, not model), `retrieve` (search, fuse, rerank inside groups, evidence recheck, labels, coverage gaps, trace on success and failure), `interpret` + `ask` (question → result).
  - `persistence/retrieval_store.py` — hard filters written once; lexical (BM25) and semantic (exact cosine) score only a MATERIALIZED set of allowed projections; structured search from the main tables; evidence recheck; unindexed count; rejection counts; entity resolution (approved aliases only); trace writer.
  - `memory/prompts.py` — `interpret-v1`. ADR-0003: filters-before-scoring, shared BM25 statistics limit (1.14), tenant-wide registry.
  - Test isolation: ingestion tests now scope their queries to their own tenant (they had assumed an empty database).
- Verified: 112 passed, 2 skipped. Removing the scope filter makes the two leak tests fail (checked, then restored).
- Stopped at: step 7 — CLI `datadesk memory search` (prints groups, labels, gaps; access flags required), one opt-in live test (Haiku + Voyage), the §13.3 cases still missing as tests (paraphrase lookup, prompt injection inside a source treated as content), then tick 1.10, ADR/README touch-ups, commit.
- Next: finish task 1.10 (step 7), then task 1.12.

### Session 5 — 2026-12-14 — Task 1.10 (Hybrid retrieval engine), step 7 ✅
- Read: 7.12 §13 L19323–19389 again (metrics; business checks; the ten §13.3 cases).
- Built:
  - `AccessScope.parse` (`tenant`, `type:id`; same spelling as the store; schema rule still enforced).
  - CLI `datadesk memory search QUESTION --tenant T --scope S [--scope …] [--max-sensitivity] [--actor]`: no scope, no run (exit 2). `render_result` prints group headings, every status label, "dates not stated", approver "(not yet verified)", withheld evidence, gaps, ask-backs, unindexed count, trace id.
  - `tests/test_retrieval_cases.py`: map of the ten §13.3 cases to their tests; new: paraphrase (a decoy shares the literal words; meaning must rank the right record above it), conflicting definitions end to end, similar entity names, prompt injection in a source (returned word for word as `source_text`, no status, nothing changed); opt-in live paraphrase test (needs `DATADESK_LIVE_LLM=1` and `DATADESK_LIVE_RETRIEVAL=1`).
  - CLI tests: access refused, bad scope, rendering, an offline end-to-end run against the rolled-back world.
  - ADR-0003 Retrieval: search command, order-of-checks gap, provider rate limits. ADR register: retries under 2.6.
- Found:
  - The first paraphrase test passed even with the meaning step removed: vector search always returns its nearest records, so "found" proves nothing. Rewritten to compare ranks against a decoy; it now fails when meaning is removed. The conflict and injection tests were also broken on purpose to check they fail.
  - The interpreter model is called before the tenant is checked (a mistyped tenant costs one model call). Fix at 1.14: resolve the asker first.
  - Voyage without a payment method allows 3 requests per minute; the live paraphrase test needs about five, so it failed with HTTP 429 (not a code fault). Add a payment method in the MongoDB/Voyage billing page (free tokens still apply), then rerun it.
- Verified: 130 passed, 3 skipped (live tests). ruff clean on src and tests (the 7 findings in alembic-generated migrations were already there).
- Also committed: the "no dataset names in code" rule (roadmap Phase 3 section + architecture test), written earlier and left uncommitted.
- Real run (Haiku via OpenRouter + Voyage, tenant `demo`): `datadesk memory search "How do we work out the money we keep after customers return items?" --tenant demo --scope tenant`. The first run returned only 2 of 3 claims: the model guessed knowledge types {definition, business_rule, procedure} and the store used them as a **hard filter**, hiding the approval (an `event`) and the BRL `fact`. 7.12 §5.1 does not list knowledge type as a hard filter, so it is now a hint only (kept in request and trace; ranking use tuned in 1.15); `RETRIEVAL_VERSION` → `retrieval-v2`; regression test `test_a_guessed_knowledge_type_never_hides_the_approval` (failed before the fix). Rerun: all 3 claims plus the source chunk, the definition first, everything labelled discussion (the demo claims are still candidates), two ask-backs, gaps reported.
- 2026-12-15: Voyage billing added; all three live tests pass (`DATADESK_LIVE_LLM=1 DATADESK_LIVE_RETRIEVAL=1`), including `test_live_paraphrase_question` (a question with no shared keywords finds the Net Revenue records; Sales and confidential stay hidden).
- Next: task 1.12 — context assembly. Read 7.11 Part 5 L16945–17235 and 7.12 §9–10 L18941–19173; token-economics primer first.

### Session 5 (cont.) — 2026-12-15 — Task 1.12 (Context assembly) — in progress
- Primer (token economics): tokens; context window (1M on Haiku 5.5 / Opus 5.5; fitting is not the goal); list prices per 1M tokens (Haiku 5.5 $0.10 in / $0.50 out up to 100K-token prompts; Opus 5.5 $4 / $20); worked example (~$0.001 vs ~$0.042 per 8K-token question); prompt caching (prefix match, 512-token minimum, 5-min write 1.25× / 1-hour 2×, reads 0.1× Haiku / 0.05× Opus 5.5): stable content first, per-question evidence last; compression choices (drop, cut, summarise) and why summaries need provenance; counting tokens (provider endpoint vs local estimate: decide at build).
- Read Part A: 7.11 §14–17 L16945–17114, mapped against the 1.10 engine. Gaps noted: authority/freshness are groups and reports, not ranking weights; relationship retrieval is 1.11; exact vector search speed at 100K memories to be measured in 1.15.
- Read Part B: 7.11 §18–20 L17115–17235. Ranking factors vs our engine (authority and provenance are 1.8; permission is a filter even though the table lists it). §19: an overlap filter returns both versions, but the package must say which version applies to which dates. One known_at per request: both views at once is 1.11. §20 build inputs: version number, approved_at and a recognisable source (type + external id) are not on RetrievedItem yet; investigations section empty until Phase 3; IMPORTANT notes written by code from data, kept apart from quoted source text.
- Read Part C: 7.12 §9–10 L18941–19173 (candidate/evidence/package/answer kept apart; the 11-section package; example 8K budget, adaptive; §9.4 priority order, conflicts never dropped, no truncation; summaries lose proposal vs decision; 7 provenance fields; good and bad uses). Schema finding: claim versions have no approved_by/approved_at (only metric versions); claim approvals live in the audit log, verified in 1.8. Package says "approver not recorded".
- Decided (ADR-0003, Context assembly): package split confirmed; token budget = local estimate + margin, checked against OpenRouter's native usage counts (OpenRouter has no counting endpoint); summaries built in full, used only for overflowing discussion/source text, with an authority check.
- Built (step 1 of 6): `shared/token_counting.py` (TokenCounter port, EstimatingCounter 3.5 chars/token + 15% margin, calibration_error); `memory/context_contracts.py` (six sections from status, MANDATORY approved + conflicts, SECTION_ORDER = §9.4 priority, BudgetProfile + BUDGETS per intent 2K/6K/8K, EntityName, PackageEntry, DerivedNote kinds, Omission, ContextPackage with by_section and over_budget). Summary contract moved to step 5.
- Built (step 2): `Usage` gains cached_input_tokens and cost_usd (OpenRouter `prompt_tokens_details.cached_tokens` and `cost`; Anthropic cache reads, no cost). Retrieval carries version_number (claims, metrics), source_type + external_source_id (chunks and evidence links), and `RetrievalResult.entities` (EntityName moved to retrieval_contracts; store `entity_names`, tenant-bound, order kept). `memory search` prints `v1` and `source conversation_message slack-1001`. Tightened a test: the Finance asker's chunk must be doc-f, never doc-s.
- Verified: 151 passed, 3 skipped; real demo search shows versions and source names.
- Built (step 3): `memory/context.py` — `assemble(result, question, counter, profile=None)`: sections by status in §9.4 order (reranker order inside); exact duplicates listed, never for approved/conflicts; fixed parts + all mandatory first, then shares, then leftover pass in priority order; everything left out is an Omission with a note; over_budget only when mandatory content alone exceeds the budget. Code-written notes: over_budget, no_governed_record, unresolved_conflict, applies_only_within (boundary strictly inside the asked period; last day shown, not the exclusive end), approver_not_recorded, dates_not_stated, evidence_withheld, omitted_for_space. `entry_text`: label from status + record words in escaped <text> (cannot close the tag) + evidence line. RetrievalResult gains intent and the asked period (ask passes the intent).
- Verified: 10 assembler tests (one token per character counter); five deliberate breaks each caught. Full suite green.
- Built (step 4): `memory/context_text.py` — FORMAT_GUIDE (`memory-context-v1`, for the system prompt), section headings, `quoted()` (escaped, continuation lines `| `), entry/header/notes text, `compose`, `skeleton`, `render` (notes last). `context.py` keeps the decisions; fills against `skeleton` + entries with separators; `used_tokens` = count of the rendered text.
- Found and fixed while building: (1) the applies_only_within note quoted record words unmarked inside NOTES (an injection path into the part the model is told to follow) — now inside `<text>`; (2) data with line breaks could produce lines that start like our headings — continuation lines now marked `| `; (3) step 3 did not count headings and separators — fixed by skeleton counting and measuring the rendered text.
- Verified: 6 renderer tests (layout, determinism, never over budget across 57 budget sizes with the real counter, hostile strings cannot pose as headings/notes, quotes in notes, guide); three deliberate breaks each caught.
- Built (step 5a–c): `memory/summary_contracts.py` (statements with stance + cited numbers; `check_summary`: citations valid, disagreement cites ≥2, decision/approval words need attribution; `coverage_notes` from citations; `fingerprint` of items + statuses + prompt; MemorySummary with the §10.1 fields). Migration `b8e3f5a7c214` (`memory.memory_summaries`: unique fingerprint per tenant, source_record_ids GIN for purge, required_scopes, max_sensitivity, append-only). `persistence/summary_store.py` (scope, sensitivity and sources computed from the database; another tenant's item refused; `delete_for_source`). `memory/summaries.py` (`SummaryStore` port; `summarize`: reuse by fingerprint, else prompt `summarize-v1` with items in the package's safe text form). The blueprint's bad summary is rejected and sent back; live: Haiku keeps the blueprint's three messages a proposal.
- Built (step 5d): `build_context(result, question, counter, summarizer=None, profile=None)` — assembles, then for evidence and discussion only (`SUMMARIZABLE`), when ≥2 items were left out for space and ≥120 tokens remain, summarises them, marks the omissions `summarized_by`, adds a `summarized_for_space` note, re-measures the rendered text and keeps the summary only if it fits; a model or store failure leaves the package without a summary and is recorded in `summary_errors` (never rendered). `summary_text`: our label (unreviewed, not approved knowledge, reflects N of M, prompt version) and each statement's stance with the model's words in `<text>`. Format guide explains summary labels.
- Test setup mistakes found by the failures, not code bugs: `_room_for` cannot size budgets for mandatory-only packages; with one token per character a summary's heading and note cost ~150 extra tokens; heading checks must be line-based. Three deliberate breaks each caught.
- Built (step 6): `build_provider` (factory split); `shared/token_counting.measure` (sends guide + package with the reply capped at 16 tokens, returns estimate vs the provider's input count and cost); CLI `datadesk memory context QUESTION --tenant T --scope S [--no-summaries] [--measure] [--show-guide]` (model text, then an operator report never sent to a model); `tests/test_context_live.py` (full path with real models; fails on any undercount or >60% overcount).
- Found with the first real measurement: the 3.5 chars/token guess undercounted by 14% despite the 15% margin. Probed: framing 11 tokens, English 2.85, package ~2.5 chars/token. Default ratio now 2.5 → +20% on the same request (safe side). Recorded in ADR-0003.
- Real run (demo tenant, Haiku via OpenRouter): package 722 of 2000 tokens; 1 source excerpt + 3 unreviewed claims; notes "no approved record" and "1 record states no validity dates"; measurement cost $0.000126.
- Verified: full suite green; all live tests pass with DATADESK_LIVE_LLM=1 DATADESK_LIVE_RETRIEVAL=1. Task 1.12 ticked.
- Known gaps carried forward: claim approvals (approver, date) come from the audit log in 1.8; the investigations section stays empty until Phase 3; summary failures are rate-measured only by the 1.15 benchmark; the interpreter runs before the tenant is checked (1.14).
- Next: task 1.15a — evaluation-engineering primer first (benchmark design, ground truth, leakage-safe splits, LLM-as-judge pitfalls, ablations), then 7.14 scenarios L22198–22416 and Lesson 4 §15 L3651–3679.

### Session 6 — 2026-12-15 — Task 1.15a (Scenario set) ✅
- Primer (evaluation engineering): benchmark, ground truth, leakage (data, temporal, prompt), dev/validation/test and why splits are fixed at creation, LLM-as-judge biases (length, position, self-preference, reruns) and code checks first, HELM / AgentBench / τ-bench (pass^k), baselines and ablations.
- Read: 7.14 opening and §1 L22103–22197 (four layers), §2–3 L22198–22415 (multi-session scenario, initial state, events with occurred vs ingested time, checkpoints, final queries, memory state matters as much as the answer), §4 L22416–22524 (claim, relationship, temporal ground truth; several valid forms; source truth vs interpretation vs response), §11 L23228–23327 (split by scenario and family, temporal and prompt leakage, reproducibility), §13 L23428–23530 (registry and package layout; no circular evaluation), §16 Phase 1 L23676–23702; Lesson 4 §15 L3651–3679.
- Built: `datadesk/evaluation/` (`scenarios.py`: scenario-v1 format, load-time checks, visible/hidden split; `registry.py`: record once, refuse changes); `persistence/benchmark_store.py`; migration `c4d9e1f2a6b3` (`eval` schema); CLI `datadesk seed scenarios [--check]`; 22 scenarios + `benchmark.toml` in `data/scenarios/` (84 events, 39 queries, 41 expected claims, all 22 tags); architecture rule: no domain imports evaluation; `.gitignore` keeps `data/scenarios/` tracked.
- Found while building: the format needed acceptable-value lists (7.14 §4.4), clearance, tenants, admission (`no_claims_from`), duplicates, copies, non-conflicts and "absent"; a placeholder `WHERE false` index removed before it ran (the family-in-one-split rule holds by construction); `data/` was wholly gitignored, which would have kept the answer key out of git.
- Verified: full suite green; `datadesk seed scenarios` recorded memory-bench-v1 (12 dev, 4 validation, 6 test); a rerun changed nothing; a one-word edit to auth-001 was refused.
- Open: a human review of the answer key (test split first) before reported numbers are trusted; the key was written by an assistant from the same model family as the system under test.
- Next: task 1.15 — memory benchmark engine: runner (isolated tenant per run, sessions, events, checkpoints), evaluators with their own matching, baselines A–D, pass^k, reports. Read 7.14 §5–9, §12–16 and 7.11 Part 11 L17807–17961 first.

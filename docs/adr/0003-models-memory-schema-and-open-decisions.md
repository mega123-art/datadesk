# ADR-0003: Models, memory schema rules, and the remaining open decisions

- Status: Accepted
- Date: 2026-12-13

## Context
Tasks 1.0–1.3 left decisions open (blueprint L3700–3707, ADR-0002). Task 1.4 needs most of them
settled before the memory schema can be written.

## Decisions

### Models
- **Reranker: Voyage `rerank-3`.** Voyage lists it as recommended, with 200 million free tokens;
  `rerank-2.5` is now an older model with no free tokens. `rerank-3-lite` is the faster fallback.
- **Embeddings: `voyage-4` at 1024 dimensions** (its default). Compared with cosine distance
  (pgvector `<=>`), which is correct whether or not vectors arrive normalised.
- **Language model: Claude Opus 5.5 (`claude-opus-5-5`)** for claim extraction and analysis, with
  structured output (`output_config.format` / `messages.parse`) validated by Pydantic. Behind an
  adapter (task 1.5), so a cheaper model per task (Sonnet 5.5, Haiku 5.5) is a measured choice made
  later with the benchmark, not now. Credentials: `ant auth login`, or `ANTHROPIC_API_KEY` in `.env`.

### Model gateway (task 1.5)
- **OpenRouter is the optional second provider**, for comparing models; Claude direct stays the
  default. Its structured output is requested only for models marked as supporting it, with
  `provider.require_parameters` so a provider cannot silently ignore the schema. Unknown models
  get the cautious defaults: schema described in the instructions, no sampling settings.
- **Server-side refusal fallback on** for Claude Opus 5.5 and Sonnet 5.5
  (`fallbacks: "default"`); the result records the model that actually answered.
- **Every reply passes three checks in our code** (syntax, schema, meaning) whatever the
  provider; failures are sent back up to 3 attempts in total; refusals and truncated replies are
  not retried.
- Contracts avoid free-form maps and schema keywords some strict modes reject; finer rules
  live in the meaning check.
- The port lives in `datadesk.shared.model_gateway` (pydantic is allowed in `shared` for
  contracts); adapters live in `datadesk.llm`, which domains may not import.
- Calls are synchronous for now, like the rest of the code. Revisit when the harness needs
  parallel model calls (task 2.7).

### Ingestion (task 1.6)
- Two model calls per source: classify (stage 2), then extract only if the admission policy
  says the source is worth remembering. Chatter and one-off requests cost one small call.
- Every extracted claim is written as `candidate` + `pending` review. Promotion is task 1.8.
- Source text lives in `memory.source_contents`, separate from its record, so it can be purged.
- Idempotency key: source type + external id + content hash + pipeline version. A succeeded
  run is never repeated; a failed one is retried in place. Claims are written in the same
  transaction that marks the run succeeded. No transaction stays open during model calls.
- Entity matching here is exact only (canonical key, or an approved alias). An unmatched
  mention creates a new entity whose alias awaits review; merging is task 1.7.
- Dates must quote the source words they come from; extraction never returns `confirmed`.
- Runs synchronously from the CLI for now; asynchronous workers and the outbox are task 1.9.

### Retrieval (task 1.10, 7.12)
- **Providers.** Voyage models are reached through MongoDB Atlas (`ai.mongodb.com/v1`): an
  Atlas key works only there, a Voyage key only at `api.voyageai.com`, so the base URL is a
  setting. Development runs the language model through OpenRouter on
  `anthropic/claude-haiku-5.5` (the cheapest Claude with structured output); the model per
  task stays a benchmark decision (task 1.15). A claude.ai subscription does not cover API
  calls.
- **Raw source text is searchable, as chunks** (7.12 §3.1, §4). Schema change, recorded here
  as the roadmap requires: `search_projections` gains `chunk_index`, `chunk_start`,
  `chunk_end` (sources only, immutable) and its one-current index includes the chunk.
  Chunks are about 400 tokens with 50 overlap (ADR-0002). Only sources whose
  `retention_state` is `retained` are searched; a purge must also delete their chunk
  projections, because `searchable_text` is a copy of the content (tasks 1.8, 1.14).
- **Query understanding is one structured model call** (intent, entity names, period with
  quoted evidence, sub-queries ≤ 5, ambiguities). Names become ids in code (exact match now,
  task 1.7 later); an unclear period is asked back, never guessed.
- **Hard filters live inside each search's `WHERE`**, read from the claim, metric and source
  rows, never from the projection copy: tenant, scope, sensitivity, lifecycle (deleted and
  rejected never returned), both clocks, retention. Evidence links are rechecked against the
  cited source's current scope and sensitivity; the stricter wins. Until task 1.14 the caller
  states the access scope; there is no default.
- **Filters before scoring, by construction.** Lexical and semantic search collect the
  allowed projections in a `MATERIALIZED` CTE and score only those, so the planner cannot
  take an index's top results and filter afterwards. Known limit: BM25 word statistics
  (how rare a word is) come from the whole index, all tenants together, so one tenant's text
  slightly shifts another's ranking, never what it can see. Per-tenant statistics would need
  per-tenant indexes: task 1.14 decides.
- **Knowledge type is a hint, not a filter** (7.12 §5.1 does not list it). Found in a live run:
  the interpreter guessed "definitions" and the approval record (an event) disappeared. The
  guessed types stay in the request and trace; their use as a ranking signal is tuned by the
  benchmark (task 1.15). `retrieval-v2`.
- **The metric registry is tenant-wide**: its versions are returned only to an asker with the
  tenant-wide scope.
- **Fusion and grouping.** RRF with k = 60, 50 results per search, 30 reranked (ADR-0002).
  Groups (governed, discussion, history or conflict, source text) come from status fields;
  the reranker orders items within a group and never moves one between groups. A claim with
  no stated dates is labelled so, not presented as valid on the date asked about.
- **Traces** go to `memory.retrieval_traces`: settings, counts, rejection reasons, selected
  ids and reasons, the question's hash; no content. Rejection counts appear only there, never
  in the asker's result, because they reveal that hidden records exist.
- **No retrieval cache yet** (7.12 §12): no measured need. Freshness is reported instead (the
  number of eligible versions with no projection); outbox-driven indexing is task 1.9.
- **`datadesk memory search`** needs `--scope` (repeatable, `tenant` or `type:id`) and takes
  `--max-sensitivity`; with no scope it does not run. The printout keeps every label: group
  headings, statuses, "dates not stated", withheld evidence, gaps, unindexed count, trace id.
  An approver is shown as "not yet verified" until tasks 1.8 / 1.14 check it against roles.
- **Order of checks (known gap).** The interpreter model is called before the tenant is
  looked up, so a mistyped tenant costs one model call before failing. Task 1.14 resolves
  the asker (tenant, principal) before any other work.
- **Provider rate limits.** A Voyage account without a payment method is capped at 3
  requests per minute; indexing plus one question needs about five. No retry logic was
  added: a rate-limited search fails cleanly and is traced as failed. Retries and backoff
  belong to the gateway's fallback rules (task 2.6).

### Context assembly (task 1.12, 7.11 §20, 7.12 §9–10)
- **Who builds what** (confirms "Where things live" below): the memory domain turns an evidence
  set into a memory context package: sections, versions, validity, sources, conflicts,
  omissions, and notes that code derives from the evidence (e.g. "v1 applies only up to
  Sept 30", "approver not recorded"). Task instructions ("cite evidence", "no causal claims")
  belong to the harness (Phase 2). Derived notes are kept apart from quoted source text.
- **Token counting.** OpenRouter has no counting endpoint (checked 2026-12-15); it returns the
  model's native counts only after a call (`usage.prompt_tokens`, cached tokens, cost).
  Budgets are therefore checked with a local estimate plus a safety margin, behind a counter
  interface; every real call records OpenRouter's count next to our estimate, and a live test
  fails if the error exceeds the margin. Probing with a throwaway request per package was
  rejected (doubles calls, cost and latency). An exact counter (Anthropic `count_tokens`) can
  replace the estimate behind the same interface if a direct Anthropic key is added.
  Measured 2026-12-15 (Claude Haiku 5.5 via OpenRouter): chat framing 11 tokens; plain
  English 2.85 characters per token; a rendered package about 2.5. The first guess, 3.5,
  undercounted a real request by 14% even with the margin, so the ratio is now 2.5 (+15%
  margin), which overcounts the same request by 20%. `datadesk memory context --measure`
  shows the comparison for any question; the live test fails on any undercount or an
  overcount above 60%. Re-measure when the model changes.
- **Summaries: built in full, used narrowly.** Stored as derived projections with all seven
  provenance fields (sources, source versions, generated at, summary version, scope,
  coverage, unresolved conflicts), invalid as soon as a source version changes. Used only to
  condense overflowing discussion and source text, never governed definitions, approvals,
  conflicts or validity (7.12 §10.2). A check rejects a summary that claims more authority
  than its sources. As built: the model writes statements (text, stance, cited item
  numbers); decision or approval words need an attribution ("X proposed", "a message
  states"), checked inside the gateway's retry loop; coverage is computed from the
  citations. The word check is a guard, not a proof: a summary is always placed as
  unreviewed, and the benchmark (1.15) measures failures. Stored in
  `memory.memory_summaries` (migration `b8e3f5a7c214`) under a fingerprint of the items,
  their statuses and the prompt version: reused while unchanged, never reused after a
  status change, never edited, deleted when one of its sources is purged.
- **Rendering (`memory-context-v1`).** A fixed, versioned format guide goes in the system
  prompt (identical every request, so it caches); the per-question package goes last.
  Only DataDesk's templates write headings, `[label]` lines and NOTES. Everything else
  (record text, quotes, the question, entity names, ask-backs) is inside `<text>` with
  markup escaped and continuation lines marked `| `, so no line of content can start like
  ours; a note that quotes a record keeps the quote inside `<text>`. The size is measured on
  the rendered text; while filling, entries are counted against a skeleton of every heading.
- **`datadesk memory context`** prints exactly what a model would receive (the package;
  `--show-guide` adds the guide), then an operator report that is never sent: tokens used
  of budget, kept per section, left out (for space, summarised, duplicates), summaries,
  summary errors, unindexed versions, the retrieval trace; `--measure` adds the provider's
  count and cost. `--scope` is required, as for search.
- **Over budget:** fill by the 7.12 §9.4 priority order; conflicts are never dropped; anything
  left out is listed in the package, never silently cut; the end is never truncated.

### Benchmark (task 1.15a, 7.14 §2-4, §11, §13, §16; Lesson 4 §15)
- **Scenarios are data**, in `data/scenarios/` (TOML, read with the standard library),
  one folder per family; `data/*` stays gitignored except `data/scenarios/`, because the
  answer key must be versioned and reviewable.
- **Format `scenario-v1`.** A visible half (initial state, events with occurred and
  ingested times, queries with asker and time) and a hidden half (expected claims,
  relationships, conflicts, checkpoints, each query's temporal perspective and expected
  behaviour, who must not see what, sources that create no memory, duplicates, copies,
  pairs that must not be called conflicting). Ground truth names required meaning:
  subject, kinds, phrases (groups of alternatives), scope, dates, and acceptable status
  lists (7.14 §4.4: a replaced version may be "superseded" or "active" with its validity
  closed). The loader returns the halves as separate objects.
- **Checks at load:** unknown fields refused; ids unique; sessions and recording times
  run forward; nothing recorded before it happened; times carry a zone; actors and askers
  belong where they act; reviews and deletions target earlier sources; every reference
  resolves; no label appears in visible text; no "known at" answer needs an event
  recorded after that date (temporal leakage in the key itself, §11.3).
- **Splits by family**, fixed in `benchmark.toml`. `memory-bench-v1`: dev = metric
  definition change, duplicates and corroboration, approval authority, scope and
  permissions, extraction qualifiers (12 scenarios); validation = entity resolution,
  cross-session recall (4); test = operational rule changes, retraction and deletion,
  customer segment rules (6). Each test family has a related dev family, so the test
  measures whether principles carry over (§11.2).
- **Registry** (`eval` schema, migration `c4d9e1f2a6b3`, `datadesk seed scenarios`): a
  version is recorded once with its manifest hash and each scenario's split, content
  hash, visible half and answer key in separate columns; rows are never edited; the same
  files again change nothing; any difference under the same version is refused with the
  list of differences. Platform data: no tenant column; runs create their own tenants.
- **Boundaries:** no system domain may import `datadesk.evaluation` (architecture test),
  so the system cannot reach an answer key; evaluators (1.15) must use their own matching,
  never the memory code's (§13: no circular evaluation).
- **Known limits.** (1) The answer key was written by an AI assistant from the same model
  family as the system under test, so blind spots may be shared: a human review of the
  key, the test split first, is needed before reported numbers are trusted. (2) Some tags
  have one scenario (deletion, retraction, prompt injection, tenant isolation, duplicates):
  1.14 adds the adversarial split; 1.15 may add scenarios under a new version. (3) Review
  decisions act on sources; turning them into approvals is task 1.8, so pass-1a runs will
  fail approval checks by design until then.

### Memory schema (task 1.4)
- Schemas by owner: `memory` (memory domain), `semantic` (metric registry), `public.tenants` and
  `public.audit_events` (shared).
- **Kinds of memory:** fact, event, definition, business_rule, procedure, preference, finding,
  decision. Hypothesis is an epistemic status, not a kind; a correction is a new version; a
  summary is a projection; entity relationships get their own table in task 1.7.
- **A claim is one line of assertion.** Disagreeing sources are separate claims linked by
  `contradicts`; versions of one claim never overlap in force (exclusion constraint).
- **Three status fields** (7.13 §7). Active may not be pending or rejected in review; any other
  combination rules stay in application code, as the blueprint says (L20651).
- **Append-only, enforced by database triggers.** Content never changes. Statuses, the closing of
  `recorded_period` (once, keeping its start) and governance fields may change, and every change
  is written to `audit_events` with the actor from `SET LOCAL datadesk.actor`.
- **Corrections use three rows** (close the old row; restate the old value with its corrected
  valid end; add the new value).
- **Tenant isolation by composite foreign keys** `(tenant_id, id)`: a link between rows of two
  tenants is impossible, not merely forbidden in code.
- Authority is recorded per version (`authority_kind`, the list from L16597–16610); extraction
  confidence and claim confidence are separate columns. Source authority, corroboration and
  freshness are computed in task 1.8, not stored as one number.
- Search projections hold text, an optional 1024-dimension embedding and its model; BM25 index;
  no approximate vector index yet (ADR-0002).
- The audit log stores ids and statuses only, never content, so private content stays deletable
  (L3448).

### Where things live
- **Context preparation:** the memory domain returns a memory context package (selected memories,
  versions, sources, conflicts). The harness assembles the final model context from it and the
  other inputs (instructions, conversation, schema, live results). This reconciles 10.1 §4.7 and
  Lesson 2.
- **Background work:** no worker process or queue yet. Projection updates go through a
  transactional outbox processed by a CLI command (task 1.9); a long-running worker only if
  measured need appears.

### Decided at the task that reads the material (not guessed now)
- Entity matching library and thresholds: task 1.7 (Lesson 5).
- Conflict-resolution and source-authority policies: task 1.8 (7.13).
- Retention periods and purge workflow: tasks 1.8 and 1.14.
- Benchmark contents and splits: task 1.15a.

## Consequences
- Rules that matter (isolation, history, overlap, audit) hold even if application code is wrong.
- Lifecycle and review are mutable columns; their history lives in `audit_events`, not in
  separate versions.
- Changing the embedding size later needs a migration.

## Revisit if
- The benchmark shows another model or embedding size does better.
- Status history is needed as first-class rows rather than audit events.

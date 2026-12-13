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

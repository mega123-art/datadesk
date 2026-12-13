# Memory schema checklist (task 1.4)

Every requirement from the blueprint ranges listed for task 1.4 in `docs/roadmap.md`, where it is
built, and which test proves it. Tests are in `tests/test_memory_schema.py`.
Migrations: `d2a8f61c4b90` (foundations) and `e5b3c07a9f21` (memory and registry).

## Built in 1.4

| Requirement (blueprint) | Where | Test |
|---|---|---|
| Source records: type, external id, created/captured times, hash, location, creator, sensitivity (L2803–2818, L1997–2011) | `memory.source_records` | `_source` helper; cross-tenant test |
| Source access scope and retention state (L2004–2010, L3551–3557) | `scope_type`, `scope_id`, `retention_state` | — (checks only) |
| Query-result evidence keeps its query and inputs (L2026, L2350) | `source_records.metadata`, `derivations` | — (filled in Phase 3) |
| Source content kept apart from its record, purgeable (L4705–4708) | `memory.source_contents` (task 1.6) | `test_definition_message_becomes_candidate_claims` |
| Extraction activity: model, version, prompt, schema, time, output, validation (L2846–2856) | `memory.ingestion_runs` | `test_ingestion_and_evidence_are_idempotent` |
| Idempotent ingestion key (L3422–3424) | `UNIQUE (tenant_id, idempotency_key)` | same |
| Claim identity vs versions (L2868–2934) | `memory_claims`, `memory_claim_versions` | all claim tests |
| Subject, predicate, value, unit, qualifiers (L1899–1910, L1961–1963) | claim + version columns | — |
| Readable claim text (L16533) | `statement` | correction test |
| Knowledge type list (L2646–2648, L16556–16568) | `knowledge_type` | — (check) |
| Scope: who it applies to (L2650–2652) | `memory_claims.scope_type/scope_id` | — (check) |
| Epistemic / lifecycle / review as three fields (L20558–20659) | three columns | `test_status_rules` |
| Authority per claim (L16597–16610) | `authority_kind` | — (check) |
| Separate confidence fields (L2356–2372, L3243–3260) | `extraction_confidence`, `claim_confidence` | — |
| Valid time and recorded time, half-open ranges (L3062–3145) | `valid_period`, `recorded_period` | `test_correction_keeps_both_timelines` |
| New knowledge never rewrites history (L3173, L2300–2318) | `guard_append_only` triggers | `test_version_content_is_append_only` |
| No false uniqueness; one in-force version per claim per moment (L2322–2335) | exclusion constraint | `test_two_in_force_versions_cannot_overlap` |
| Evidence links with roles, many-to-many (L2958–2993, L2013–2024) | `memory.claim_evidence` | idempotency + cross-tenant tests |
| Relationships with explicit types (L2995–3032, L2143–2155, L16706–16717) | `memory.memory_relations` | self-link check |
| Derivations: method, version, inputs (L2028–2048) | `derivations`, `derivation_inputs` | — (checks only) |
| Search projections: text, embedding, model, version, state (L3034–3058, L2157–2177, L2535–2546) | `memory.search_projections` | `test_search_projection_rules` |
| BM25 + vector on projections (L17502–17511, ADR-0002) | BM25 index; `vector(1024)` | same |
| Entity catalog and aliases (L3498–3517, L2122–2141) | `business_entities`, `entity_aliases` | helper |
| Metric registry fields (L3288–3299, L2054–2068) | `semantic.metrics`, `semantic.metric_versions` | `test_metric_registry_rules` |
| One approved definition per moment (L3264–3309) | exclusion constraint | same |
| Claims reference a metric version (L2070) | `metric_version_id` | — (FK) |
| Tenant on every table, no cross-tenant links (L3553, L2394–2406) | composite foreign keys | `test_links_cannot_cross_tenants` |
| Append-only audit of memory operations (L3440–3446) | `public.audit_events` + triggers | `test_status_changes_are_audited` |
| Audit holds no content, so content stays deletable (L3448) | ids and statuses only | — |
| Deletion as a lifecycle state across layers (L2408–2418) | `lifecycle_status = deleted`, `projection_state`, `retention_state` | — (workflow in 1.8/1.14) |

## Built later (tables or logic), with the task

| Requirement | Task |
|---|---|
| Investigations, steps, findings (L2179–2206, L2467–2496) | Phase 3 (analytics domain) |
| Procedures' extra fields beyond owner/approval/dates (L2442–2465) | 1.8 if the benchmark needs them; today `knowledge_type = procedure` + `owner` + review |
| Summaries with inputs (L2420–2440) | 1.12 |
| Conflict records with resolution status (L3209–3241, L3589) | 1.8 |
| Entity relationships, matching and review (L3512–3519) | 1.7 |
| Source authority, corroboration, freshness scoring (L3249–3256) | 1.8 |
| Admission policy: what deserves memory (L3375–3390) | 1.6 |
| Consolidation cases (L3394–3424) | 1.8 |
| Transactional outbox, projection freshness (L17552–17562) | 1.9 |
| Deletion workflow, five steps (L2408–2418) | 1.8, 1.14 |
| Retrieval returning provenance, freshness, conflicts (L2522–2533) | 1.10 |
| Source chunks and retrieval traces (7.12 §3.1, §14; migration `a7d4e2b91c08`) | 1.10 |

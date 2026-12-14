# DataDesk Learning Roadmap

Source of truth: [ChatGPT-DataDesk Project Blueprint](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) (68,789 lines).
Every task below links to the blueprint lesson and its **exact line range** (`L<start>–<end>`). Open the blueprint and jump to those lines before we build anything.

---

## Working agreement (how we build)

1. **Read first, code second — two layers.** Each phase starts with a **general primer** (what the topic is, the strategies that exist in the field, real systems and their trade-offs), *then* the referenced blueprint lines showing DataDesk's specific design choices. Subtopics get their own mini-primers (see table below). Concepts are explained before any code. Nothing is skipped inside a covered lesson.
2. **No script dumps.** Code is written incrementally, file by file, with every line explained. No throwaway scripts, no notebook junk, no "here's 500 lines, figure it out".
3. **Everything goes through the package.** Schema changes = Alembic migrations. Seed data = typed CLI commands (`datadesk seed ...`). Experiments = eval tests, not loose files.
4. **Each task ships with tests/evals.** Evaluation is cross-cutting from day 1, not bolted on at the end.
5. **Edge-case subsections** inside covered lessons are still *read and summarized*; only their full implementation may be deferred, and it gets a checkbox here so it is never silently dropped.
6. **Memory integrity rule**: the memory/AI core is never simplified for convenience. Claims model, bitemporal versioning, evidence separation, three status dimensions, governance, and isolation are non-negotiable from Phase 1. Any deviation from the blueprint's memory design requires a new ADR **and** benchmark evidence that quality is not harmed.
7. Progress is tracked by the checkboxes in this file.

## Subtopic primers (general explanation at the start of the attached task)

Every task begins with concepts explained in general terms before DataDesk's design. Where a subtopic is a field of its own, we teach a mini-primer first:

| Subtopic primer (general field) | Taught before task |
|---|---|
| Retrieval strategies: BM25/lexical, embeddings & chunking, hybrid search, RRF, rerankers (cross-encoders, ColBERT), real systems (Elasticsearch, Vespa, Qdrant, pgvector) | 1.2 (before the Lesson 3 reading) |
| Consolidation & truth maintenance: belief revision, dedup vs corroboration, conflict handling in knowledge bases | 1.3 (before the Lesson 4 reading) |
| Embeddings: how embedding models work, dimensions, distance metrics, ANN index types (HNSW vs IVFFlat) | 1.4 (the schema fixes vector dimension and index type) |
| Structured output: JSON/schema-constrained generation; short note on provider capability differences | 1.5 |
| Entity resolution & record linkage: blocking, similarity metrics, thresholds, transitive matching, real tools (dedupe, Splink) | 1.7 (entity basics already in the 1.3 reading, L3485–3521) |
| Knowledge graphs: RDF vs property graphs, when a graph DB is/isn't needed | 1.7 |
| Token economics: context windows, pricing, caching, compression trade-offs | 1.12 |
| Prompt injection & AI security, attack side: OWASP LLM Top 10, direct/indirect injection, memory and context poisoning, real attack cases | 1.14 (recap + defense layers at 2.13) |
| Identity & authorization: principals, authN vs authZ, RBAC/ABAC/ReBAC, tenancy, delegation, least privilege, confused deputy | 1.14 (tenant isolation); refreshed at 2.7 and 4.4 |
| Evaluation engineering: benchmark design, ground truth, leakage-safe splits, LLM-as-judge pitfalls, agent benchmarks in the wild (HELM, AgentBench, τ-bench), ablations | 1.15a (before the scenario set is built, because splits are fixed at creation) |
| Durable execution: workflow engines in the wild (Temporal, Restate, DBOS), checkpoint/replay semantics | 2.3 (revisited at 4.7) |
| Model gateway patterns: routing, fallbacks, capability differences across providers | 2.6 |
| SQL parsing & validation: ASTs, SQLGlot, dialect transpilation, policy enforcement | 2.14 (revisited at 3.7) |
| Statistical verification: Simpson's paradox, mix effects, significance basics for analytics | 3.8 |

Short concept notes (taught inside the task, not a full primer):
- **1.4**: metric definitions and grain (what a metric is, why definitions are versioned). The full semantic-layer primer is at 3.0 / 3.5.
- **1.6**: idempotency (idempotency keys, at-least-once vs exactly-once), built fully in 1.9. Also: ingested documents are untrusted data, never instructions (full attack model at 1.14).

Rule: if during any task a concept appears that isn't covered by a primer or the blueprint reading, we stop and explain it generally first. No unexplained machinery.

## Locked decisions

See [ADR-0001](adr/0001-phase-order-and-stack.md). Summary:

- **PostgreSQL + pgvector as the single engine** (memory, metric registry, run state, and the Olist analytical data). DuckDB only later, behind a database-adapter boundary, if a measured need appears. Blueprint's own memory baseline is Postgres + pgvector (L3627).
- **Modular monolith**, `src/` layout, domain modules with inward dependency direction (Lesson 11.1, L68302–68789).
- **Memory-first learning order** (deliberate deviation from 11.1's analytical-core-first suggestion; memory is self-contained and testable).
- **Multi-agent is NOT skipped** — it is Phase 4, exactly as the blueprint recommends (harness first, multi-agent proven by experiments second, L508, L726).

---

## Phase 0 — Project setup

| # | Task | Blueprint reference | Status |
|---|------|--------------------|--------|
| 0.1 | Repo scaffold: `pyproject.toml`, `src/datadesk/` package, docker-compose (postgres+pgvector), Alembic, CLI skeleton, test layout | [Lesson 11.1 — final architecture & first buildable slice](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L68302–68789 (11.2 repo structure not yet written in blueprint — we design it from 11.1 principles) | [x] |
| 0.2 | Load Olist CSVs via `datadesk seed olist` (versioned, idempotent) | L9368 (local Olist development), L7721–7727 (Olist tables) | [x] |
| 0.3 | ADR register started (`docs/adr/`) | L68615–68692 | [x] |

## Phase 1 — Memory + LLM core

| # | Task | Blueprint reference | Status |
|---|------|--------------------|--------|
| 1.0 | **Primer (general)**: What is agent memory? Why LLMs are stateless. Memory types (working / episodic / semantic / procedural). Strategies: context stuffing, summarization/compression, RAG/vector memory, structured claim memory, knowledge graphs, parametric (fine-tuning). Real systems: MemGPT/Letta, Mem0, Zep, generative agents. Trade-offs and where DataDesk sits | Taught from general knowledge; then contrasted with blueprint [7.11 Part 1](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L16239–16467 (incl. Part 2: how memory integrates with the harness; memory is not execution authority) | [x] |
| 1.1 | **Read**: Context engineering — memory vs context, just-in-time context | [Lesson 2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L1085–1479 | [x] |
| 1.2 | **Read**: Retrieval engine — 4 retrieval methods, hybrid pipeline, RRF, reranking | [Lesson 3](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L1512–1869 | [x] |
| 1.3 | **Read**: Persistent memory architecture — claims not paragraphs, 6 components, bitemporal, conflicts, metric registry, episodic/semantic/procedural | [Lesson 4](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L1874–3719 (L1874–2628 is the deep memory-model discussion just before the lesson header: claim structure, versioning, evidence); [10.1 §4.7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L48790–48815 (memory domain boundary) | [x] |
| 1.4 | **Build**: Memory schema migrations — sources, ingestion activities, claims + versions (epistemic / lifecycle / review status dimensions), evidence links, relationships, search projections, **minimal versioned metric registry** (`metrics` + `metric_versions`, so metric claims reference authoritative definitions from day one) | L2759–3062 (data model), L3062–3177 (bitemporal), L3264–3313 (metric registry), L3605–3647 (build order + stack); [7.13 §7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L20558–20659 (status dimensions); [7.11 Part 3](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L16467–16727 (atomic memory model; claim vs evidence vs interpretation; relationships); 7.11 Part 8 L17494–17566 (storage per memory type); 7.11 Part 12 L17961–18067 (memory engine subsystem layout) || [x] |
| 1.5 | **Build**: LLM provider adapter + **structured output contracts** (Pydantic, 3-layer validation) | [10.5 §7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L57600–57707; gateway basics L57245–57363 || [x] |
| 1.6 | **Build**: Ingestion + atomic claim extraction pipeline (capture → classify → extract → normalize) | [Lesson 6 §3](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L4685–4814; [7.11 Part 4](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L16727–16945 (admission policies, extraction) || [x] |
| 1.7 | **Build**: Entity resolution (normalize → blocking → compare → score → thresholds) + knowledge graph as plain Postgres tables | [Lesson 5](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L3771–4505 (graph decision L4304–4340) | [ ] |
| 1.8 | **Build**: Consolidation engine — duplicate/corroboration/update/contradiction/correction/scope cases, lifecycle states, idempotency, **governance: review status, approval/promotion to authoritative, domain-specific source authority, unresolved conflicts as valid memory** | [Lesson 6](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L4541–5538 (approval/trust L5077–5119); deep dive [7.13](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L19656–22074 (evidence assessment L20423–20558, conflicts L20659–20869); [7.11 Part 7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L17288–17494 (evolution, dedup vs corroboration, supersession/retraction, summaries as projections, deletion and invalidation) | [ ] |
| 1.9 | **Build**: Transactional correctness — canonical vs projections, DB transactions, outbox, idempotent ingestion, concurrency | [7.13 §12](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L21171–21369 | [ ] |
| 1.10 | **Build**: Hybrid retrieval engine — query understanding/decomposition, lexical (FTS) + dense (pgvector) + structured retrieval, RRF, evidence-aware rerank (pass 1a reranks on raw evidence links; upgraded after 1.8 to use evidence assessment and corroboration). The relationship channel is built in 1.11, after 1.7 fills entities and relationships | [7.12](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L18202–19626 (decomposition L18279–18365, hard filters vs signals L18601–18686) | [x] |
| 1.11 | **Build**: **Relationship retrieval channel** (added to the 1.10 RRF fusion; moved here from 1.10 because it needs 1.7's entities and relationships) + temporal retrieval (two-dimensional time queries) + **multi-hop retrieval** (bounded traversal, paths as evidence) | [7.12 §6–7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L18686–18881; [Lesson 3 §1D](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L1599–1629 (relational retrieval) | [ ] |
| 1.12 | **Build**: Context assembly — structure, budget allocation, prioritization, summaries as projections with provenance | [7.11 Part 5](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L16945–17235; [7.12 §9–10](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L18941–19173 | [x] |
| 1.13 | **Build**: Retrieval caching + freshness (scope-aware keys, invalidation events) | [7.12 §12](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L19254–19323 | [ ] |
| 1.14 | **Build**: Memory poisoning defense — trust boundary, instructions vs evidence, quarantine, tenant isolation | [7.11 Part 10](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L17705–17807; [7.12 §11](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L19173–19254; [8.5 §11–12](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L34187–34382; [7.11 Part 6](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L17235–17288 (memory scopes, ownership, isolation); [8.1 §14](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L25319–25445 (memory authorization); [8.3 §14](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L29585–29672 (authorization for memory and semantic resources) + Stage 9 L30787–30793 (enforce during memory retrieval). **Also adds the adversarial poisoning split to the 1.15a scenario set** | [ ] |
| 1.15a | **Build**: Scenario set via `datadesk seed scenarios` (moved from 0.2b to follow the evaluation primer): multi-session conversations + documents about the Olist business with planted conflicts, corrections, entity aliases and time-varying facts; versioned answer key (claim / relationship / temporal ground truth); leakage-safe train/dev/test splits fixed at creation. The adversarial poisoning split is added at 1.14, after the attack primer. Feeds 1.7, 1.8, 1.11, 1.14, 1.15 and 4.8 | [7.14](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) scenarios L22198–22416, adversarial L23136–23228 (used at 1.14); [Lesson 4 §15](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L3651–3679 | [x] |
| 1.15 | **Eval**: Memory benchmark engine — multi-session scenarios, claim/relationship/temporal ground truth, formation/consolidation/retrieval/use metrics, baselines A–E (stateless → history → vector-only → structured → governed), ablations, leakage-safe splits, adversarial poisoning cases | [7.14](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L22103–23817 (scenarios L22198–22416, baselines L23328–23428, adversarial L23136–23228); [Lesson 4 §15](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L3651–3679; [7.11 Part 11](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L17807–17961 (measuring memory intelligence, memory failure benchmarks); 7.11 Part 13 L18067–18192 (full memory lifecycle example, used as an end-to-end test) | [ ] |

### Phase 1 build order — two passes, same depth

**Order only, not scope.** Every task above is built in full, at the depth written. No task is cut, shortened or made optional, and the memory integrity rule (working agreement #6) applies to both passes.

- **Pass 1a — working memory, end to end:** 1.0 → 1.1 → 1.2 → 1.3 → 1.4 → 1.5 → 1.6 → 1.10 → 1.12 → 1.15a → 1.15 (v1: baselines A–D). Until 1.15a exists, 1.6 and 1.10 test against small fixtures.
- **Pass 1b — depth, each proven by the benchmark:** 1.7 → 1.8 (then upgrade the 1.10 rerank to evidence assessment) → 1.9 → 1.11 → 1.13 → 1.14. After each task, rerun 1.15 and record its ablation (with vs without the feature). 1.15 is complete only once baseline E (governed) and the adversarial poisoning split run, after 1.8 and 1.14.
- 1.4 keeps the full schema (all claim dimensions, bitemporal, evidence, relationships, metric registry) in 1a. 1b tasks build on that schema; adding tables (e.g. entities in 1.7) is a new migration, and changing existing ones requires an ADR.

## Phase 2 — Harness core (single-agent runtime)

| # | Task | Blueprint reference | Status |
|---|------|--------------------|--------|
| 2.0 | **Primer (general)**: What is an agent harness? Agent loop anatomy (model → tool → observe → repeat). How real harnesses work: Claude Code, OpenAI Agents SDK, LangGraph, smolagents. Framework-controlled vs own-the-loop vs hybrid. Where DataDesk's design sits | Taught from general knowledge; then contrasted with blueprint [Lesson 1](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L37–140 | [ ] |
| 2.1 | **Read**: Harness concepts, conversation vs run, execution loop, run state, adaptive router | [Lesson 1 / Step 1](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L37–1055; [10.5 §1–2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L57101–57245 (harness vs runtime vs model gateway); [10.1 §4.2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L48615–48658 (harness domain boundary) | [ ] |
| 2.2 | **Read + Build**: Control loop, model interaction layer, tool contracts, registry, discovery, invocation lifecycle | [7.10 §1–9](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L13789–14615 (incl. §10–11: the four kinds of harness information, context engineering inside the harness); [10.5 §8–10](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L57707–57989 (tool calling, registry, discovery) | [ ] |
| 2.3 | **Build**: Checkpointing, exactly-once execution, failure recovery, budgets, policy engine, **autonomy boundaries and stop conditions** | [7.10 §12–16](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L14615–15071; 7.10 §30–31 L15795–15886 (where the agent is autonomous, when it must stop); [10.5 §16–17](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L58457–58650 (runtime loop, working vs durable state); [10.4 §12](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L56114–56233 (model calls as workflow steps); [10.10 §13.4](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L67734–67756 (agent resource budgets) | [ ] |
| 2.4 | **Build**: Reflection loop + human-in-the-loop approvals | [7.10 §17–18](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L15071–15202; [10.8 §8](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L63626–63748 (approvals as workflows, bound to a version, an approval as an authorized command) | [ ] |
| 2.5 | **Build**: Tracing (without chain-of-thought dependence), run events, replay | [7.10 §19–20, §29](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L15202–15350, L15716–15797 (incl. §28: a complete simulated run); [9.5 §9–10](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L43791–44010 (tracing one AI investigation, agent trajectory records and metrics) | [ ] |
| 2.6 | **Build**: Model gateway — capability registry, capability matching, per-task model routing, request lifecycle | [10.5 §3–6](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L57245–57600 | [ ] |
| 2.7 | **Build**: Tool executor / action gate — risk classes, approvals bound to actions, side-effect idempotency, bounded results, parallel tool execution | [10.5 §11–15, §18, §22–23](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L57989–58457, L58650–58826 (incl. §19 structured tool outputs), L59039–59328 (incl. §24 a complete model-tool interaction); [8.1 §16](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L25611–25750 (tool authorization) | [ ] |
| 2.8 | **Build**: Provider failure classification, safe fallbacks, usage/cost accounting | [10.5 §20](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L58826–58924 | [ ] |
| 2.9 | **Build**: Prompt architecture — instructions/context/data separation, versioned prompt templates | [10.5 §21](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L58924–59039 | [ ] |
| 2.10 | **Build**: Context assembly pipeline — task context profiles, authority levels, hard filtering, context package, token budgeting, prioritization | [10.6 §3–11](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L59505–60489 (incl. §1–2: context vs conversation history vs memory); [10.6 §19–20](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L61301–61606 (context subsystem, full worked example) | [ ] |
| 2.11 | **Build**: Conversation management — record vs active context, sliding windows, 3-level compression, summary provenance/dependencies, semantic-loss validation, continuity across sessions and interfaces | [10.6 §12–13](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L60489–60758; [10.6 §18](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L61191–61301 (continuity across sessions and interfaces) | [ ] |
| 2.12 | **Build**: Retrieval-aware + evidence-aware context (task-local packages, citation integrity, sufficiency-based stopping) | [10.6 §14–15](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L60758–60951 | [ ] |
| 2.13 | **Build**: Context security — prompt injection defense (direct/indirect), redaction, context caching + provider prompt caching with auth rechecks | [10.6 §16–17](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L60951–61191; [8.5 §1–5](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L33253–33706 (goal hijack, constraints survive replanning); [8.4 Part 5](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L31996–32258 (LLM context as a data-processing boundary, pre-prompt inspection, secrets outside prompts, LLM provider governance); 8.4 §4.3–4.4 L31323–31374 (minimize LLM context and persistent memory), §8.3 L31676–31703 (no secrets in LLM context); [8.1 §23.2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L26262–26292 (testing injection as untrusted input); [10.8 §14.4](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L64220–64237 (frontend and prompt injection) | [ ] |
| 2.14 | **Build**: Tool security core — excessive agency, read/write capability split, argument validation, SQL as execution boundary, egress basics | [8.5 §6–10](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L33708–34185 | [ ] |
| 2.14b | **Build**: Agent Security Gateway — model output as untrusted input to the next system, tool supply-chain and poisoning checks, data-flow / exfiltration policy, external destinations as sensitive resources, the unified secure agent loop, response to a poisoned document, final control set, security package structure, one end-to-end security test | [8.5 §15–16](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L34614–34830; [8.5 §19–23](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L35012–35439; [8.5 §27–31](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L35665–35930 | [ ] |
| 2.15 | **Eval**: Harness tests + trajectory evaluation + LLM-as-judge (with reliability techniques) | [10.5 §25](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L59328–59428; [7.9 §7–8](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L13070–13230; [7.10 §32–33](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L15888–15980; [10.6 §21](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L61606–61709 (evaluating context engineering). **Architecture review**: compare the built harness with 7.10 §34–38 L15978–16209, 10.5 §26–27 L59428–59505 and 10.6 §22–23 L61709–61803, and record an ADR for every gap | [ ] |

## Phase 3 — Analytical core + memory-augmented loop

| # | Task | Blueprint reference | Status |
|---|------|--------------------|--------|
| 3.0 | **Primer (general)**: Text-to-SQL landscape — naive prompting vs schema-linking vs semantic layers vs plan-IR approaches. Why naive text-to-SQL fails (joins, grain, metric ambiguity). Real systems: Vanna, DB-GPT, WrenAI, looker-style semantic layers. Where DataDesk sits | Taught from general knowledge; then contrasted with blueprint [Lesson 7 §1–2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L5580–5632 | [ ] |
| 3.1 | **Read**: Analytical Intelligence Engine pipeline overview | [Lesson 7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L5562–6048 (L5945–6048: under Option C the LLM may still generate SQL; only execution is controlled); [10.1 Steps 4–10](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L49401–49529 (one question traced across the backend) | [ ] |
| 3.2 | **Question Understanding component** (intent, metric, periods, dimensions, ambiguity detection — never silently invent definitions) + adaptive query strategy — 5 routes, capability registry, routing eval | [Lesson 7 §3](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L5634–5693; [7.1](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L6048–6384 | [ ] |
| 3.3 | Investigation engine — task graphs, dynamic replanning, artifacts, budgets, stopping conditions | [7.2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L6404–7059 | [ ] |
| 3.4 | Analytical Plan IR — layered design, task/artifact contracts, validation, versioning | [7.3](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L7067–7643 | [ ] |
| 3.5 | Semantic layer — **expand the Phase-1 metric registry**: grain, derived metrics, dependency graphs, temporal metric intelligence, governance workflows | [7.4](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L7653–8388 | [ ] |
| 3.6 | Schema intelligence — discovery, relationships, cardinality/join fan-out protection, profiling, schema catalog | [7.5](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L8420–9392; [9.3 §13](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L41098–41165 (how the AI analyst uses identity and relationship intelligence) | [ ] |
| 3.7 | SQL generation, AST validation (SQLGlot), repair loops, safe execution, provenance | [7.6](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L9392–10447 | [ ] |
| 3.8 | Result verification + statistical reasoning | [7.7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L10485–11495; [9.4 §11](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L42625–42715 (how data quality should influence the AI analyst) | [ ] |
| 3.9 | Root cause analysis + advanced investigations | [7.8](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L11537–12452 | [ ] |
| 3.10 | **Explanation generation** (findings, limitations, citations, qualified answers) + memory-augmented agent loop — admission/promotion policy, evidence independence (repetition ≠ corroboration), post-investigation memory workflow, correction propagation | [Lesson 7 §9](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L5848–5877; [10.7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L61835–63018 (admission L62071–62158, workflow L62426–62620); [7.11 Part 9](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L17566–17705 (memory-informed planning and tool selection); [9.5 §7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L43580–43642 (memory lineage vs analytical lineage) | [ ] |
| 3.11 | **Eval**: Full evaluation engine — benchmark datasets, ground truth, multi-session tests, per-component metrics, splits/leakage, ablations, regression gates, online eval | [7.9](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L12493–13723 | [ ] |

### Phase 3 coverage check — the 7 pipeline stages (Lesson 7 §2, L5602–5631)

| Stage | Task(s) |
|---|---|
| 1. Question Understanding | 3.2 |
| 2. Context & Semantic Resolution | 3.5, 3.6 (+ Phase 1 retrieval/context) |
| 3. Analytical Planning | 3.3, 3.4 |
| 4. Query Generation & Validation | 3.7 |
| 5. Controlled Execution | 3.7 (+ Phase 2 action gate, budgets) |
| 6. Result Verification | 3.8, 3.9 |
| 7. Explanation & Investigation Memory | 3.10, 3.11 |

### Phase 3 rule — no dataset in the code

DataDesk must work on any database, not just Olist. **Olist knowledge lives only in data** (seed tables, metric registry rows, memories, discovered schema), **never in code or prompts**.
- No table names, column names, joins, metric formulas or example questions from Olist in `src/` or in prompts. The blueprint's Phase 3 examples use Olist tables: copy the idea, never the names.
- Enforced by `tests/test_architecture.py::test_no_dataset_names_in_code` ("olist" may appear only in the seed loader and its CLI command). Extend the forbidden list as Phase 3 adds dataset-specific names.
- Phase 3 is proven on a **second public dataset** with a different shape (e.g. SaaS subscriptions), with no code changes, before it counts as done.
- Open item (needs an ADR, decide at 1.7 or 3.6): `business_entities.entity_type` and the contract's `EntityType` list a marketplace shape (`seller`, `customer`, `product`, `category`). Other businesses need other types; make the list tenant-defined or move the shape into data.

## Phase 4 — Multi-agent + adaptive routing (NOT skipped)

| # | Task | Blueprint reference | Status |
|---|------|--------------------|--------|
| 4.0 | **Primer (general)**: Multi-agent patterns in the field — supervisor/worker, hierarchical, debate, blackboard, swarm/handoffs. Anthropic's multi-agent research system vs single-agent findings. When multi-agent helps vs hurts (cost, coordination, context fragmentation). Where DataDesk's Option C sits | Taught from general knowledge; then contrasted with blueprint [L340–555](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L340–555 | [ ] |
| 4.1 | **Read**: Single vs multi-agent, specialist agents vs specialist tools, which architecture DataDesk uses | [7.10 §21–24](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L15350–15539; [10.1 anti-pattern C](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L50563–50597 (everything becomes an agent) | [ ] |
| 4.2 | **Build**: Four coordination patterns (supervisor/orchestrator delegation etc.), choose per task | [7.10 §25](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L15539–15631 | [ ] |
| 4.3 | **Build**: Parallel agents + shared context isolation (what is shared, what stays private) | [7.10 §26](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L15631–15688 | [ ] |
| 4.4 | **Build**: Agent identity & authority — no permission inheritance by delegation | [7.10 §27](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L15688–15718; [8.1 §4.2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L24227–24247 (agent identity); [8.3 Part 5](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L29672–29799 (authorization follows the investigation DAG) | [ ] |
| 4.5 | **Build**: Agent-to-agent trust — authenticated identities, typed messages, provenance preservation, no credential passing, confused-deputy / authority-laundering prevention, just-in-time delegation | [8.5 Part 4 (§13–14)](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L34384–34614 | [ ] |
| 4.6 | **Build**: Adaptive router — deterministic vs single-agent vs multi-agent per request (Option C, L656–740), budgets bound recursion/task creation | [7.1](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L6048–6384 (revisit as router); [8.5 §18](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L34917–35012 | [ ] |
| 4.7 | **Build**: Durable orchestration for parallel runs (checkpoint/resume, leases, retries). Built **before 4.3**. Every AI-specific part of 10.4 is required here, including §12 long-running AI tasks (L56114–56233) and §16D what the orchestrator decides vs what the LLM suggests (L56611–56628); the remaining platform parts of 10.4 are in 5.14 | [10.4](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L54910–57068 | [ ] |
| 4.8 | **Eval**: Benchmark single-agent vs multi-agent on identical scenarios — cost, latency, answer quality; rogue-agent containment tests | [7.10 §32](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L15888–15946; [7.9 §10 ablations](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L13294–13357; [8.5 §17, §24–26](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L34830–34917, L35441–35665 | [ ] |

**Phase 4 build order:** 4.0 → 4.1 → 4.2 → 4.7 → 4.3 → 4.4 → 4.5 → 4.6 → 4.8. Durable orchestration (4.7) comes before parallel agents (4.3), which need its leases and retries.

## Cross-cutting tracks (run inside every phase)

| Track | Blueprint reference |
|---|---|
| Evaluation engine: datasets, ground truth, LLM-as-judge, trajectory eval, leakage-safe splits, regression gates, online feedback/drift | [7.9](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L12493–13723; [7.14 §15](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L23600–23676 |
| AI security core: injection, poisoning, goal hijack, action gate, untrusted outputs, adversarial benchmarks | [8.5](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L33218–35930 (distributed into Phases 1/2/4 above) |
| Minimal safety always on: read-only SQL, tenant/workspace filter on every query, tool args validated | [11.1 §6 trust boundaries](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L68583–68613 |
| ADRs for every long-lived decision | [11.1 §7–8](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L68615–68692 |

## Phase 5 — Platform completion (the rest of the blueprint, after Phase 4)

These blocks are product/platform engineering rather than AI-engineering core, so they come last — but they are **planned, not abandoned**. Full task breakdown happens when we get there.

**All AI content is in Phases 1–4.** Every AI-specific section inside these lessons is already referenced from a Phase 1–4 task: memory and tool authorization, agent identity, the LLM data boundary, agent observability, HITL approvals and agent budgets (see 1.3, 1.14, 2.3, 2.4, 2.5, 2.7, 2.13, 3.6, 3.8, 3.10, 4.1, 4.4, 4.7). Phase 5 holds only the platform parts.

| # | Task | Blueprint reference | Status |
|---|------|--------------------|--------|
| 5.1 | Security & identity architecture + authentication deep dive | [8.1](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L23858–26519; [8.2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L26590–28183 | [ ] |
| 5.2 | Authorization policy engine deep dive | [8.3](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L28212–30881 | [ ] |
| 5.3 | Data protection, privacy, information lifecycle | [8.4](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L30881–33218 | [ ] |
| 5.4 | Connectors & ingestion architecture | [9.1](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L35963–39199 | [ ] |
| 5.5 | Canonical data models & source-to-business mapping | [9.2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L39240–40081 | [ ] |
| 5.6 | Cross-source identity, relationships, safe integration | [9.3](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L40081–41414 | [ ] |
| 5.7 | Data quality, data contracts, trust scoring | [9.4](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L41414–42961 | [ ] |
| 5.8 | Lineage, observability, impact analysis | [9.5](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L43030–44930 | [ ] |
| 5.9 | Integration governance, change management, reliability | [9.6](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L44998–46709 | [ ] |
| 5.10 | Integration testing, certification, production readiness | [9.7](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L46709–48251 | [ ] |
| 5.11 | Backend domain boundaries deep dive | [10.1](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L48318–50761 | [ ] |
| 5.12 | API architecture, use cases, request lifecycle | [10.2](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L50788–52817 | [ ] |
| 5.13 | Domain models, application services, state management | [10.3](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L52842–54884 | [ ] |
| 5.14 | Durable workflow orchestration — full deep dive (basics already in 4.7) | [10.4](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L54910–57068 | [ ] |
| 5.15 | Frontend, admin console, HITL workflows, Slack UX | [10.8](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L63034–64508 | [ ] |
| 5.16 | Notifications, event-driven architecture, cross-interface coordination | [10.9](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L64526–66473 | [ ] |
| 5.17 | Deployment, environments, production operations | [10.10](../ChatGPT-DataDesk%20Project%20Blueprint-20261204-1750.md) L66501–68302 | [ ] |

## Full coverage check (every lesson accounted for)

Lessons 1–6 → Phases 1–2 (incl. the memory-model discussion L1874–2628) · 7–7.9 → Phase 3 · 7.10 → Phases 2+4 (all §1–38) · 7.11 → Phases 1+3 (all Parts 1–13) · 7.12–7.14 → Phase 1 · 8.5 → Phases 1/2/4 (all §1–31; gateway in 2.14b) · 10.5–10.6 → Phase 2 (all sections) · 10.7 → Phase 3 · 10.4 → Phases 2+4 (AI parts) + 5.14 (platform parts) · 11.1 → Phase 0 · AI sections of 8.1, 8.3, 8.4, 9.3, 9.4, 9.5, 10.1, 10.8, 10.10 → Phases 1–4 · remaining platform parts of 8.1–8.4, 9.x, 10.1–10.3, 10.8–10.10 → **Phase 5**. **All AI content is covered in Phases 1–4. The roadmap spans the entire blueprint — nothing is dropped, only ordered.**

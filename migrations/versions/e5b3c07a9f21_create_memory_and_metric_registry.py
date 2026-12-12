"""create memory and metric registry

The persistent memory core and the minimal versioned metric registry
(blueprint L2759-3062, L3062-3177, L3264-3313, L16467-16727, L20558-20659;
decisions in ADR-0003). Logic that writes these tables arrives in later tasks;
the rules that must never be broken are enforced here, in the database.

Rules enforced:
- every row belongs to a tenant, and links never cross tenants (composite keys);
- claim versions, evidence, relations and derivations are append-only;
- a version's recorded period can only be closed, once;
- two in-force versions of one claim (or approved versions of one metric)
  cannot both cover the same business date and the same recorded moment;
- status values come from fixed lists, and an active version cannot be
  pending or rejected in review.

Revision ID: e5b3c07a9f21
Revises: d2a8f61c4b90
Create Date: 2026-12-13

"""

from collections.abc import Sequence

from alembic import op

revision: str = "e5b3c07a9f21"
down_revision: str | Sequence[str] | None = "d2a8f61c4b90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Shared column fragments. Valid time is in days; recorded time is an instant.
# Both are half-open: [start, end).
VALID_PERIOD = """
        valid_period    daterange NOT NULL DEFAULT '(,)'
                        CHECK (NOT isempty(valid_period))"""
RECORDED_PERIOD = """
        recorded_period tstzrange NOT NULL DEFAULT tstzrange(now(), NULL, '[)')
                        CHECK (NOT isempty(recorded_period)
                               AND NOT lower_inf(recorded_period)
                               AND lower_inc(recorded_period)
                               AND NOT upper_inc(recorded_period))"""
SCOPE_TYPES = "'tenant', 'workspace', 'team', 'user', 'project', 'conversation'"
SENSITIVITY = "'ordinary', 'confidential', 'restricted', 'highly_sensitive'"
LIFECYCLE = "'candidate', 'active', 'superseded', 'retracted', 'rejected', 'deleted'"
REVIEW = "'not_required', 'pending', 'approved', 'rejected', 'disputed'"

STATEMENTS = (
    "CREATE SCHEMA memory",
    "CREATE SCHEMA semantic",
    # ── Component 1: source records (L2789-2833) ──────────────────────────────
    f"""
    CREATE TABLE memory.source_records (
        id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id          uuid NOT NULL REFERENCES public.tenants,
        source_type        text NOT NULL CHECK (source_type IN (
                               'conversation_message', 'document', 'sql_result',
                               'analyst_correction', 'investigation', 'human_confirmation',
                               'data_snapshot', 'external_reference')),
        external_source_id text NOT NULL,
        content_hash       text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{{64}}$'),
        content_location   text,
        metadata           jsonb NOT NULL DEFAULT '{{}}' CHECK (jsonb_typeof(metadata) = 'object'),
        source_created_at  timestamptz,
        captured_at        timestamptz NOT NULL DEFAULT now(),
        created_by         text NOT NULL,
        scope_type         text NOT NULL DEFAULT 'tenant' CHECK (scope_type IN ({SCOPE_TYPES})),
        scope_id           text,
        sensitivity        text NOT NULL DEFAULT 'ordinary' CHECK (sensitivity IN ({SENSITIVITY})),
        retention_state    text NOT NULL DEFAULT 'retained' CHECK (retention_state IN (
                               'retained', 'restricted', 'purge_pending', 'purged')),
        CHECK ((scope_type = 'tenant') = (scope_id IS NULL)),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, source_type, external_source_id, content_hash)
    )
    """,
    # ── Component 2: ingestion and extraction activities (L2834-2862) ─────────
    """
    CREATE TABLE memory.ingestion_runs (
        id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id         uuid NOT NULL REFERENCES public.tenants,
        source_record_id  uuid NOT NULL,
        idempotency_key   text NOT NULL,
        extractor_kind    text NOT NULL CHECK (extractor_kind IN ('llm', 'rule', 'human', 'import')),
        extractor_model   text,
        extractor_version text NOT NULL,
        prompt_version    text,
        schema_version    text NOT NULL,
        status            text NOT NULL DEFAULT 'running'
                          CHECK (status IN ('running', 'succeeded', 'failed')),
        validation_status text NOT NULL DEFAULT 'pending'
                          CHECK (validation_status IN ('pending', 'passed', 'failed')),
        output            jsonb,
        error             text,
        started_at        timestamptz NOT NULL DEFAULT now(),
        completed_at      timestamptz,
        CHECK (extractor_kind <> 'llm' OR (extractor_model IS NOT NULL AND prompt_version IS NOT NULL)),
        CHECK ((status = 'running') = (completed_at IS NULL)),
        FOREIGN KEY (tenant_id, source_record_id) REFERENCES memory.source_records (tenant_id, id),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, idempotency_key)
    )
    """,
    # ── Entity catalog: official names and aliases (L3485-3519) ──────────────
    """
    CREATE TABLE memory.business_entities (
        id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id       uuid NOT NULL REFERENCES public.tenants,
        entity_type     text NOT NULL CHECK (entity_type IN (
                            'metric', 'segment', 'customer', 'product', 'seller', 'category',
                            'team', 'person', 'business_concept', 'data_object')),
        canonical_key   text NOT NULL CHECK (canonical_key ~ '^[a-z0-9][a-z0-9_.:-]*$'),
        canonical_name  text NOT NULL,
        lifecycle_state text NOT NULL DEFAULT 'active'
                        CHECK (lifecycle_state IN ('active', 'merged', 'retired')),
        created_at      timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, entity_type, canonical_key)
    )
    """,
    """
    CREATE TABLE memory.entity_aliases (
        id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id        uuid NOT NULL REFERENCES public.tenants,
        entity_id        uuid NOT NULL,
        alias            text NOT NULL,
        normalized_alias text NOT NULL,
        source_record_id uuid,
        confidence       numeric(4, 3) CHECK (confidence BETWEEN 0 AND 1),
        review_status    text NOT NULL DEFAULT 'pending' CHECK (review_status IN (
                             'not_required', 'pending', 'approved', 'rejected')),
        created_at       timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (tenant_id, entity_id) REFERENCES memory.business_entities (tenant_id, id),
        FOREIGN KEY (tenant_id, source_record_id) REFERENCES memory.source_records (tenant_id, id),
        UNIQUE (tenant_id, entity_id, normalized_alias)
    )
    """,
    # ── Metric registry: the authority for metric definitions (L3264-3311) ───
    """
    CREATE TABLE semantic.metrics (
        id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id      uuid NOT NULL REFERENCES public.tenants,
        metric_key     text NOT NULL CHECK (metric_key ~ '^[a-z][a-z0-9_]*$'),
        canonical_name text NOT NULL,
        description    text NOT NULL,
        owner          text NOT NULL,
        created_at     timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, metric_key)
    )
    """,
    f"""
    CREATE TABLE semantic.metric_versions (
        id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id               uuid NOT NULL REFERENCES public.tenants,
        metric_id               uuid NOT NULL,
        version_number          integer NOT NULL CHECK (version_number > 0),
        description             text NOT NULL,
        calculation             jsonb NOT NULL
                                CHECK (jsonb_typeof(calculation) = 'object' AND calculation ? 'kind'),
        grain                   text NOT NULL,
        dimensions              jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(dimensions) = 'array'),
        filters                 jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(filters) = 'array'),
        unit                    text NOT NULL,
        currency                text CHECK (currency ~ '^[A-Z]{{3}}$'),
        {VALID_PERIOD},
        {RECORDED_PERIOD},
        lifecycle_status        text NOT NULL DEFAULT 'candidate' CHECK (lifecycle_status IN ({LIFECYCLE})),
        review_status           text NOT NULL DEFAULT 'pending' CHECK (review_status IN ({REVIEW})),
        approved_by             text,
        approved_at             timestamptz,
        documentation_source_id uuid,
        created_by              text NOT NULL,
        created_at              timestamptz NOT NULL DEFAULT now(),
        CHECK (review_status <> 'approved' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
        CHECK (lifecycle_status <> 'active' OR review_status = 'approved'),
        FOREIGN KEY (tenant_id, metric_id) REFERENCES semantic.metrics (tenant_id, id),
        FOREIGN KEY (tenant_id, documentation_source_id)
            REFERENCES memory.source_records (tenant_id, id),
        UNIQUE (tenant_id, id),
        UNIQUE (metric_id, version_number),
        EXCLUDE USING gist (metric_id WITH =, valid_period WITH &&, recorded_period WITH &&)
            WHERE (review_status = 'approved' AND lifecycle_status IN ('active', 'superseded'))
    )
    """,
    # ── Component 3: claims (stable identity) and their versions (L2864-2956) ─
    f"""
    CREATE TABLE memory.memory_claims (
        id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id         uuid NOT NULL REFERENCES public.tenants,
        knowledge_type    text NOT NULL CHECK (knowledge_type IN (
                              'fact', 'event', 'definition', 'business_rule', 'procedure',
                              'preference', 'finding', 'decision')),
        subject_entity_id uuid NOT NULL,
        predicate         text NOT NULL CHECK (predicate ~ '^[a-z][a-z0-9_]*$'),
        scope_type        text NOT NULL DEFAULT 'tenant' CHECK (scope_type IN ({SCOPE_TYPES})),
        scope_id          text,
        sensitivity       text NOT NULL DEFAULT 'ordinary' CHECK (sensitivity IN ({SENSITIVITY})),
        owner             text,
        created_by        text NOT NULL,
        created_at        timestamptz NOT NULL DEFAULT now(),
        CHECK ((scope_type = 'tenant') = (scope_id IS NULL)),
        FOREIGN KEY (tenant_id, subject_entity_id) REFERENCES memory.business_entities (tenant_id, id),
        UNIQUE (tenant_id, id)
    )
    """,
    f"""
    CREATE TABLE memory.memory_claim_versions (
        id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id             uuid NOT NULL REFERENCES public.tenants,
        claim_id              uuid NOT NULL,
        version_number        integer NOT NULL CHECK (version_number > 0),
        statement             text NOT NULL,
        object_value          jsonb NOT NULL
                              CHECK (jsonb_typeof(object_value) = 'object' AND object_value ? 'value'),
        unit                  text,
        qualifiers            jsonb NOT NULL DEFAULT '{{}}' CHECK (jsonb_typeof(qualifiers) = 'object'),
        metric_version_id     uuid,
        epistemic_status      text NOT NULL CHECK (epistemic_status IN (
                                  'observed', 'inferred', 'hypothesis', 'confirmed', 'disputed')),
        lifecycle_status      text NOT NULL DEFAULT 'candidate' CHECK (lifecycle_status IN ({LIFECYCLE})),
        review_status         text NOT NULL DEFAULT 'pending' CHECK (review_status IN ({REVIEW})),
        authority_kind        text NOT NULL CHECK (authority_kind IN (
                                  'metric_registry', 'authorized_owner', 'sql_result',
                                  'approved_document', 'user_statement', 'model_inference')),
        extraction_confidence numeric(4, 3) CHECK (extraction_confidence BETWEEN 0 AND 1),
        claim_confidence      numeric(4, 3) CHECK (claim_confidence BETWEEN 0 AND 1),
        {VALID_PERIOD},
        {RECORDED_PERIOD},
        ingestion_run_id      uuid,
        created_by            text NOT NULL,
        created_at            timestamptz NOT NULL DEFAULT now(),
        CHECK (lifecycle_status <> 'active' OR review_status IN ('not_required', 'approved', 'disputed')),
        CHECK (lifecycle_status <> 'rejected' OR review_status IN ('not_required', 'rejected')),
        FOREIGN KEY (tenant_id, claim_id) REFERENCES memory.memory_claims (tenant_id, id),
        FOREIGN KEY (tenant_id, metric_version_id) REFERENCES semantic.metric_versions (tenant_id, id),
        FOREIGN KEY (tenant_id, ingestion_run_id) REFERENCES memory.ingestion_runs (tenant_id, id),
        UNIQUE (tenant_id, id),
        UNIQUE (claim_id, version_number),
        EXCLUDE USING gist (claim_id WITH =, valid_period WITH &&, recorded_period WITH &&)
            WHERE (lifecycle_status IN ('active', 'superseded'))
    )
    """,
    # ── Component 4: evidence links (L2958-2993) ─────────────────────────────
    """
    CREATE TABLE memory.claim_evidence (
        id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id        uuid NOT NULL REFERENCES public.tenants,
        claim_version_id uuid NOT NULL,
        source_record_id uuid NOT NULL,
        evidence_role    text NOT NULL CHECK (evidence_role IN (
                             'supports', 'refutes', 'derived_from', 'contextualizes')),
        locator          text,
        excerpt          text,
        support_strength numeric(4, 3) CHECK (support_strength BETWEEN 0 AND 1),
        created_by       text NOT NULL,
        created_at       timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (tenant_id, claim_version_id)
            REFERENCES memory.memory_claim_versions (tenant_id, id),
        FOREIGN KEY (tenant_id, source_record_id) REFERENCES memory.source_records (tenant_id, id)
    )
    """,
    """
    CREATE UNIQUE INDEX claim_evidence_once_idx ON memory.claim_evidence
        (claim_version_id, source_record_id, evidence_role, coalesce(locator, ''))
    """,
    # ── Component 5: relationships between claim versions (L2995-3032) ───────
    """
    CREATE TABLE memory.memory_relations (
        id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id         uuid NOT NULL REFERENCES public.tenants,
        source_version_id uuid NOT NULL,
        target_version_id uuid NOT NULL,
        relation_type     text NOT NULL CHECK (relation_type IN (
                              'supports', 'contradicts', 'supersedes', 'retracts', 'derived_from',
                              'depends_on', 'contextualizes', 'duplicates', 'related_to',
                              'caused_by', 'references')),
        created_by        text NOT NULL,
        created_at        timestamptz NOT NULL DEFAULT now(),
        CHECK (source_version_id <> target_version_id),
        FOREIGN KEY (tenant_id, source_version_id)
            REFERENCES memory.memory_claim_versions (tenant_id, id),
        FOREIGN KEY (tenant_id, target_version_id)
            REFERENCES memory.memory_claim_versions (tenant_id, id),
        UNIQUE (source_version_id, target_version_id, relation_type)
    )
    """,
    # ── Derivations: how a claim was calculated or inferred (L2028-2048) ─────
    """
    CREATE TABLE memory.derivations (
        id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id         uuid NOT NULL REFERENCES public.tenants,
        output_version_id uuid NOT NULL,
        method_type       text NOT NULL CHECK (method_type IN (
                              'calculation', 'aggregation', 'extraction', 'classification',
                              'inference', 'human_review')),
        method_version    text NOT NULL,
        metric_version_id uuid,
        created_at        timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (tenant_id, output_version_id)
            REFERENCES memory.memory_claim_versions (tenant_id, id),
        FOREIGN KEY (tenant_id, metric_version_id) REFERENCES semantic.metric_versions (tenant_id, id),
        UNIQUE (tenant_id, id),
        UNIQUE (output_version_id)
    )
    """,
    """
    CREATE TABLE memory.derivation_inputs (
        id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id        uuid NOT NULL REFERENCES public.tenants,
        derivation_id    uuid NOT NULL,
        input_version_id uuid,
        input_source_id  uuid,
        role             text NOT NULL,
        CHECK (num_nonnulls(input_version_id, input_source_id) = 1),
        FOREIGN KEY (tenant_id, derivation_id) REFERENCES memory.derivations (tenant_id, id),
        FOREIGN KEY (tenant_id, input_version_id)
            REFERENCES memory.memory_claim_versions (tenant_id, id),
        FOREIGN KEY (tenant_id, input_source_id) REFERENCES memory.source_records (tenant_id, id)
    )
    """,
    # ── Component 6: search projections, copies for finding (L3034-3058) ─────
    """
    CREATE TABLE memory.search_projections (
        id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id               uuid NOT NULL REFERENCES public.tenants,
        claim_version_id        uuid,
        source_record_id        uuid,
        metric_version_id       uuid,
        representation_version  text NOT NULL,
        searchable_text         text NOT NULL,
        embedding               vector(1024),
        embedding_model         text,
        embedding_model_version text,
        projection_state        text NOT NULL DEFAULT 'current'
                                CHECK (projection_state IN ('current', 'stale', 'deleted')),
        created_at              timestamptz NOT NULL DEFAULT now(),
        CHECK (num_nonnulls(claim_version_id, source_record_id, metric_version_id) = 1),
        CHECK ((embedding IS NULL) = (embedding_model IS NULL)),
        FOREIGN KEY (tenant_id, claim_version_id)
            REFERENCES memory.memory_claim_versions (tenant_id, id),
        FOREIGN KEY (tenant_id, source_record_id) REFERENCES memory.source_records (tenant_id, id),
        FOREIGN KEY (tenant_id, metric_version_id) REFERENCES semantic.metric_versions (tenant_id, id)
    )
    """,
    """
    CREATE UNIQUE INDEX search_projections_one_current_idx ON memory.search_projections (
        coalesce(claim_version_id, source_record_id, metric_version_id),
        representation_version, coalesce(embedding_model, ''))
        WHERE projection_state = 'current'
    """,
    # BM25 keyword search (ADR-0002). Vector search stays exact: no ANN index yet.
    """
    CREATE INDEX search_projections_bm25_idx ON memory.search_projections
        USING bm25 (searchable_text) WITH (text_config = 'english')
    """,
    # Lookup indexes for the common access paths.
    "CREATE INDEX memory_claims_subject_idx ON memory.memory_claims (tenant_id, subject_entity_id, predicate)",
    "CREATE INDEX claim_versions_claim_idx ON memory.memory_claim_versions (claim_id)",
    "CREATE INDEX claim_evidence_source_idx ON memory.claim_evidence (source_record_id)",
    "CREATE INDEX memory_relations_target_idx ON memory.memory_relations (target_version_id)",
    "CREATE INDEX metric_versions_metric_idx ON semantic.metric_versions (metric_id)",
)

# (table, columns that may change). An empty tuple means fully append-only.
APPEND_ONLY = (
    (
        "memory.source_records",
        ("content_location", "scope_type", "scope_id", "sensitivity", "retention_state"),
    ),
    ("memory.ingestion_runs", ("status", "validation_status", "output", "error", "completed_at")),
    ("memory.memory_claims", ("scope_type", "scope_id", "sensitivity", "owner")),
    ("memory.memory_claim_versions", ("lifecycle_status", "review_status", "recorded_period")),
    ("memory.claim_evidence", ()),
    ("memory.memory_relations", ()),
    ("memory.derivations", ()),
    ("memory.derivation_inputs", ()),
    (
        "memory.search_projections",
        ("projection_state", "embedding", "embedding_model", "embedding_model_version"),
    ),
    (
        "semantic.metric_versions",
        ("lifecycle_status", "review_status", "approved_by", "approved_at", "recorded_period"),
    ),
)

# (table, columns recorded in public.audit_events on insert and on change).
AUDITED = (
    (
        "memory.memory_claim_versions",
        ("lifecycle_status", "review_status", "epistemic_status", "recorded_period"),
    ),
    (
        "semantic.metric_versions",
        ("lifecycle_status", "review_status", "approved_by", "recorded_period"),
    ),
    ("memory.source_records", ("retention_state", "sensitivity", "scope_type", "scope_id")),
)


def _args(columns: tuple[str, ...]) -> str:
    return ", ".join(f"'{column}'" for column in columns)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)
    for table, columns in APPEND_ONLY:
        name = table.split(".")[1]
        op.execute(
            f"CREATE TRIGGER {name}_append_only BEFORE UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION public.guard_append_only({_args(columns)})"
        )
    for table, columns in AUDITED:
        name = table.split(".")[1]
        op.execute(
            f"CREATE TRIGGER {name}_audit AFTER INSERT OR UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION public.log_audit_event({_args(columns)})"
        )


def downgrade() -> None:
    op.execute("DROP SCHEMA memory CASCADE")
    op.execute("DROP SCHEMA semantic CASCADE")

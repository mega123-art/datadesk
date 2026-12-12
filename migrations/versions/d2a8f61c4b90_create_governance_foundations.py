"""create governance foundations

Tenants, the append-only guard used by every governed table, and the audit
log of changes to governed records (blueprint L3428-3449, L3545-3561).

Revision ID: d2a8f61c4b90
Revises: c93a6f0e2d18
Create Date: 2026-12-13

"""

from collections.abc import Sequence

from alembic import op

revision: str = "d2a8f61c4b90"
down_revision: str | Sequence[str] | None = "c93a6f0e2d18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATEMENTS = (
    # Lets one exclusion constraint compare a uuid (=) and time ranges (&&) together.
    "CREATE EXTENSION IF NOT EXISTS btree_gist",
    """
    CREATE TABLE public.tenants (
        id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        slug       text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]*$'),
        name       text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    # Rejects any UPDATE that changes a column not named in the trigger's arguments.
    # If recorded_period is allowed, it may only be closed, once, keeping its start.
    """
    CREATE FUNCTION public.guard_append_only() RETURNS trigger
    LANGUAGE plpgsql AS $$
    DECLARE
        allowed text[] := coalesce(TG_ARGV, '{}');
    BEGIN
        IF (to_jsonb(NEW) - allowed) IS DISTINCT FROM (to_jsonb(OLD) - allowed) THEN
            RAISE EXCEPTION 'append-only: in %.% only (%) may change',
                TG_TABLE_SCHEMA, TG_TABLE_NAME, array_to_string(allowed, ', ')
                USING ERRCODE = 'check_violation';
        END IF;
        IF 'recorded_period' = ANY (allowed) THEN
            IF NEW.recorded_period IS DISTINCT FROM OLD.recorded_period THEN
                IF NOT upper_inf(OLD.recorded_period)
                   OR upper_inf(NEW.recorded_period)
                   OR lower(NEW.recorded_period) <> lower(OLD.recorded_period) THEN
                    RAISE EXCEPTION
                        'recorded_period can only be closed once, keeping its start'
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;
        END IF;
        RETURN NEW;
    END
    $$
    """,
    # Who did what to a governed record. Ids and statuses only, never content,
    # so deleting private content never requires editing this log.
    """
    CREATE TABLE public.audit_events (
        id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        tenant_id    uuid NOT NULL REFERENCES public.tenants,
        occurred_at  timestamptz NOT NULL DEFAULT now(),
        actor        text NOT NULL,
        event_type   text NOT NULL CHECK (event_type ~ '^[a-z_]+\\.[a-z_]+$'),
        target_table text NOT NULL,
        target_id    uuid NOT NULL,
        details      jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(details) = 'object')
    )
    """,
    "CREATE INDEX audit_events_target_idx ON public.audit_events (target_table, target_id)",
    """
    CREATE TRIGGER audit_events_append_only BEFORE UPDATE ON public.audit_events
    FOR EACH ROW EXECUTE FUNCTION public.guard_append_only()
    """,
    # Writes an audit event for every insert and update. The trigger's arguments
    # name the columns to record. The actor comes from SET LOCAL datadesk.actor.
    """
    CREATE FUNCTION public.log_audit_event() RETURNS trigger
    LANGUAGE plpgsql AS $$
    DECLARE
        fields text[] := coalesce(TG_ARGV, '{}');
        new_row jsonb := to_jsonb(NEW);
        new_values jsonb;
        old_values jsonb;
    BEGIN
        SELECT coalesce(jsonb_object_agg(f, new_row -> f), '{}') INTO new_values
        FROM unnest(fields) AS f;
        IF TG_OP = 'UPDATE' THEN
            SELECT coalesce(jsonb_object_agg(f, to_jsonb(OLD) -> f), '{}') INTO old_values
            FROM unnest(fields) AS f;
            IF old_values = new_values THEN
                RETURN NEW;
            END IF;
        END IF;
        INSERT INTO public.audit_events (tenant_id, actor, event_type, target_table, target_id, details)
        VALUES (
            NEW.tenant_id,
            coalesce(nullif(current_setting('datadesk.actor', true), ''), 'unknown'),
            TG_TABLE_NAME || '.' || lower(TG_OP),
            TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME,
            NEW.id,
            CASE WHEN TG_OP = 'INSERT' THEN new_values
                 ELSE jsonb_build_object('from', old_values, 'to', new_values) END
        );
        RETURN NEW;
    END
    $$
    """,
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE public.audit_events")
    op.execute("DROP FUNCTION public.log_audit_event()")
    op.execute("DROP FUNCTION public.guard_append_only()")
    op.execute("DROP TABLE public.tenants")
    op.execute("DROP EXTENSION IF EXISTS btree_gist")

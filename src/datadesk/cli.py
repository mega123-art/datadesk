"""DataDesk command-line interface.

Entry point declared in pyproject.toml: `datadesk = "datadesk.cli:app"`.
Typed commands only (ADR-0001) — seed data and admin operations live here,
never as loose scripts.
"""

import sys
from datetime import datetime
from pathlib import Path
from typing import Annotated

import psycopg
import typer
from sqlalchemy.exc import SQLAlchemyError

from datadesk import __version__
from datadesk.config import get_settings
from datadesk.db import create_db_engine
from datadesk.llm.factory import build_retrieval_models, build_structured_model
from datadesk.memory.indexing import IndexingError, index_tenant
from datadesk.memory.ingestion import IngestionError, SourceInput, ingest
from datadesk.persistence.index_store import PostgresIndexStore
from datadesk.persistence.memory_store import PostgresMemoryStore, create_tenant
from datadesk.seed import SeedError, load_olist
from datadesk.shared.model_gateway import ModelError
from datadesk.shared.retrieval_models import RetrievalModelError

app = typer.Typer(
    help="DataDesk — governed AI data analyst.",
    no_args_is_help=True,
)


seed_app = typer.Typer(help="Load datasets into the database.", no_args_is_help=True)
app.add_typer(seed_app, name="seed")


@seed_app.command("olist")
def seed_olist(
    data_dir: Annotated[Path, typer.Option(help="Folder holding the Olist CSVs.")] = Path(
        "data/olist"
    ),
) -> None:
    """Load the Olist CSVs; does nothing if these exact files are already loaded."""
    try:
        with create_db_engine().begin() as conn:  # commits on success, else rolls back
            counts = load_olist(conn, data_dir)
    except (SeedError, SQLAlchemyError, psycopg.Error) as error:
        typer.echo(f"Seed failed, nothing was changed: {error}", err=True)
        raise typer.Exit(code=1) from error

    if counts is None:
        typer.echo("Already loaded: files unchanged.")
        return
    for table, rows in counts.items():
        typer.echo(f"{table}: {rows:,} rows")


tenant_app = typer.Typer(help="Manage tenants (isolated customer accounts).", no_args_is_help=True)
app.add_typer(tenant_app, name="tenant")


@tenant_app.command("create")
def tenant_create(slug: str, name: str) -> None:
    """Create a tenant, e.g. `datadesk tenant create olist "Olist"`."""
    try:
        with create_db_engine().begin() as conn:
            tenant_id = create_tenant(conn, slug, name)
    except SQLAlchemyError as error:
        typer.echo(f"Could not create tenant: {error.__cause__ or error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(f"tenant {slug}: {tenant_id}")


memory_app = typer.Typer(help="Business memory.", no_args_is_help=True)
app.add_typer(memory_app, name="memory")


@memory_app.command("ingest")
def memory_ingest(
    tenant: Annotated[str, typer.Option(help="Tenant slug.")],
    external_id: Annotated[str, typer.Option(help="The source's id in its own system.")],
    file: Annotated[Path | None, typer.Argument(help="Text file; omit to read stdin.")] = None,
    source_type: Annotated[str, typer.Option(help="Kind of source.")] = "conversation_message",
    author: Annotated[str | None, typer.Option(help="Who wrote it.")] = None,
    channel: Annotated[str | None, typer.Option(help="Where it was written.")] = None,
    sent_at: Annotated[
        datetime | None, typer.Option(help="When it was written (resolves relative dates).")
    ] = None,
    sensitivity: Annotated[str, typer.Option(help="ordinary, confidential, ...")] = "ordinary",
    actor: Annotated[str, typer.Option(help="Who is capturing it.")] = "cli",
) -> None:
    """Capture one source and extract candidate claims from it (task 1.6)."""
    content = file.read_text() if file else sys.stdin.read()
    if not content.strip():
        typer.echo("Nothing to ingest: the source is empty.", err=True)
        raise typer.Exit(code=1)
    settings = get_settings()
    source = SourceInput(
        tenant=tenant,
        source_type=source_type,
        external_source_id=external_id,  # type: ignore[arg-type]
        content=content,
        created_by=actor,
        author=author,
        channel=channel,
        source_created_at=sent_at,
        sensitivity=sensitivity,  # type: ignore[arg-type]
    )
    try:
        outcome = ingest(
            source,
            build_structured_model(settings),
            PostgresMemoryStore(create_db_engine()),
            settings.model_name,
        )
    except (IngestionError, ModelError, SQLAlchemyError) as error:
        typer.echo(f"Ingestion failed: {error}", err=True)
        raise typer.Exit(code=1) from error

    typer.echo(f"run {outcome.run_id}: {outcome.status}")
    if outcome.admission:
        typer.echo(f"admission: {outcome.admission.reason}")
        if outcome.admission.review_note:
            typer.echo(f"review: {outcome.admission.review_note}")
    for claim in outcome.claims:
        period = f"{claim.valid_from or '…'} to {claim.valid_to or '…'}"
        typer.echo(
            f"- [{claim.epistemic_status}] {claim.subject_name} · {claim.predicate} · "
            f"{claim.value} ({period})"
        )
    if outcome.status == "failed":
        typer.echo(f"error: {outcome.error}", err=True)
        raise typer.Exit(code=1)


@memory_app.command("index")
def memory_index(tenant: Annotated[str, typer.Option(help="Tenant slug.")]) -> None:
    """Build search projections for everything not yet indexed (task 1.10).
    Safe to rerun. Sends the text of claims, definitions and sources to the
    embedding provider."""
    try:
        embedder, _ = build_retrieval_models(get_settings())
        report = index_tenant(tenant, PostgresIndexStore(create_db_engine()), embedder)
    except (IndexingError, RetrievalModelError, SQLAlchemyError) as error:
        typer.echo(f"Indexing failed: {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(
        f"indexed {report.claim_versions} claim versions, {report.metric_versions} metric "
        f"versions, {report.sources} sources ({report.chunks} chunks); "
        f"{report.tokens} embedding tokens"
    )


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"datadesk {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """DataDesk — governed AI data analyst."""

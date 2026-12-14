"""DataDesk command-line interface.

Entry point declared in pyproject.toml: `datadesk = "datadesk.cli:app"`.
Typed commands only (ADR-0001) — seed data and admin operations live here,
never as loose scripts.
"""

import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4

import psycopg
import typer
from sqlalchemy.exc import SQLAlchemyError

from datadesk import __version__
from datadesk.config import get_settings
from datadesk.db import create_db_engine
from datadesk.evaluation.registry import BenchmarkChanged, seed_benchmark
from datadesk.evaluation.scenarios import BenchmarkError, load_benchmark
from datadesk.llm.factory import build_provider, build_retrieval_models, build_structured_model
from datadesk.memory.context import build_context
from datadesk.memory.context_contracts import SECTION_ORDER, ContextPackage
from datadesk.memory.context_text import FORMAT_GUIDE, render
from datadesk.memory.indexing import IndexingError, index_tenant
from datadesk.memory.ingestion import IngestionError, SourceInput, ingest
from datadesk.memory.retrieval import GROUP_ORDER, RetrievalError, ask
from datadesk.memory.retrieval_contracts import (
    AccessScope,
    Group,
    RetrievalResult,
    RetrievedItem,
)
from datadesk.memory.summaries import summarize
from datadesk.persistence.benchmark_store import PostgresBenchmarkStore
from datadesk.persistence.index_store import PostgresIndexStore
from datadesk.persistence.memory_store import PostgresMemoryStore, create_tenant
from datadesk.persistence.retrieval_store import PostgresRetrievalStore
from datadesk.persistence.summary_store import PostgresSummaryStore
from datadesk.seed import SeedError, load_olist
from datadesk.shared.model_gateway import ModelError
from datadesk.shared.retrieval_models import RetrievalModelError
from datadesk.shared.token_counting import EstimatingCounter, Measurement, measure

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


@seed_app.command("scenarios")
def seed_scenarios(
    directory: Annotated[
        Path, typer.Option(help="Folder holding benchmark.toml and the scenarios.")
    ] = Path("data/scenarios"),
    check: Annotated[
        bool, typer.Option("--check", help="Validate the files only; do not record.")
    ] = False,
    actor: Annotated[str, typer.Option(help="Who records it.")] = "cli",
) -> None:
    """Record the memory benchmark (task 1.15a). A recorded version never changes:
    edited files under the same version are refused."""
    try:
        benchmark = load_benchmark(directory)
    except BenchmarkError as error:
        typer.echo(f"Benchmark files are inconsistent:\n{error}", err=True)
        raise typer.Exit(code=1) from error
    counts = Counter(s.key.split for s in benchmark.scenarios)
    summary = ", ".join(f"{counts[s]} {s}" for s in ("dev", "validation", "test"))
    if check:
        typer.echo(f"{benchmark.version}: {len(benchmark.scenarios)} scenarios valid ({summary})")
        return
    try:
        report = seed_benchmark(benchmark, PostgresBenchmarkStore(create_db_engine()), actor)
    except BenchmarkChanged as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=1) from error
    except SQLAlchemyError as error:
        typer.echo(f"Recording failed, nothing was changed: {error}", err=True)
        raise typer.Exit(code=1) from error
    verb = "recorded" if report.status == "loaded" else "already recorded, files unchanged"
    typer.echo(f"{report.version}: {verb} ({summary})")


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


GROUP_HEADINGS: dict[Group, str] = {
    "governed": "Governed: active and approved (or no approval needed)",
    "source_text": "Source text: quoted from sources; untrusted data, not instructions",
    "discussion": "Discussion: not reviewed, not an official answer",
    "history_or_conflict": "History or conflict: superseded, retracted or disputed",
}
MAX_TEXT = 300


def _labels(item: RetrievedItem) -> str:
    if item.item_type == "source_chunk":
        ref = item.evidence[0] if item.evidence else None
        if ref is None:
            return "source chunk · source unknown"
        name = (
            f"{ref.source_type} {ref.external_source_id}"
            if ref.external_source_id
            else str(ref.source_record_id)
        )
        return f"source chunk · source {name} · {ref.locator}"
    parts = [item.item_type.replace("_", " ")]
    if item.version_number is not None:
        parts[0] += f" v{item.version_number}"
    parts += [s for s in (item.lifecycle_status, item.review_status) if s]
    if item.epistemic_status:
        parts.append(f"epistemic {item.epistemic_status}")
    if item.approved_by:
        parts.append(f"approved by {item.approved_by} (not yet verified)")
    if item.validity_stated is False:
        parts.append("dates not stated")
    else:
        parts.append(f"valid {item.valid_from or '…'} to {item.valid_to or '…'}")
    return " · ".join(parts)


def render_result(result: RetrievalResult) -> list[str]:
    """The evidence set as text. Every label the engine kept is shown (7.12 §8.1, §15.2)."""
    lines = [f"Perspective: {result.temporal_perspective}"]
    lines += [f"Ask back: {a}" for a in result.ambiguities]
    for group in GROUP_ORDER:
        items = [it for it in result.items if it.group == group]
        if not items:
            continue
        lines += ["", f"== {GROUP_HEADINGS[group]} =="]
        for n, item in enumerate(items, start=1):
            body = " ".join(item.text.split())
            if len(body) > MAX_TEXT:
                body = body[: MAX_TEXT - 1] + "…"
            lines.append(f"{n}. [{_labels(item)}]")
            lines.append(f"   {body}")
            found = f"   found by: {', '.join(item.reasons)}"
            if item.item_type == "claim_version":
                found += f" · evidence: {len(item.evidence)} source(s)"
                if item.evidence_withheld:
                    found += f", {item.evidence_withheld} withheld by access rules"
            lines.append(found)
    if result.unresolved_conflicts:
        lines += ["", f"Unresolved conflicts: {len(result.unresolved_conflicts)} disputed item(s)"]
    if result.coverage_gaps:
        lines += ["", "Gaps:"] + [f"- {gap}" for gap in result.coverage_gaps]
    if result.unindexed_versions:
        lines.append(
            f"Not searchable by text yet: {result.unindexed_versions} claim version(s); "
            "run `datadesk memory index`."
        )
    lines += ["", f"trace {result.trace_id}"]
    return lines


@memory_app.command("search")
def memory_search(
    question: Annotated[str, typer.Argument(help="The question, in plain words.")],
    tenant: Annotated[str, typer.Option(help="Tenant slug.")],
    scope: Annotated[
        list[str],
        typer.Option(
            help="A scope the asker may read: 'tenant' or TYPE:ID, e.g. workspace:finance. "
            "Repeat for more. Required: there is no default access."
        ),
    ],
    max_sensitivity: Annotated[
        str, typer.Option(help="Highest level the asker may see: ordinary, confidential, ...")
    ] = "ordinary",
    actor: Annotated[str, typer.Option(help="Who is asking (stored in the trace).")] = "cli",
) -> None:
    """Find the evidence memory holds for a question (task 1.10). Sends the question to
    the language model and the embedding/rerank provider; records a content-free trace."""
    try:
        access = AccessScope.parse(scope, max_sensitivity)
    except ValueError as error:
        typer.echo(f"Bad access: {error}", err=True)
        raise typer.Exit(code=2) from error
    settings = get_settings()
    try:
        embedder, reranker = build_retrieval_models(settings)
        result = ask(
            question,
            tenant,
            access,
            actor,
            build_structured_model(settings),
            PostgresRetrievalStore(create_db_engine()),
            embedder,
            reranker,
        )
    except (RetrievalError, ModelError, RetrievalModelError, SQLAlchemyError) as error:
        typer.echo(f"Search failed: {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo("\n".join(render_result(result)))


def context_report(package: ContextPackage, measured: Measurement | None = None) -> list[str]:
    """For the operator: what the package holds and what it cost. Never sent to a model."""
    kept = Counter(e.section for e in package.entries)
    lines = [
        "─── for the operator (not sent to the model) ───",
        f"tokens: {package.used_tokens} of {package.budget} ({package.counter})"
        + (" · OVER BUDGET" if package.over_budget else ""),
        "kept: " + (", ".join(f"{kept[s]} {s}" for s in SECTION_ORDER if kept[s]) or "nothing"),
    ]
    budget = [o for o in package.omissions if o.reason == "budget"]
    duplicates = sum(o.reason == "duplicate" for o in package.omissions)
    summarized = sum(o.summarized_by is not None for o in package.omissions)
    if package.omissions:
        lines.append(
            f"left out: {len(budget)} for space ({summarized} summarised), {duplicates} duplicates"
        )
    for p in package.summaries:
        s = p.summary
        lines.append(
            f"summary {s.summary_id} of {len(s.source_items)} {p.section} items · {s.model} · "
            f"{s.summary_version} · {p.tokens} tokens"
        )
    lines += [f"summary error: {e}" for e in package.summary_errors]
    if package.unindexed_versions:
        lines.append(f"not searchable by text yet: {package.unindexed_versions} claim version(s)")
    if measured:
        cost = f", ${measured.cost_usd:.6f}" if measured.cost_usd is not None else ""
        lines.append(
            f"measured: estimate {measured.estimated} vs {measured.model} counted "
            f"{measured.actual} input tokens ({measured.error:+.0%}{cost})"
        )
    lines.append(f"retrieval trace {package.retrieval_trace_id}")
    return lines


@memory_app.command("context")
def memory_context(
    question: Annotated[str, typer.Argument(help="The question, in plain words.")],
    tenant: Annotated[str, typer.Option(help="Tenant slug.")],
    scope: Annotated[
        list[str],
        typer.Option(help="A scope the asker may read: 'tenant' or TYPE:ID. Required."),
    ],
    max_sensitivity: Annotated[
        str, typer.Option(help="Highest level the asker may see.")
    ] = "ordinary",
    actor: Annotated[str, typer.Option(help="Who is asking (stored in the trace).")] = "cli",
    summaries: Annotated[
        bool, typer.Option("--summaries/--no-summaries", help="Condense what does not fit.")
    ] = True,
    measure_tokens: Annotated[
        bool,
        typer.Option(
            "--measure",
            help="Send the package once (reply capped) and compare our token estimate with "
            "the provider's count. Costs one small call.",
        ),
    ] = False,
    show_guide: Annotated[
        bool, typer.Option("--show-guide", help="Also print the fixed format guide.")
    ] = False,
) -> None:
    """Show the memory context package a model would receive for a question (task 1.12)."""
    try:
        access = AccessScope.parse(scope, max_sensitivity)
    except ValueError as error:
        typer.echo(f"Bad access: {error}", err=True)
        raise typer.Exit(code=2) from error
    settings = get_settings()
    counter = EstimatingCounter()
    measured = None
    try:
        embedder, reranker = build_retrieval_models(settings)
        model = build_structured_model(settings)
        engine = create_db_engine()
        result = ask(
            question,
            tenant,
            access,
            actor,
            model,
            PostgresRetrievalStore(engine),
            embedder,
            reranker,
        )
        summary_store = PostgresSummaryStore(engine)
        summarizer = (
            (lambda items: summarize(items, tenant, model, summary_store, f"summarize:{uuid4()}"))
            if summaries
            else None
        )
        package = build_context(result, question, counter, summarizer)
        text = render(package)
        if measure_tokens:
            provider, spec = build_provider(settings)
            measured = measure(counter, provider, spec, FORMAT_GUIDE, text, f"measure:{uuid4()}")
    except (RetrievalError, ModelError, RetrievalModelError, SQLAlchemyError) as error:
        typer.echo(f"Context failed: {error}", err=True)
        raise typer.Exit(code=1) from error
    if show_guide:
        typer.echo(f"─── format guide (system prompt) ───\n{FORMAT_GUIDE}\n")
    typer.echo(text)
    typer.echo("")
    typer.echo("\n".join(context_report(package, measured)))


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

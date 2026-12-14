"""CLI tests using Typer's in-process test runner.

CliRunner invokes the app inside the test process (no subprocess),
capturing stdout and the exit code — fast, and debuggable with pytest.
"""

from datetime import date
from uuid import uuid4

import pytest
import test_retrieval_engine as engine_tests
import test_retrieval_store as store_tests
from sqlalchemy import Connection
from typer.testing import CliRunner

from datadesk import __version__, cli
from datadesk.cli import GROUP_HEADINGS, app, render_result
from datadesk.llm.adapters.fake_retrieval import FakeReranker
from datadesk.memory.retrieval import GROUP_ORDER
from datadesk.memory.retrieval_contracts import EvidenceRef, RetrievalResult, RetrievedItem

runner = CliRunner()
world = store_tests.world  # Finance and Sales workspaces, statuses, a second tenant


def test_version_flag() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert f"datadesk {__version__}" in result.stdout


def test_bare_command_shows_help() -> None:
    result = runner.invoke(app, [])
    assert result.exit_code != 0
    assert "Usage" in result.stdout


# ── datadesk memory search ──────────────────────────────────────────────────


def test_search_refuses_to_run_without_access() -> None:
    result = runner.invoke(app, ["memory", "search", "q", "--tenant", "acme"])
    assert result.exit_code == 2
    assert "--scope" in result.output


def test_search_rejects_a_bad_scope() -> None:
    result = runner.invoke(
        app, ["memory", "search", "q", "--tenant", "acme", "--scope", "workspace"]
    )
    assert result.exit_code == 2
    assert "Bad access" in result.output


def _item(group: str, **fields: object) -> RetrievedItem:
    base: dict[str, object] = {
        "item_type": "claim_version",
        "item_id": uuid4(),
        "text": "a statement",
        "group": group,
        "lifecycle_status": "active",
        "review_status": "approved",
        "epistemic_status": "observed",
        "authority_kind": "user_statement",
        "approved_by": None,
        "subject_entity_id": None,
        "valid_from": date(2026, 7, 1),
        "valid_to": date(2026, 10, 1),
        "validity_stated": True,
        "reasons": ("lexical rank 1",),
        "fused_score": 0.1,
    }
    return RetrievedItem(**(base | fields))  # type: ignore[arg-type]


def test_every_group_has_a_heading() -> None:
    assert set(GROUP_HEADINGS) == set(GROUP_ORDER)


def test_render_keeps_every_label() -> None:
    source = uuid4()
    result = RetrievalResult(
        trace_id=uuid4(),
        items=(
            _item(
                "governed",
                text="Net Revenue\nexcludes refunds",
                approved_by="controller",
                version_number=2,
            ),
            _item(
                "source_text",
                item_type="source_chunk",
                text="x" * 400,
                lifecycle_status=None,
                review_status=None,
                epistemic_status=None,
                validity_stated=None,
                evidence=(
                    EvidenceRef(source, "contextualizes", "chars:0-400", None, "document", "doc-9"),
                ),
            ),
            _item(
                "discussion",
                lifecycle_status="candidate",
                review_status="pending",
                validity_stated=False,
                valid_from=None,
                valid_to=None,
                evidence_withheld=2,
            ),
        ),
        temporal_perspective="any period, as known now",
        coverage_gaps=("no known entity named 'Gross Margin'; searched by text only",),
        ambiguities=("which year?",),
        unindexed_versions=3,
    )
    out = "\n".join(render_result(result))

    headings = [out.index(GROUP_HEADINGS[g]) for g in ("governed", "source_text", "discussion")]
    assert headings == sorted(headings)  # groups in presentation order
    assert "Net Revenue excludes refunds" in out  # flattened to one line
    assert "approved by controller (not yet verified)" in out
    assert "valid 2026-07-01 to 2026-10-01" in out
    assert "dates not stated" in out
    assert "source document doc-9 · chars:0-400" in out  # a source people can find
    assert "[claim version v2 · active · approved" in out
    assert "x" * 299 + "…" in out and "x" * 300 not in out  # long text is cut
    assert "2 withheld by access rules" in out
    assert "Ask back: which year?" in out
    assert "Gross Margin" in out and "3 claim version(s)" in out
    assert str(result.trace_id) in out
    assert GROUP_HEADINGS["history_or_conflict"] not in out  # empty groups are skipped


def test_search_end_to_end_offline(
    conn: Connection, world: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real command with the offline models, against the rolled-back world."""
    monkeypatch.setattr(cli, "create_db_engine", lambda: conn)
    monkeypatch.setattr(
        cli, "build_retrieval_models", lambda _: (store_tests.EMBEDDER, FakeReranker())
    )
    monkeypatch.setattr(
        cli, "build_structured_model", lambda _: engine_tests._model(engine_tests.INTERPRETATION)
    )
    args = ["memory", "search", engine_tests.QUESTION, "--tenant", "acme"]
    result = runner.invoke(app, [*args, "--scope", "tenant", "--scope", "workspace:finance"])

    assert result.exit_code == 0, result.output
    assert GROUP_HEADINGS["governed"] in result.output
    assert "Net Revenue excludes refunded orders" in result.output  # Finance's claim
    assert "refunded refunded refunded" not in result.output  # Sales' claim is filtered
    assert "Gross Margin" in result.output  # the unresolved entity is reported as a gap


def test_search_reports_an_unknown_tenant(
    conn: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "create_db_engine", lambda: conn)
    monkeypatch.setattr(
        cli, "build_retrieval_models", lambda _: (store_tests.EMBEDDER, FakeReranker())
    )
    monkeypatch.setattr(
        cli, "build_structured_model", lambda _: engine_tests._model(engine_tests.INTERPRETATION)
    )
    # Note: the model is called before the tenant is checked (resolving the asker first
    # is task 1.14), so the question must match the scripted interpretation.
    args = ["memory", "search", engine_tests.QUESTION, "--tenant", "nobody", "--scope", "tenant"]
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert "unknown tenant" in result.output


# ── datadesk memory context ─────────────────────────────────────────────────


def _offline(monkeypatch: pytest.MonkeyPatch, conn: Connection) -> None:
    monkeypatch.setattr(cli, "create_db_engine", lambda: conn)
    monkeypatch.setattr(
        cli, "build_retrieval_models", lambda _: (store_tests.EMBEDDER, FakeReranker())
    )
    monkeypatch.setattr(
        cli, "build_structured_model", lambda _: engine_tests._model(engine_tests.INTERPRETATION)
    )


def test_context_refuses_to_run_without_access() -> None:
    result = runner.invoke(app, ["memory", "context", "q", "--tenant", "acme"])
    assert result.exit_code == 2 and "--scope" in result.output


def test_context_end_to_end_offline(
    conn: Connection, world: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    from datadesk.llm.adapters.fake import FakeProvider
    from datadesk.memory.context_text import FORMAT_GUIDE
    from datadesk.shared.model_gateway import ModelResponse, ModelSpec, Usage

    _offline(monkeypatch, conn)
    provider = FakeProvider(
        [ModelResponse("ok", "fake", "fake-m", Usage(900, 1, 0, 0.0002), "max_tokens")]
    )
    spec = ModelSpec("fake", "fake-m", native_json_schema=True, accepts_temperature=False)
    monkeypatch.setattr(cli, "build_provider", lambda _: (provider, spec))
    args = ["memory", "context", engine_tests.QUESTION, "--tenant", "acme"]
    scopes = ["--scope", "tenant", "--scope", "workspace:finance"]
    result = runner.invoke(app, [*args, *scopes, "--measure", "--show-guide"])

    assert result.exit_code == 0, result.output
    model_text, report = result.output.split("─── for the operator (not sent to the model) ───")
    assert FORMAT_GUIDE in model_text and "QUESTION\n<text>" in model_text
    assert "== APPROVED BUSINESS KNOWLEDGE ==" in model_text
    assert "refunded refunded refunded" not in model_text  # Sales' claim is filtered
    assert "tokens:" not in model_text and "retrieval trace" not in model_text
    assert "of 2000 (estimate:2.5cpt+15%)" in report  # a definition lookup's budget
    assert "fake-m counted 900 input tokens" in report and "$0.000200" in report
    sent = provider.calls[0][1]
    assert sent.system == FORMAT_GUIDE and sent.messages[0].content.startswith("QUESTION")


def test_context_report_names_what_was_left_out_and_why() -> None:
    from datadesk.memory.context_contracts import ContextPackage, Omission, PackageEntry

    package = ContextPackage(
        question="q",
        retrieval_trace_id=uuid4(),
        temporal_perspective="any period, as known now",
        entities=(),
        entries=(PackageEntry("approved", _item("governed"), 10),),
        notes=(),
        omissions=(
            Omission("discussion", uuid4(), "budget", 5, summarized_by=uuid4()),
            Omission("evidence", uuid4(), "budget", 5),
            Omission("discussion", uuid4(), "duplicate", 5),
        ),
        budget=100,
        used_tokens=120,
        counter="estimate",
        summary_errors=("evidence: 2 items not summarised (ModelOutputError)",),
    )
    report = "\n".join(cli.context_report(package))
    assert "tokens: 120 of 100 (estimate) · OVER BUDGET" in report
    assert "kept: 1 approved" in report
    assert "left out: 2 for space (1 summarised), 1 duplicates" in report
    assert "summary error: evidence: 2 items not summarised" in report

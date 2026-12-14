"""Summary contracts (task 1.12; 7.12 §10): the authority check, citations, coverage,
and the fingerprint that retires a summary when a source changes. Pure logic."""

import pytest
from test_cli import _item

from datadesk.memory.summary_contracts import (
    MAX_STATEMENTS,
    SummaryDraft,
    SummaryStatement,
    check_summary,
    coverage_notes,
    fingerprint,
)


def _draft(*statements: tuple[str, str, list[int]]) -> SummaryDraft:
    return SummaryDraft(
        statements=[SummaryStatement(text=t, stance=s, sources=n) for t, s, n in statements]  # type: ignore[arg-type]
    )


def test_the_blueprints_bad_summary_is_rejected() -> None:
    """7.12 §10: a proposal, a request to wait and a guess became 'Finance decided'."""
    bad = _draft(("Finance decided to exclude refunded transactions.", "statement", [1, 2, 3]))
    assert any("never state a decision as fact" in p for p in check_summary(bad, 3))


def test_an_honest_summary_passes() -> None:
    honest = _draft(
        ("The Finance Manager proposed excluding refunded transactions.", "proposal", [1]),
        ("The Finance Controller asked to review the reconciliation first.", "question", [2]),
        ("An analyst thinks this definition is already used.", "opinion", [3]),
        ("No approval is recorded in these messages.", "statement", [1, 2, 3]),
    )
    assert check_summary(honest, 3) == []


@pytest.mark.parametrize(
    "sentence",
    [
        "The definition was approved in June.",
        "It is official policy to exclude refunds.",
        "Finance signed off on v3.",
        "The team agreed to drop freight.",
    ],
)
def test_unattributed_authority_is_rejected(sentence: str) -> None:
    assert check_summary(_draft((sentence, "statement", [1])), 1)


def test_a_reported_decision_says_who_reported_it() -> None:
    reported = _draft(
        ("A finance-channel message states the definition was approved.", "reported_decision", [1])
    )
    assert check_summary(reported, 1) == []


@pytest.mark.parametrize(
    ("draft", "problem"),
    [
        (_draft(("x", "statement", [])), "cite item numbers"),
        (_draft(("x", "statement", [4])), "cite item numbers"),
        (_draft(("x", "statement", [0])), "cite item numbers"),
        (_draft(("x", "disagreement", [1, 1])), "at least two items"),
        (_draft((" ", "statement", [1])), "characters"),
        (_draft(("x" * 301, "statement", [1])), "characters"),
        (_draft(*[("x", "statement", [1])] * (MAX_STATEMENTS + 1)), "statements"),
        (SummaryDraft(statements=[]), "statements"),
    ],
)
def test_structure_rules(draft: SummaryDraft, problem: str) -> None:
    assert any(problem in p for p in check_summary(draft, 3))


def test_coverage_is_computed_from_citations() -> None:
    draft = _draft(("A proposal.", "proposal", [1]), ("They disagree.", "disagreement", [1, 3]))
    assert coverage_notes(draft, 4) == ("items 2, 4 of 4 are not reflected",)
    assert coverage_notes(draft, 3) == ("items 2 of 3 are not reflected",)
    assert coverage_notes(_draft(("A proposal.", "proposal", [1])), 1) == ()


def test_the_fingerprint_changes_when_a_status_or_the_prompt_changes() -> None:
    pending = _item("discussion", lifecycle_status="candidate", review_status="pending")
    approved = _item(
        "governed", item_id=pending.item_id, lifecycle_status="active", review_status="approved"
    )
    other = _item("discussion", lifecycle_status="candidate", review_status="pending")

    base = fingerprint([pending, other], "summarize-v1")
    assert base == fingerprint([other, pending], "summarize-v1")  # order does not matter
    assert base != fingerprint([approved, other], "summarize-v1")  # the claim was approved
    assert base != fingerprint([pending, other], "summarize-v2")  # a new prompt

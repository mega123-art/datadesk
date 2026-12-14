"""Context package contracts (task 1.12): sections, budgets, the package shape."""

from typing import get_args
from uuid import uuid4

import pytest
from test_cli import _item

from datadesk.memory.context_contracts import (
    BUDGETS,
    MANDATORY,
    SECTION_ORDER,
    BudgetProfile,
    ContextPackage,
    PackageEntry,
    section_for,
)
from datadesk.memory.retrieval_contracts import Intent


@pytest.mark.parametrize(
    ("group", "fields", "section"),
    [
        ("governed", {}, "approved"),
        ("source_text", {"item_type": "source_chunk"}, "evidence"),
        ("discussion", {"lifecycle_status": "candidate", "review_status": "pending"}, "discussion"),
        ("history_or_conflict", {"lifecycle_status": "superseded"}, "history"),
        ("history_or_conflict", {"lifecycle_status": "retracted"}, "history"),
        ("history_or_conflict", {"review_status": "disputed"}, "conflicts"),
        ("history_or_conflict", {"epistemic_status": "disputed"}, "conflicts"),
    ],
)
def test_sections_come_from_status(group: str, fields: dict, section: str) -> None:
    assert section_for(_item(group, **fields)) == section


def test_the_answer_and_conflicts_are_never_dropped() -> None:
    assert MANDATORY == {"approved", "conflicts"}
    assert SECTION_ORDER[0] == "approved"  # 7.12 §9.4: governed definitions first


def test_every_question_type_has_a_budget_and_lookups_are_smallest() -> None:
    assert set(BUDGETS) == set(get_args(Intent))
    assert BUDGETS["definition_lookup"].total < BUDGETS["historical_audit"].total


@pytest.mark.parametrize(
    "shares",
    [
        {"approved": 0.5},  # a mandatory section cannot be rationed
        {"evidence": 0.8, "history": 0.4},  # more than the whole budget
        {"evidence": -0.1},
    ],
)
def test_bad_budgets_are_refused(shares: dict) -> None:
    with pytest.raises(ValueError):
        BudgetProfile(1000, shares)


def test_package_groups_entries_and_reports_overflow() -> None:
    approved = PackageEntry("approved", _item("governed"), 900)
    conflict = PackageEntry(
        "conflicts", _item("history_or_conflict", review_status="disputed"), 300
    )
    package = ContextPackage(
        question="q",
        retrieval_trace_id=uuid4(),
        temporal_perspective="any period, as known now",
        entities=(),
        entries=(approved, conflict),
        notes=(),
        omissions=(),
        budget=1000,
        used_tokens=1200,
        counter="estimate",
    )
    assert package.by_section["approved"] == (approved,)
    assert package.by_section["conflicts"] == (conflict,)
    assert package.by_section["evidence"] == ()
    assert package.over_budget  # the mandatory content was kept, and the overflow shows

"""Retrieval contracts (task 1.10): the meaning check on query interpretation,
deny-by-default access, and request validation. Pure logic, no database."""

from datetime import date

import pytest

from datadesk.memory.retrieval_contracts import (
    AccessScope,
    EntityMention,
    QueryInterpretation,
    RetrievalRequest,
    check_query_interpretation,
)

QUESTION = "Which Net Revenue definition should I use for the September 2026 report?"
FINANCE = AccessScope(frozenset({("workspace", "finance")}))


def _interpretation(**changes: object) -> QueryInterpretation:
    base: dict[str, object] = {
        "intent": "definition_lookup",
        "entities": [EntityMention(text="Net Revenue", entity_type="metric")],
        "knowledge_types": ["definition", "decision"],
        "period_start": date(2026, 9, 1),
        "period_end": date(2026, 10, 1),
        "period_evidence": "September 2026",
        "wants_official_only": True,
        "sub_queries": ["Net Revenue definition", "Net Revenue approval decision"],
    }
    return QueryInterpretation.model_validate(base | changes)


def test_well_formed_interpretation_passes() -> None:
    assert check_query_interpretation(_interpretation(), QUESTION) == []


def test_a_period_must_quote_the_question() -> None:
    missing = _interpretation(period_evidence=None)
    invented = _interpretation(period_evidence="Q3 2026")  # not in the question
    assert any("period_evidence" in p for p in check_query_interpretation(missing, QUESTION))
    assert any("period_evidence" in p for p in check_query_interpretation(invented, QUESTION))


def test_period_must_run_forwards() -> None:
    backwards = _interpretation(period_start=date(2026, 10, 1), period_end=date(2026, 9, 1))
    assert any("before" in p for p in check_query_interpretation(backwards, QUESTION))


@pytest.mark.parametrize("count", [0, 6])
def test_sub_queries_are_bounded(count: int) -> None:
    result = _interpretation(sub_queries=[f"search {i}" for i in range(count)])
    assert any("sub_queries" in p for p in check_query_interpretation(result, QUESTION))


def test_as_known_at_only_for_audit_questions() -> None:
    wrong = _interpretation(as_known_at=date(2026, 9, 15))
    right = _interpretation(intent="historical_audit", as_known_at=date(2026, 9, 15))
    assert any("as_known_at" in p for p in check_query_interpretation(wrong, QUESTION))
    assert check_query_interpretation(right, QUESTION) == []


def test_access_has_no_default() -> None:
    with pytest.raises(ValueError, match="no default access"):
        AccessScope(frozenset())


@pytest.mark.parametrize("scope", [("workspace", None), ("tenant", "finance")])
def test_scope_ids_follow_the_schema_rule(scope: tuple) -> None:
    with pytest.raises(ValueError, match="needs an id"):
        AccessScope(frozenset({scope}))


def test_sensitivity_levels_include_everything_up_to_the_maximum() -> None:
    access = AccessScope(frozenset({("tenant", None)}), max_sensitivity="confidential")
    assert access.sensitivity_levels == ("ordinary", "confidential")
    assert FINANCE.sensitivity_levels == ("ordinary",)


def test_access_parses_from_the_stores_spelling() -> None:
    access = AccessScope.parse(["tenant", " workspace:finance "], "confidential")
    assert access.scopes == frozenset({("tenant", None), ("workspace", "finance")})
    assert access.max_sensitivity == "confidential"


@pytest.mark.parametrize(
    ("scopes", "level", "message"),
    [
        ([], "ordinary", "no default access"),
        (["planet:mars"], "ordinary", "unknown scope type"),
        (["workspace"], "ordinary", "needs an id"),  # the schema rule still applies
        (["tenant:acme"], "ordinary", "needs an id"),
        (["tenant"], "secret", "unknown sensitivity"),
    ],
)
def test_parsed_access_is_still_checked(scopes: list[str], level: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        AccessScope.parse(scopes, level)


def test_request_needs_a_search_text() -> None:
    with pytest.raises(ValueError, match="search text"):
        RetrievalRequest(tenant="acme", question=QUESTION, access=FINANCE, searches=("  ",))


def test_request_period_must_run_forwards() -> None:
    with pytest.raises(ValueError, match="before"):
        RetrievalRequest(
            tenant="acme",
            question=QUESTION,
            access=FINANCE,
            searches=("Net Revenue",),
            valid_from=date(2026, 10, 1),
            valid_to=date(2026, 9, 1),
        )

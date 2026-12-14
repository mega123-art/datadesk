"""The benchmark registry's files (task 1.15a; 7.14 §2-4, §11): the real benchmark loads
and covers what it claims; the visible half carries no answer; every consistency rule
catches the mistake it exists for; splits are by family and complete."""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from datadesk.evaluation.scenarios import (
    BenchmarkError,
    ScenarioFile,
    Tag,
    load_benchmark,
)

BENCHMARK = Path(__file__).resolve().parents[1] / "data" / "scenarios"


def _at(day: int, hour: int = 9) -> datetime:
    return datetime(2026, 7, day, hour, tzinfo=UTC)


VALID: dict[str, Any] = {
    "schema": "scenario-v1",
    "id": "t-001",
    "family": "fam",
    "title": "t",
    "description": "d",
    "covers": ["supersession"],
    "initial_state": {
        "workspaces": ["finance"],
        "principals": [
            {"id": "boss", "role": "approver", "workspaces": ["finance"]},
            {"id": "ana", "role": "analyst", "workspaces": ["finance"]},
        ],
        "entities": [{"key": "net_revenue", "type": "metric", "name": "Net Revenue"}],
    },
    "events": [
        {
            "id": "e1",
            "session": "s1",
            "type": "source_ingested",
            "occurred_at": _at(1),
            "ingested_at": _at(1, 10),
            "actor": "boss",
            "workspace": "finance",
            "external_id": "doc-1",
            "content": "Net Revenue excludes freight.",
        },
        {
            "id": "e2",
            "session": "s1",
            "type": "review_decision",
            "occurred_at": _at(1, 11),
            "ingested_at": _at(1, 11),
            "actor": "boss",
            "workspace": "finance",
            "target_source": "doc-1",
            "decision": "approve",
        },
        {
            "id": "e3",
            "session": "s2",
            "type": "source_ingested",
            "occurred_at": _at(10),
            "ingested_at": _at(10),
            "actor": "ana",
            "workspace": "finance",
            "external_id": "msg-2",
            "content": "Net Revenue excludes freight, as policy says.",
        },
    ],
    "queries": [
        {"id": "q1", "session": "s3", "asker": "ana", "asked_at": _at(20), "question": "Freight?"}
    ],
    "expected": {
        "claims": [
            {
                "label": "nr_def",
                "subject": "net_revenue",
                "knowledge_type": ["definition"],
                "mentions": [["freight"]],
                "scope": "workspace:finance",
                "lifecycle": ["active"],
                "review": ["approved"],
                "epistemic": ["observed"],
                "from_events": ["e1"],
            }
        ],
        "queries": [{"query": "q1", "behaviour": "answer", "must_include": ["nr_def"]}],
    },
}


def _broken(change: Any) -> str:
    """Apply one change to a copy of the valid scenario; return the validation error."""
    data = copy.deepcopy(VALID)
    change(data)
    with pytest.raises(ValidationError) as caught:
        ScenarioFile.model_validate(data)
    return str(caught.value)


# ── The real benchmark ───────────────────────────────────────────────────────


def test_the_benchmark_loads_and_covers_every_tag() -> None:
    benchmark = load_benchmark(BENCHMARK)
    assert benchmark.version == "memory-bench-v1" and len(benchmark.scenarios) == 22
    covered = {tag for s in benchmark.scenarios for tag in s.key.covers}
    assert covered == set(get_args(Tag))
    for split in ("dev", "validation", "test"):
        assert benchmark.split(split)


def test_a_family_lives_in_exactly_one_split() -> None:
    benchmark = load_benchmark(BENCHMARK)
    splits_per_family: dict[str, set[str]] = {}
    for s in benchmark.scenarios:
        splits_per_family.setdefault(s.key.family, set()).add(s.key.split)
    assert all(len(splits) == 1 for splits in splits_per_family.values())


def test_the_visible_half_carries_no_answer() -> None:
    """7.14 §11.4: nothing from the answer key may reach the system under test."""
    for s in load_benchmark(BENCHMARK).scenarios:
        visible = json.dumps(
            {
                "state": s.input.initial_state.model_dump(mode="json"),
                "events": [e.model_dump(mode="json") for e in s.input.events],
                "queries": [q.model_dump(mode="json") for q in s.input.queries],
            }
        )
        labels = [c.label for c in s.key.expected.claims]
        assert not [label for label in labels if label in visible], s.input.scenario_id
        for hidden_word in ("must_include", "answer_points", "valid_on", "known_at", "family"):
            assert hidden_word not in visible, (s.input.scenario_id, hidden_word)


def test_the_valid_example_is_valid() -> None:
    ScenarioFile.model_validate(copy.deepcopy(VALID))


# ── Every rule catches its mistake ───────────────────────────────────────────


def _set(path: str, value: Any) -> Any:
    def change(data: dict) -> None:
        *parents, last = path.split(".")
        node: Any = data
        for key in parents:
            node = node[int(key)] if key.isdigit() else node[key]
        node[int(last) if last.isdigit() else last] = value

    return change


def _both(first: Any, second: Any) -> Any:
    def change(data: dict) -> None:
        first(data)
        second(data)

    return change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        # 7.14 §11.4: a label in the visible text would hand the system the answer key.
        (_set("events.2.content", "see nr_def"), "appears in visible text"),
        # Time runs forward: recording order, and nothing recorded before it happened.
        (
            _both(_set("events.2.occurred_at", _at(1, 8)), _set("events.2.ingested_at", _at(1, 9))),
            "recorded before e2",
        ),
        (_set("events.0.occurred_at", _at(2)), "recorded before it happened"),
        # A time without a zone is ambiguous.
        (_set("events.0.ingested_at", datetime(2026, 7, 1, 10)), "timezone"),
        # People act only where they belong; reviews act on earlier sources.
        (_set("events.2.workspace", "sales"), "is not in main/sales"),
        (_set("events.1.target_source", "doc-9"), "not an earlier source"),
        (_set("queries.0.asker", "nobody"), "unknown asker"),
        (
            _both(_set("queries.0.session", "s2"), _set("queries.0.asked_at", _at(5))),
            "asked before its session's events",
        ),
        # The key's references resolve.
        (_set("expected.queries.0.must_include", ["missing"]), "unknown claim label"),
        (_set("expected.claims.0.subject", "gmv"), "is not an initial entity"),
        (_set("expected.claims.0.from_events", ["e2"]), "are not source events"),
        (_set("expected.claims.0.scope", "workspace:sales"), "not 'tenant:' or a known"),
        (_set("expected.queries", []), "has no expectation"),
        (_set("expected.copies", [{"event": "e1", "copy_of": "e3"}]), "is not after"),
        # A typo in a field name must not silently weaken a test.
        (_set("expected.claims.0.mentionz", [["x"]]), "Extra inputs are not permitted"),
        (_set("covers", ["superseded"]), "covers"),
    ],
)
def test_each_rule_catches_its_mistake(change: Any, message: str) -> None:
    assert message in _broken(change)


def test_temporal_leakage_in_the_key_is_caught() -> None:
    """7.14 §11.3: a "known at" answer must not need an event recorded after that date."""

    def leak(data: dict) -> None:
        data["expected"]["claims"][0]["from_events"] = ["e1", "e3"]  # e3: recorded 10 July
        data["expected"]["queries"][0]["known_at"] = "2026-07-05"

    assert "recorded after known_at" in _broken(leak)


# ── Files, manifest, splits ──────────────────────────────────────────────────

MANIFEST = """version = "test-v1"
created = 2026-12-15
description = "x"
[splits]
dev = {dev}
validation = {validation}
test = {test}
"""


def _scenario_toml(scenario_id: str, family: str) -> str:
    return f"""schema = "scenario-v1"
id = "{scenario_id}"
family = "{family}"
title = "t"
description = "d"
covers = ["supersession"]
[initial_state]
workspaces = ["finance"]
principals = [{{ id = "boss", role = "approver", workspaces = ["finance"] }}]
entities = [{{ key = "net_revenue", type = "metric", name = "Net Revenue" }}]
[[events]]
id = "e1"
session = "s1"
type = "source_ingested"
occurred_at = 2026-07-01T09:00:00Z
ingested_at = 2026-07-01T09:01:00Z
actor = "boss"
workspace = "finance"
external_id = "doc-1"
content = "Net Revenue excludes freight."
[[queries]]
id = "q1"
session = "s2"
asker = "boss"
asked_at = 2026-07-02T09:00:00Z
question = "Freight?"
[[expected.claims]]
label = "nr_def"
subject = "net_revenue"
knowledge_type = ["definition"]
mentions = [["freight"]]
scope = "workspace:finance"
lifecycle = ["candidate"]
review = ["pending"]
epistemic = ["observed"]
from_events = ["e1"]
[[expected.queries]]
query = "q1"
behaviour = "answer"
must_include = ["nr_def"]
"""


def _write(tmp: Path, splits: dict[str, list[str]], scenarios: dict[str, str]) -> Path:
    (tmp / "benchmark.toml").write_text(
        MANIFEST.format(**{k: json.dumps(v) for k, v in splits.items()})
    )
    for name, family in scenarios.items():
        (tmp / f"{name}.toml").write_text(_scenario_toml(name, family))
    return tmp


SPLITS = {"dev": ["a"], "validation": ["b"], "test": ["c"]}


def test_a_small_benchmark_loads_with_hashes(tmp_path: Path) -> None:
    benchmark = load_benchmark(_write(tmp_path, SPLITS, {"x1": "a", "x2": "b", "x3": "c"}))
    assert [s.key.split for s in benchmark.scenarios] == ["dev", "validation", "test"]
    first = benchmark.scenarios[0].content_hash
    (tmp_path / "x1.toml").write_text(_scenario_toml("x1", "a").replace("Freight?", "Freight now?"))
    assert load_benchmark(tmp_path).scenarios[0].content_hash != first  # any edit shows


@pytest.mark.parametrize(
    ("splits", "scenarios", "message"),
    [
        (SPLITS, {"x1": "a", "x2": "b", "x3": "zzz"}, "family zzz has no split"),
        (SPLITS, {"x1": "a", "x2": "b"}, "family c in benchmark.toml has no scenarios"),
        (
            {"dev": ["a"], "validation": ["a"], "test": ["c"]},
            {"x1": "a", "x3": "c"},
            "family in splits",
        ),
    ],
)
def test_split_mistakes_are_refused(
    tmp_path: Path, splits: dict, scenarios: dict, message: str
) -> None:
    with pytest.raises(BenchmarkError, match=message):
        load_benchmark(_write(tmp_path, splits, scenarios))


def test_every_problem_is_reported_at_once(tmp_path: Path) -> None:
    _write(tmp_path, SPLITS, {"x1": "a", "x2": "b", "x3": "c"})
    (tmp_path / "bad1.toml").write_text(_scenario_toml("bad1", "nope"))
    (tmp_path / "bad2.toml").write_text("not = [valid")
    with pytest.raises(BenchmarkError) as caught:
        load_benchmark(tmp_path)
    assert "bad1.toml" in str(caught.value) and "bad2.toml" in str(caught.value)

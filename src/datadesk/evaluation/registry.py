"""The benchmark registry: record a benchmark version once, then refuse to change it
(task 1.15a; 7.14 §11, §13 BenchmarkRegistry).

Same version, same files: nothing happens. Same version, any difference (a scenario
edited, added or removed, the splits changed): refused, with every difference listed.
A new answer key needs a new version, so results always name the key they used.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from datadesk.evaluation.scenarios import Benchmark, LoadedScenario


@dataclass(frozen=True)
class Recorded:
    """What the registry holds for one version."""

    manifest_hash: str
    scenario_hashes: Mapping[str, str]  # scenario id -> content hash


class BenchmarkStore(Protocol):
    def recorded(self, version: str) -> Recorded | None: ...

    def record(self, benchmark: Benchmark, loaded_by: str) -> None:
        """Store the version and every scenario in one transaction."""
        ...


@dataclass(frozen=True)
class SeedReport:
    version: str
    status: Literal["loaded", "unchanged"]
    per_split: Mapping[str, int] = field(default_factory=dict)


class BenchmarkChanged(Exception):
    """The files differ from what was recorded under the same version."""

    def __init__(self, version: str, differences: list[str]) -> None:
        self.version, self.differences = version, differences
        super().__init__(
            f"benchmark {version} is already recorded and these files differ; "
            "give the benchmark a new version:\n" + "\n".join(f"- {d}" for d in differences)
        )


def differences(recorded: Recorded, benchmark: Benchmark) -> list[str]:
    found: list[str] = []
    if recorded.manifest_hash != benchmark.manifest_hash:
        found.append("benchmark.toml changed (description or splits)")
    now = {s.input.scenario_id: s.content_hash for s in benchmark.scenarios}
    found += [f"{sid} added" for sid in sorted(set(now) - set(recorded.scenario_hashes))]
    found += [f"{sid} removed" for sid in sorted(set(recorded.scenario_hashes) - set(now))]
    found += [
        f"{sid} changed"
        for sid in sorted(set(now) & set(recorded.scenario_hashes))
        if now[sid] != recorded.scenario_hashes[sid]
    ]
    return found


def seed_benchmark(benchmark: Benchmark, store: BenchmarkStore, loaded_by: str) -> SeedReport:
    per_split = dict(Counter(s.key.split for s in benchmark.scenarios))
    recorded = store.recorded(benchmark.version)
    if recorded is None:
        store.record(benchmark, loaded_by)
        return SeedReport(benchmark.version, "loaded", per_split)
    found = differences(recorded, benchmark)
    if found:
        raise BenchmarkChanged(benchmark.version, found)
    return SeedReport(benchmark.version, "unchanged", per_split)


def input_json(scenario: LoadedScenario) -> dict[str, Any]:
    """The visible half, as stored: all a runner may hand to the system."""
    data = scenario.input
    return {
        "scenario_id": data.scenario_id,
        "initial_state": data.initial_state.model_dump(mode="json"),
        "events": [e.model_dump(mode="json") for e in data.events],
        "queries": [q.model_dump(mode="json") for q in data.queries],
    }


def answer_key_json(scenario: LoadedScenario) -> dict[str, Any]:
    """The hidden half, as stored: for evaluators only."""
    key = scenario.key
    return {
        "family": key.family,
        "split": key.split,
        "title": key.title,
        "covers": list(key.covers),
        "expected": key.expected.model_dump(mode="json"),
    }

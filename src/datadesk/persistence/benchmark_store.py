"""Postgres implementation of the benchmark registry port (`BenchmarkStore`, task 1.15a)."""

import json
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, text

from datadesk.evaluation.registry import Recorded, answer_key_json, input_json
from datadesk.evaluation.scenarios import Benchmark


class PostgresBenchmarkStore:
    def __init__(self, bind: Engine | Connection) -> None:
        self._bind = bind

    @contextmanager
    def _unit(self) -> Iterator[Connection]:
        """One transaction. Given a connection (tests), a savepoint inside it."""
        if isinstance(self._bind, Engine):
            with self._bind.begin() as conn:
                yield conn
        else:
            with self._bind.begin_nested():
                yield self._bind

    def recorded(self, version: str) -> Recorded | None:
        with self._unit() as conn:
            manifest_hash = conn.execute(
                text("SELECT manifest_hash FROM eval.benchmark_versions WHERE version = :v"),
                {"v": version},
            ).scalar_one_or_none()
            if manifest_hash is None:
                return None
            rows = conn.execute(
                text(
                    "SELECT scenario_id, content_hash FROM eval.benchmark_scenarios "
                    "WHERE benchmark_version = :v"
                ),
                {"v": version},
            ).all()
        return Recorded(manifest_hash, {r.scenario_id: r.content_hash for r in rows})

    def record(self, benchmark: Benchmark, loaded_by: str) -> None:
        with self._unit() as conn:
            conn.execute(
                text(
                    "INSERT INTO eval.benchmark_versions (version, manifest_hash, splits, "
                    "scenario_count, loaded_by) VALUES (:v, :h, CAST(:splits AS jsonb), :n, :by)"
                ),
                {
                    "v": benchmark.version,
                    "h": benchmark.manifest_hash,
                    "splits": json.dumps(dict(benchmark.manifest.splits)),
                    "n": len(benchmark.scenarios),
                    "by": loaded_by,
                },
            )
            for s in benchmark.scenarios:
                conn.execute(
                    text(
                        "INSERT INTO eval.benchmark_scenarios (benchmark_version, scenario_id, "
                        "family, split, content_hash, path, input, answer_key) VALUES (:v, :id, "
                        ":family, :split, :hash, :path, CAST(:input AS jsonb), "
                        "CAST(:key AS jsonb))"
                    ),
                    {
                        "v": benchmark.version,
                        "id": s.input.scenario_id,
                        "family": s.key.family,
                        "split": s.key.split,
                        "hash": s.content_hash,
                        "path": s.path,
                        "input": json.dumps(input_json(s)),
                        "key": json.dumps(answer_key_json(s)),
                    },
                )

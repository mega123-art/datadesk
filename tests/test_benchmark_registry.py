"""Recording the benchmark (task 1.15a; 7.14 §11, §13): recorded once, never changed
under the same version, halves stored apart, rows never edited. Rolled back."""

from pathlib import Path

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError
from test_scenarios import BENCHMARK, SPLITS, _scenario_toml, _write
from typer.testing import CliRunner

from datadesk.cli import app
from datadesk.evaluation.registry import BenchmarkChanged, seed_benchmark
from datadesk.evaluation.scenarios import load_benchmark
from datadesk.persistence.benchmark_store import PostgresBenchmarkStore

FILES = {"x1": "a", "x2": "b", "x3": "c"}


def test_a_new_version_is_recorded_with_its_halves_apart(conn: Connection, tmp_path: Path) -> None:
    report = seed_benchmark(
        load_benchmark(_write(tmp_path, SPLITS, FILES)), PostgresBenchmarkStore(conn), "t"
    )
    assert report.status == "loaded" and report.per_split == {"dev": 1, "validation": 1, "test": 1}
    rows = conn.execute(
        text(
            "SELECT scenario_id, split, input, answer_key FROM eval.benchmark_scenarios "
            "WHERE benchmark_version = 'test-v1' ORDER BY scenario_id"
        )
    ).all()
    assert [(r.scenario_id, r.split) for r in rows] == [
        ("x1", "dev"),
        ("x2", "validation"),
        ("x3", "test"),
    ]
    assert "expected" not in rows[0].input and "nr_def" not in str(rows[0].input)
    assert rows[0].answer_key["expected"]["claims"][0]["label"] == "nr_def"


def test_the_same_files_change_nothing(conn: Connection, tmp_path: Path) -> None:
    store = PostgresBenchmarkStore(conn)
    seed_benchmark(load_benchmark(_write(tmp_path, SPLITS, FILES)), store, "t")
    again = seed_benchmark(load_benchmark(tmp_path), store, "t")
    assert again.status == "unchanged"


def test_any_change_under_the_same_version_is_refused(conn: Connection, tmp_path: Path) -> None:
    store = PostgresBenchmarkStore(conn)
    seed_benchmark(load_benchmark(_write(tmp_path, SPLITS, FILES)), store, "t")

    (tmp_path / "x1.toml").write_text(_scenario_toml("x1", "a").replace("Freight?", "Freight now?"))
    (tmp_path / "x4.toml").write_text(_scenario_toml("x4", "a"))
    (tmp_path / "x2.toml").unlink()
    (tmp_path / "x5.toml").write_text(_scenario_toml("x5", "b"))  # keep family b populated
    with pytest.raises(BenchmarkChanged) as caught:
        seed_benchmark(load_benchmark(tmp_path), store, "t")
    assert caught.value.differences == ["x4 added", "x5 added", "x2 removed", "x1 changed"]
    assert "new version" in str(caught.value)


def test_a_changed_split_is_refused(conn: Connection, tmp_path: Path) -> None:
    store = PostgresBenchmarkStore(conn)
    seed_benchmark(load_benchmark(_write(tmp_path, SPLITS, FILES)), store, "t")
    moved = {"dev": ["a", "b"], "validation": ["c"], "test": []}
    _write(tmp_path, moved, {})
    with pytest.raises(BenchmarkChanged, match=r"benchmark.toml changed"):
        seed_benchmark(load_benchmark(tmp_path), store, "t")


def test_recorded_rows_are_never_edited(conn: Connection, tmp_path: Path) -> None:
    seed_benchmark(
        load_benchmark(_write(tmp_path, SPLITS, FILES)), PostgresBenchmarkStore(conn), "t"
    )
    with pytest.raises(DBAPIError), conn.begin_nested():
        conn.execute(
            text("UPDATE eval.benchmark_scenarios SET split = 'test' WHERE scenario_id = 'x1'")
        )


def test_the_real_benchmark_records(conn: Connection) -> None:
    conn.execute(
        text("DELETE FROM eval.benchmark_scenarios WHERE benchmark_version = 'memory-bench-v1'")
    )
    conn.execute(text("DELETE FROM eval.benchmark_versions WHERE version = 'memory-bench-v1'"))
    report = seed_benchmark(load_benchmark(BENCHMARK), PostgresBenchmarkStore(conn), "t")
    assert report.per_split == {"dev": 12, "validation": 4, "test": 6}


def test_the_command_reports_bad_files(tmp_path: Path) -> None:
    _write(tmp_path, SPLITS, {"x1": "a", "x2": "b"})  # family c has no scenario
    result = CliRunner().invoke(app, ["seed", "scenarios", "--directory", str(tmp_path), "--check"])
    assert result.exit_code == 1 and "family c in benchmark.toml has no scenarios" in result.output

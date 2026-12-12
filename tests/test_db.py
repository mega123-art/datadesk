"""Database integration tests — run against the Docker Postgres.

If the database is unreachable these SKIP rather than fail: unit tests
must pass without infrastructure. Run `docker compose up -d` to include them.
"""

from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from datadesk.db import create_db_engine

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def engine():
    eng = create_db_engine()
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        eng.dispose()
        pytest.skip("Postgres unreachable — start it with `docker compose up -d`")
    yield eng
    eng.dispose()


def test_connection(engine: Engine) -> None:
    with engine.connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar_one() == 1


def test_vector_extension_enabled(engine: Engine) -> None:
    with engine.connect() as conn:
        version = conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ).scalar_one()
    assert version


def test_bm25_ranks_the_rarer_word_higher(engine: Engine) -> None:
    with engine.connect() as conn:  # never committed, so nothing is left behind
        conn.execute(text("CREATE TEMP TABLE notes (body text)"))
        conn.execute(
            text(
                "INSERT INTO notes VALUES ('october revenue'), ('october offices'), "
                "('october policy')"
            )
        )
        conn.execute(
            text("CREATE INDEX notes_bm25 ON notes USING bm25 (body) WITH (text_config='english')")
        )
        best = conn.execute(
            text("SELECT body FROM notes ORDER BY body <@> 'october revenue' LIMIT 1")
        ).scalar_one()
    assert best == "october revenue"


def test_schema_matches_migration_head(engine: Engine) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    with engine.connect() as conn:
        current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert current == head

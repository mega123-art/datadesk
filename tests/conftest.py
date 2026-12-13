"""Fixtures shared by the database tests."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import OperationalError

from datadesk.db import create_db_engine


@pytest.fixture
def conn() -> Iterator[Connection]:
    """A connection inside a transaction that is rolled back: real data is untouched.
    Expected failures run inside a savepoint (`begin_nested`) so a test can continue."""
    engine = create_db_engine()
    try:
        connection = engine.connect()
    except OperationalError:
        pytest.skip("Postgres unreachable — start it with `docker compose up -d`")
    transaction = connection.begin()
    yield connection
    transaction.rollback()
    connection.close()
    engine.dispose()

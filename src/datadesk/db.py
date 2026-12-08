"""Infrastructure adapter: SQLAlchemy engine construction.

Lives at the package root (composition layer). Domains never import this —
they depend on repository contracts, and this module is one implementation
detail behind them (blueprint L68505–68526).
"""

from sqlalchemy import Engine, create_engine

from datadesk.config import get_settings


def create_db_engine() -> Engine:
    """Build an engine from typed settings; one place knows the DB URL."""
    return create_engine(get_settings().database_url, pool_pre_ping=True)

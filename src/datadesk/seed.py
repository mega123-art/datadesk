"""Infrastructure adapter: load the Olist CSVs into the `olist` schema.

Values are copied as they are; an empty field becomes NULL. The caller owns
the transaction, so a failed load leaves the database as it was.
"""

import csv
import hashlib
from pathlib import Path

from psycopg import sql
from sqlalchemy import Connection, text

# (file, table), in load order: a row can only point to a row already loaded.
OLIST_FILES = (
    ("olist_customers_dataset.csv", "customers"),
    ("olist_sellers_dataset.csv", "sellers"),
    ("olist_products_dataset.csv", "products"),
    ("product_category_name_translation.csv", "product_category_name_translation"),
    ("olist_geolocation_dataset.csv", "geolocation"),
    ("olist_orders_dataset.csv", "orders"),
    ("olist_order_items_dataset.csv", "order_items"),
    ("olist_order_payments_dataset.csv", "order_payments"),
    ("olist_order_reviews_dataset.csv", "order_reviews"),
)


class SeedError(Exception):
    """The CSV files cannot be loaded."""


def _checksum(path: Path) -> str:
    """Fingerprint of a file's contents: any change gives a different value."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _header(path: Path) -> list[str]:
    """Column names from the first line; utf-8-sig drops the hidden BOM."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        return next(csv.reader(file), [])


def _copy_file(conn: Connection, path: Path, table: str) -> int:
    """Stream one CSV into its table with Postgres COPY; return the row count."""
    header = _header(path)
    expected = conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'olist' AND table_name = :table"
        ),
        {"table": table},
    ).scalars()
    if sorted(header) != sorted(expected):
        raise SeedError(f"{path.name}: columns do not match table olist.{table}")

    columns = sql.SQL(", ").join(map(sql.Identifier, header))
    statement = sql.SQL(
        "COPY olist.{table} ({columns}) FROM STDIN "
        "WITH (FORMAT csv, HEADER true, ENCODING 'UTF8', FORCE_NULL ({columns}))"
    ).format(table=sql.Identifier(table), columns=columns)

    # COPY is a psycopg feature; this cursor shares the caller's transaction.
    with conn.connection.cursor() as cursor:
        with cursor.copy(statement) as copy, path.open("rb") as file:
            while chunk := file.read(1024 * 1024):
                copy.write(chunk)
        return cursor.rowcount


def load_olist(conn: Connection, data_dir: Path) -> dict[str, int] | None:
    """Load all nine files. Return rows per table, or None if already loaded."""
    missing = [name for name, _ in OLIST_FILES if not (data_dir / name).is_file()]
    if missing:
        raise SeedError(f"missing in {data_dir}: {', '.join(missing)}")
    checksums = {name: _checksum(data_dir / name) for name, _ in OLIST_FILES}

    # Two seeds started at once: the second waits here until the first ends.
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('datadesk.seed.olist'))"))
    receipts = conn.execute(text("SELECT file_name, sha256 FROM olist.seed_receipts"))
    if {row.file_name: row.sha256 for row in receipts} == checksums:
        return None

    tables = ", ".join(f"olist.{table}" for _, table in OLIST_FILES)
    conn.execute(text(f"TRUNCATE {tables}, olist.seed_receipts"))

    counts: dict[str, int] = {}
    for name, table in OLIST_FILES:
        counts[table] = _copy_file(conn, data_dir / name, table)
        conn.execute(
            text(
                "INSERT INTO olist.seed_receipts (file_name, sha256, row_count) "
                "VALUES (:name, :sha256, :rows)"
            ),
            {"name": name, "sha256": checksums[name], "rows": counts[table]},
        )
    return counts

"""DataDesk command-line interface.

Entry point declared in pyproject.toml: `datadesk = "datadesk.cli:app"`.
Typed commands only (ADR-0001) — seed data and admin operations live here,
never as loose scripts.
"""

from pathlib import Path
from typing import Annotated

import psycopg
import typer
from sqlalchemy.exc import SQLAlchemyError

from datadesk import __version__
from datadesk.db import create_db_engine
from datadesk.seed import SeedError, load_olist

app = typer.Typer(
    help="DataDesk — governed AI data analyst.",
    no_args_is_help=True,
)


seed_app = typer.Typer(help="Load datasets into the database.", no_args_is_help=True)
app.add_typer(seed_app, name="seed")


@seed_app.command("olist")
def seed_olist(
    data_dir: Annotated[Path, typer.Option(help="Folder holding the Olist CSVs.")] = Path(
        "data/olist"
    ),
) -> None:
    """Load the Olist CSVs; does nothing if these exact files are already loaded."""
    try:
        with create_db_engine().begin() as conn:  # commits on success, else rolls back
            counts = load_olist(conn, data_dir)
    except (SeedError, SQLAlchemyError, psycopg.Error) as error:
        typer.echo(f"Seed failed, nothing was changed: {error}", err=True)
        raise typer.Exit(code=1) from error

    if counts is None:
        typer.echo("Already loaded: files unchanged.")
        return
    for table, rows in counts.items():
        typer.echo(f"{table}: {rows:,} rows")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"datadesk {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """DataDesk — governed AI data analyst."""

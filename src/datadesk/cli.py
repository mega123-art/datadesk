"""DataDesk command-line interface.

Entry point declared in pyproject.toml: `datadesk = "datadesk.cli:app"`.
Typed commands only (ADR-0001) — seed data and admin operations live here,
never as loose scripts.
"""

import typer

from datadesk import __version__

app = typer.Typer(
    help="DataDesk — governed AI data analyst.",
    no_args_is_help=True,
)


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

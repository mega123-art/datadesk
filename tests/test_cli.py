"""CLI tests using Typer's in-process test runner.

CliRunner invokes the app inside the test process (no subprocess),
capturing stdout and the exit code — fast, and debuggable with pytest.
"""

from typer.testing import CliRunner

from datadesk import __version__
from datadesk.cli import app

runner = CliRunner()


def test_version_flag() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert f"datadesk {__version__}" in result.stdout


def test_bare_command_shows_help() -> None:
    result = runner.invoke(app, [])
    assert result.exit_code != 0
    assert "Usage" in result.stdout

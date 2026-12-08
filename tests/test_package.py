"""Smoke tests for the installed package.

These import `datadesk` the way a user would — through the installed
package, not by path manipulation. If the src-layout wiring breaks,
these fail first.
"""

from importlib.metadata import version

import datadesk


def test_version_attribute_exists() -> None:
    assert datadesk.__version__ == "0.1.0"


def test_code_version_matches_installed_metadata() -> None:
    assert version("datadesk") == datadesk.__version__

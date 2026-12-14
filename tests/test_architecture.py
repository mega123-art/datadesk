"""Architecture tests — enforce the dependency direction of Lesson 11.1
(L68482–68526): dependencies point inward toward stable contracts.

Rules enforced:
1. A domain module (memory, semantic, harness, analytics) never imports
   another domain.
2. A domain never imports infrastructure: no datadesk.db / cli / seed,
   and no technology libraries (sqlalchemy, alembic, psycopg, pgvector, typer,
   anthropic, httpx). Domains reach models only through datadesk.shared.model_gateway.
3. shared imports no domain and no technology — it is the innermost ring.

Only absolute imports are used in this codebase so every dependency is
visible to this check. If a boundary ever needs to change, that is an
architectural decision (ADR), not a silent edit to this test.
"""

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "datadesk"

DOMAINS = frozenset({"memory", "semantic", "harness", "analytics"})
TECH_LIBRARIES = frozenset(
    {"sqlalchemy", "alembic", "psycopg", "pgvector", "typer", "anthropic", "httpx"}
)
# "evaluation" holds answer keys: no domain may reach it (7.14 §11.4).
INFRA_MODULES = frozenset({"db", "cli", "seed", "llm", "persistence", "evaluation"})


def _imported_modules(path: Path) -> set[str]:
    """Return every absolute module name imported by one source file."""
    tree = ast.parse(path.read_text(), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module)
    return modules


def _owner(path: Path) -> str:
    """Which top-level package owns this file ('<root>' for cli.py etc.)."""
    parts = path.relative_to(SRC_ROOT).parts
    return parts[0] if len(parts) > 1 else "<root>"


def _violations() -> list[str]:
    problems: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        owner = _owner(path)
        if owner not in DOMAINS and owner != "shared":
            continue
        for module in sorted(_imported_modules(path)):
            parts = module.split(".")
            if parts[0] == "datadesk" and len(parts) > 1:
                target = parts[1]
                if owner == "shared":
                    if target in DOMAINS or target in INFRA_MODULES:
                        problems.append(f"{path.name}: 'shared' imports '{target}'")
                elif target in INFRA_MODULES:
                    problems.append(
                        f"{path.name}: domain '{owner}' imports infrastructure '{target}'"
                    )
                elif target in DOMAINS and target != owner:
                    problems.append(f"{path.name}: domain '{owner}' imports domain '{target}'")
            elif parts[0] in TECH_LIBRARIES:
                problems.append(f"{path.name}: '{owner}' imports technology '{parts[0]}'")
    return problems


def test_domain_packages_exist() -> None:
    for name in sorted(DOMAINS):
        assert (SRC_ROOT / name / "__init__.py").is_file(), f"missing domain package: {name}"


def test_dependency_direction() -> None:
    problems = _violations()
    assert not problems, "Dependency rule violations:\n" + "\n".join(problems)


# Phase 3 rule (roadmap): dataset knowledge lives in data, never in code or prompts.
DATASET_NAMES = ("olist",)
DATASET_LOADERS = frozenset({"seed.py", "cli.py"})  # loading a dataset is allowed to name it


def test_no_dataset_names_in_code() -> None:
    problems = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        if path.name in DATASET_LOADERS and path.parent == SRC_ROOT:
            continue
        source = path.read_text().lower()
        problems += [
            f"{path.relative_to(SRC_ROOT)}: mentions {name!r}"
            for name in DATASET_NAMES
            if name in source
        ]
    assert not problems, "Dataset names in code (put them in data instead):\n" + "\n".join(problems)

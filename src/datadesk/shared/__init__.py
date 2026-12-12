"""Shared kernel — the innermost ring of the dependency graph.

What belongs here: small, stable contracts used by every domain —
identifier types, error bases, clock abstractions, value objects.

Rules (enforced by tests/test_architecture.py):
- imports no domain module and no technology library (pydantic is allowed:
  contracts such as the model gateway port are written with it);
- changes here are rare and deliberate: everything depends on this.

No business logic lives here — business rules belong to their owning domain.
"""

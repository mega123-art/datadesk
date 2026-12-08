"""Semantic domain — owns business definitions (blueprint 7.4, L7653–8388).

State owned here: the metric registry (metrics + metric_versions), grain,
derived-metric dependency graphs, and definition governance.

A metric definition changes only through versioning — never a silent edit —
so historical investigations stay reproducible (blueprint L68737).

Phase 1 builds the minimal versioned registry (task 1.4); Phase 3 expands it.

May import: datadesk.shared, pydantic. Never: other domains, infrastructure.
"""

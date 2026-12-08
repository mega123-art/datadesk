"""Memory domain — owns business knowledge (blueprint Lesson 4, L2628–3719).

State owned here: sources, ingestion activities, claims and their bitemporal
versions, evidence links, relationships, search projections, and the
governance workflow (epistemic / lifecycle / review status).

Non-negotiable (ADR-0001 §8): claims are structured and separated from
evidence; agent working state is NEVER auto-promoted to business memory.

May import: datadesk.shared, pydantic. Never: other domains, infrastructure.
Persistence arrives through repository contracts, implemented outside.
"""

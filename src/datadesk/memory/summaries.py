"""Memory summaries: storage port (task 1.12; 7.12 §10, ADR-0003).

Domain code: the database arrives through `SummaryStore`.
"""

from typing import Protocol
from uuid import UUID

from datadesk.memory.summary_contracts import MemorySummary


class SummaryError(Exception):
    """A summary cannot be stored or made (e.g. it cites items outside the tenant)."""


class SummaryStore(Protocol):
    def find(self, tenant: str, fingerprint: str) -> MemorySummary | None:
        """The stored summary for exactly these items, statuses and prompt, if any."""
        ...

    def save(self, tenant: str, summary: MemorySummary) -> MemorySummary:
        """Store it and return what was stored: scope, sensitivity and source records are
        computed from the database, never taken from the caller. If the fingerprint is
        already stored, the existing summary is returned. Raises SummaryError when an
        item is not this tenant's."""
        ...

    def delete_for_source(self, tenant: str, source_record_id: UUID) -> int:
        """Purge: delete every summary that holds this source's words. Returns how many."""
        ...

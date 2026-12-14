"""Context assembly: from an evidence set to a memory context package (task 1.12;
7.11 §20, 7.12 §9, ADR-0003 "Context assembly").

Rules, in order:
1. Sections come from status (`section_for`); inside a section the reranker's order holds.
2. Exact duplicates are left out and listed; a mandatory item is never a duplicate.
3. The fixed parts and every mandatory item (approved, conflicts) go in whatever their
   size; the rest is shared out by the budget profile, then leftover space is offered
   again in priority order. Whatever is still left out is listed, never silently cut.
4. Notes are written here, by code, from statuses and dates: never by a model and never
   from source text.

Each entry's text form is defined here (`entry_text`) so that what is counted is what
the model reads; the renderer reuses it.
"""

from collections import Counter
from collections.abc import Sequence
from datetime import date, timedelta
from html import escape
from uuid import UUID

from datadesk.memory.context_contracts import (
    BUDGETS,
    MANDATORY,
    SECTION_ORDER,
    BudgetProfile,
    ContextPackage,
    DerivedNote,
    NoteKind,
    Omission,
    PackageEntry,
    Section,
    section_for,
)
from datadesk.memory.retrieval_contracts import RetrievalResult, RetrievedItem
from datadesk.shared.token_counting import TokenCounter

NOTE_ORDER: tuple[NoteKind, ...] = (
    "over_budget",
    "no_governed_record",
    "unresolved_conflict",
    "applies_only_within",
    "approver_not_recorded",
    "dates_not_stated",
    "evidence_withheld",
    "omitted_for_space",
)
# Space kept for the "left out for space" note, which is written after filling.
OMISSION_NOTE_RESERVE = (
    "Left out for space: 999 evidence, 999 history, 999 discussion, 999 investigations "
    "(each is listed in the package's omissions)."
)

# ── Text forms ───────────────────────────────────────────────────────────────


def last_day(valid_to: date) -> date:
    """Periods end exclusive in the database ([from, to)); people read the last day."""
    return valid_to - timedelta(days=1)


def validity_text(item: RetrievedItem) -> str:
    if item.validity_stated is False:
        return "dates not stated"
    start = item.valid_from.isoformat() if item.valid_from else "…"
    end = last_day(item.valid_to).isoformat() if item.valid_to else "…"
    return f"valid {start} to {end}"


def _source_name(source_type: str | None, external_id: str | None, record_id: UUID) -> str:
    return f"{source_type} {external_id}" if external_id else f"source {record_id}"


def entry_text(section: Section, item: RetrievedItem) -> str:
    """One entry as the model reads it: a label line built by code from status fields,
    the record's own words inside <text> (escaped, so they cannot close the tag or pass
    as ours), then where it came from."""
    if item.item_type == "source_chunk":
        ref = item.evidence[0] if item.evidence else None
        where = (
            f"{_source_name(ref.source_type, ref.external_source_id, ref.source_record_id)}"
            f" · {ref.locator}"
            if ref
            else "source unknown"
        )
        label = f"quoted source · {where}"
    else:
        kind = "metric definition" if item.item_type == "metric_version" else "claim"
        version = f" v{item.version_number}" if item.version_number is not None else ""
        parts = [f"{kind}{version}"]
        parts += [s for s in (item.lifecycle_status, item.review_status) if s]
        if item.epistemic_status and item.epistemic_status != "observed":
            parts.append(f"epistemic {item.epistemic_status}")
        if item.review_status == "approved":
            parts.append(
                f"approved by {item.approved_by} (not yet verified)"
                if item.approved_by
                else "approver not recorded"
            )
        parts.append(validity_text(item))
        label = " · ".join(parts)
    lines = [f"[{label}]", f"<text>{escape(item.text, quote=False)}</text>"]
    if item.item_type != "source_chunk":
        cited = [
            f"{_source_name(r.source_type, r.external_source_id, r.source_record_id)} "
            f"({r.role}{', ' + r.locator if r.locator else ''})"
            for r in item.evidence
        ]
        withheld = f"; {item.evidence_withheld} withheld" if item.evidence_withheld else ""
        lines.append(f"evidence: {'; '.join(cited) if cited else 'none linked'}{withheld}")
    return "\n".join(lines)


def header_text(result: RetrievalResult, question: str) -> str:
    """The fixed parts: question, entities, period, what to ask back, gaps."""
    lines = [f"QUESTION\n<text>{escape(question, quote=False)}</text>"]
    if result.entities:
        named = "; ".join(f"{e.entity_type}: {e.canonical_name}" for e in result.entities)
        lines.append(f"ENTITIES\n{named}")
    lines.append(f"TEMPORAL REQUIREMENT\n{result.temporal_perspective}")
    if result.ambiguities:
        lines.append("ASK BACK\n" + "\n".join(f"- {a}" for a in result.ambiguities))
    if result.coverage_gaps:
        lines.append("COVERAGE GAPS\n" + "\n".join(f"- {g}" for g in result.coverage_gaps))
    return "\n\n".join(lines)


def notes_text(notes: Sequence[DerivedNote]) -> str:
    return "NOTES\n" + "\n".join(f"- {n.text}" for n in notes) if notes else ""


# ── Notes ────────────────────────────────────────────────────────────────────


def _crosses(item: RetrievedItem, start: date | None, end: date | None) -> bool:
    """Does the item's validity begin or end strictly inside the asked period?"""

    def inside(boundary: date | None) -> bool:
        if boundary is None:
            return False
        return (start is None or start < boundary) and (end is None or boundary < end)

    return inside(item.valid_from) or inside(item.valid_to)


def _name(item: RetrievedItem) -> str:
    kind = "metric definition" if item.item_type == "metric_version" else "claim"
    version = f" v{item.version_number}" if item.version_number is not None else ""
    words = " ".join(item.text.split())
    return f'{kind}{version} ("{words[:60]}{"…" if len(words) > 60 else ""}")'


def _evidence_notes(result: RetrievalResult, entries: Sequence[PackageEntry]) -> list[DerivedNote]:
    notes: list[DerivedNote] = []
    sections = {e.item.item_id: e.section for e in entries}
    items = [e.item for e in entries]
    if not any(s == "approved" for s in sections.values()):
        notes.append(
            DerivedNote(
                "no_governed_record",
                "No approved record was found; everything below is unreviewed, historical "
                "or quoted, and must not be presented as an official answer.",
            )
        )
    conflicts = [i.item_id for i in items if sections[i.item_id] == "conflicts"]
    if conflicts:
        notes.append(
            DerivedNote(
                "unresolved_conflict",
                f"{len(conflicts)} disputed record(s) are unresolved; the answer must say "
                "they disagree rather than pick one.",
                tuple(conflicts),
            )
        )
    asked = (result.asked_valid_from, result.asked_valid_to)
    if asked != (None, None):
        start, end = asked
        period = (
            f"{start.isoformat() if start else '…'} to {last_day(end).isoformat() if end else '…'}"
        )
        for item in items:
            if item.item_type != "source_chunk" and item.validity_stated and _crosses(item, *asked):
                notes.append(
                    DerivedNote(
                        "applies_only_within",
                        f"{_name(item)} is {validity_text(item)}, but the asked period is "
                        f"{period}: apply it only to dates inside its own period.",
                        (item.item_id,),
                    )
                )
    unnamed = [i.item_id for i in items if i.review_status == "approved" and not i.approved_by]
    if unnamed:
        notes.append(
            DerivedNote(
                "approver_not_recorded",
                f"{len(unnamed)} approved record(s) have no recorded approver; do not name one.",
                tuple(unnamed),
            )
        )
    undated = [i.item_id for i in items if i.validity_stated is False]
    if undated:
        notes.append(
            DerivedNote(
                "dates_not_stated",
                f"{len(undated)} record(s) state no validity dates; whether they applied in "
                "the asked period is unknown.",
                tuple(undated),
            )
        )
    withheld = sum(i.evidence_withheld for i in items)
    if withheld:
        notes.append(
            DerivedNote(
                "evidence_withheld",
                f"{withheld} cited source(s) are hidden by access rules; the records they "
                "support are shown without them.",
            )
        )
    return notes


# ── Assembly ─────────────────────────────────────────────────────────────────


def _key(text: str) -> str:
    return " ".join(text.lower().split())


def assemble(
    result: RetrievalResult,
    question: str,
    counter: TokenCounter,
    profile: BudgetProfile | None = None,
) -> ContextPackage:
    profile = profile or BUDGETS[result.intent]
    rank = {s: i for i, s in enumerate(SECTION_ORDER)}
    candidates = sorted(
        (PackageEntry(section_for(it), it, 0) for it in result.items),
        key=lambda e: rank[e.section],  # stable: the reranker's order holds inside a section
    )
    omissions: list[Omission] = []
    unique: list[PackageEntry] = []
    seen: set[str] = set()
    for entry in candidates:
        key = _key(entry.item.text)
        tokens = counter.count(entry_text(entry.section, entry.item))
        if key in seen and entry.section not in MANDATORY:
            omissions.append(Omission(entry.section, entry.item.item_id, "duplicate", tokens))
            continue
        seen.add(key)
        unique.append(PackageEntry(entry.section, entry.item, tokens))

    mandatory = [e for e in unique if e.section in MANDATORY]
    optional = [e for e in unique if e.section not in MANDATORY]
    # Notes depend only on what is kept, except the omission note: space is reserved for it.
    fixed = counter.count(header_text(result, question)) + counter.count(OMISSION_NOTE_RESERVE)
    first_notes = _evidence_notes(result, mandatory + optional)  # longest possible set
    fixed += counter.count(notes_text(first_notes))
    used = fixed + sum(e.tokens for e in mandatory)
    mandatory_need = used

    remaining = profile.total - used
    chosen: set[UUID] = set()
    spent: Counter[Section] = Counter()
    for entry in optional:  # pass 1: each section within its share
        cap = profile.shares.get(entry.section, 0.0) * max(remaining, 0)
        if spent[entry.section] + entry.tokens <= cap and used + entry.tokens <= profile.total:
            chosen.add(entry.item.item_id)
            spent[entry.section] += entry.tokens
            used += entry.tokens
    for entry in optional:  # pass 2: leftover space, in priority order
        if entry.item.item_id not in chosen and used + entry.tokens <= profile.total:
            chosen.add(entry.item.item_id)
            used += entry.tokens

    kept = [e for e in unique if e.section in MANDATORY or e.item.item_id in chosen]
    omissions += [
        Omission(e.section, e.item.item_id, "budget", e.tokens)
        for e in optional
        if e.item.item_id not in chosen
    ]
    notes = _evidence_notes(result, kept)
    left_out = Counter(o.section for o in omissions if o.reason == "budget")
    if left_out:
        counts = ", ".join(f"{left_out[s]} {s}" for s in SECTION_ORDER if left_out[s])
        notes.append(
            DerivedNote(
                "omitted_for_space",
                f"Left out for space: {counts} (each is listed in the package's omissions).",
            )
        )
    if mandatory_need > profile.total:
        notes.append(
            DerivedNote(
                "over_budget",
                f"The approved records and conflicts alone need about {mandatory_need} tokens, "
                f"over the {profile.total}-token budget; they are all included. Consider a "
                "narrower question or a larger budget.",
            )
        )
    notes.sort(key=lambda n: NOTE_ORDER.index(n.kind))
    used = (
        counter.count(header_text(result, question))
        + counter.count(notes_text(notes))
        + sum(e.tokens for e in kept)
    )
    return ContextPackage(
        question=question,
        retrieval_trace_id=result.trace_id,
        temporal_perspective=result.temporal_perspective,
        entities=result.entities,
        entries=tuple(kept),
        notes=tuple(notes),
        omissions=tuple(omissions),
        budget=profile.total,
        used_tokens=used,
        counter=counter.name,
        coverage_gaps=result.coverage_gaps,
        ambiguities=result.ambiguities,
        unindexed_versions=result.unindexed_versions,
    )

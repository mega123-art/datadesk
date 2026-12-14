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

Text forms live in `context_text`; what is counted is what the model reads: entries are
counted with their separator against a skeleton of every heading, and the final size is
measured on the rendered text.
"""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from html import escape
from uuid import UUID

from datadesk.memory.context_contracts import (
    BUDGETS,
    MANDATORY,
    SECTION_ORDER,
    SUMMARIZABLE,
    BudgetProfile,
    ContextPackage,
    DerivedNote,
    NoteKind,
    Omission,
    PackageEntry,
    PackageSummary,
    Section,
    section_for,
)
from datadesk.memory.context_text import (
    ENTRY_SEPARATOR,
    entry_cost_text,
    header_text,
    last_day,
    notes_text,
    render,
    skeleton,
    summary_text,
    validity_text,
)
from datadesk.memory.retrieval_contracts import RetrievalResult, RetrievedItem
from datadesk.memory.summaries import SummaryError
from datadesk.memory.summary_contracts import MemorySummary
from datadesk.shared.model_gateway import ModelError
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
    "summarized_for_space",
)
# Space kept for the "left out for space" note, which is written after filling.
OMISSION_NOTE_RESERVE = (
    "- Left out for space: 999 evidence, 999 history, 999 discussion, 999 investigations."
)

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
    excerpt = escape(words[:60] + ("…" if len(words) > 60 else ""), quote=False)
    return f"{kind}{version} <text>{excerpt}</text>"  # record words stay marked as data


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
        tokens = counter.count(entry_cost_text(entry))
        if key in seen and entry.section not in MANDATORY:
            omissions.append(Omission(entry.section, entry.item.item_id, "duplicate", tokens))
            continue
        seen.add(key)
        unique.append(PackageEntry(entry.section, entry.item, tokens))

    mandatory = [e for e in unique if e.section in MANDATORY]
    optional = [e for e in unique if e.section not in MANDATORY]
    header = header_text(
        question,
        result.entities,
        result.temporal_perspective,
        result.ambiguities,
        result.coverage_gaps,
    )
    # Notes only shrink as items are left out, except the omission note: space is reserved.
    first_notes = _evidence_notes(result, mandatory + optional)
    widest_notes = notes_text(first_notes) + "\n" + OMISSION_NOTE_RESERVE
    used = counter.count(skeleton(header, widest_notes)) + sum(e.tokens for e in mandatory)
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
        notes.append(DerivedNote("omitted_for_space", f"Left out for space: {counts}."))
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
    package = ContextPackage(
        question=question,
        retrieval_trace_id=result.trace_id,
        temporal_perspective=result.temporal_perspective,
        entities=result.entities,
        entries=tuple(kept),
        notes=tuple(notes),
        omissions=tuple(omissions),
        budget=profile.total,
        used_tokens=0,
        counter=counter.name,
        coverage_gaps=result.coverage_gaps,
        ambiguities=result.ambiguities,
        unindexed_versions=result.unindexed_versions,
    )
    return replace(package, used_tokens=counter.count(render(package)))


# ── Summaries for what did not fit (7.12 §9.4, §10) ─────────────────────────

Summarizer = Callable[[Sequence[RetrievedItem]], MemorySummary]
MIN_SUMMARY_ITEMS = 2  # one left-out item is better listed than summarised
MIN_SUMMARY_SPACE = 120  # tokens: below this a summary cannot say anything useful


def _with_summary(
    package: ContextPackage,
    section: Section,
    summary: MemorySummary,
    covered: Sequence[Omission],
    counter: TokenCounter,
) -> ContextPackage:
    ids = {o.item_id for o in covered}
    omissions = tuple(
        replace(o, summarized_by=summary.summary_id) if o.item_id in ids else o
        for o in package.omissions
    )
    note = DerivedNote(
        "summarized_for_space",
        f"{len(covered)} {section} item(s) left out for space are condensed in an "
        "unreviewed summary in that section.",
        tuple(o.item_id for o in covered),
    )
    notes = sorted([*package.notes, note], key=lambda n: NOTE_ORDER.index(n.kind))
    tokens = counter.count(summary_text(summary) + ENTRY_SEPARATOR)
    candidate = replace(
        package,
        omissions=omissions,
        notes=tuple(notes),
        summaries=(*package.summaries, PackageSummary(section, summary, tokens)),
    )
    return replace(candidate, used_tokens=counter.count(render(candidate)))


def build_context(
    result: RetrievalResult,
    question: str,
    counter: TokenCounter,
    summarizer: Summarizer | None = None,
    profile: BudgetProfile | None = None,
) -> ContextPackage:
    """Assemble, then condense what was left out of evidence and discussion into a
    summary, when there is room. A summary that does not fit is not added; one that
    cannot be made is recorded for the operator and the package is returned without it."""
    package = assemble(result, question, counter, profile)
    if summarizer is None or package.over_budget:
        return package
    by_id = {item.item_id: item for item in result.items}
    for section in SUMMARIZABLE:
        left = [o for o in package.omissions if o.section == section and o.reason == "budget"]
        room = package.budget - package.used_tokens
        if len(left) < MIN_SUMMARY_ITEMS or room < MIN_SUMMARY_SPACE:
            continue
        try:
            summary = summarizer([by_id[o.item_id] for o in left])
        except (ModelError, SummaryError) as error:
            failure = f"{section}: {len(left)} items not summarised ({type(error).__name__})"
            package = replace(package, summary_errors=(*package.summary_errors, failure))
            continue
        candidate = _with_summary(package, section, summary, left, counter)
        if candidate.used_tokens <= candidate.budget:
            package = candidate
    return package

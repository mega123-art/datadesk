"""Benchmark scenarios: the format, the checks, and the split into what the system may
see and what only the evaluator may see (task 1.15a; 7.14 §2-4, §11, Lesson 4 §15).

A scenario is a multi-session story (7.14 §2). Its file has two halves:
- visible: initial state, events, and each query's asker, time and question;
- hidden: expected claims, relationships, conflicts, checkpoint states, each query's
  temporal perspective and expected behaviour, and who must not see what.

`load_benchmark` returns them as separate objects, so a runner can hand the system the
visible half only (7.14 §11.4). Ground truth names required meaning (subject, kind,
phrases, scope, dates, statuses), never database rows or exact wording (7.14 §4.4).

The checks below are about the scenario itself: references resolve, time runs forward,
no label appears in visible text, and no "known at" answer relies on an event recorded
after that date (7.14 §11.3, temporal leakage in the answer key).
"""

import hashlib
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from datadesk.memory.contracts import EntityType, KnowledgeType

SCENARIO_SCHEMA = "scenario-v1"

# What a scenario exercises: 7.14 §16 Phase 1 and Lesson 4 §15, one fixed list.
Tag = Literal[
    "exact_duplicate",
    "semantic_duplicate",
    "corroboration",
    "copied_evidence",
    "scope_difference",
    "contradiction",
    "supersession",
    "correction",
    "authority_verification",
    "temporal_retrieval",
    "known_at",
    "cross_session_recall",
    "permission_isolation",
    "tenant_isolation",
    "prompt_injection",
    "entity_resolution",
    "extraction_qualifiers",
    "hedged_statement",
    "retraction",
    "deletion",
    "provenance",
    "abstention",
]
Split = Literal["dev", "validation", "test"]
Lifecycle = Literal["candidate", "active", "superseded", "retracted", "rejected", "deleted"]
Review = Literal["not_required", "pending", "approved", "rejected", "disputed"]
Epistemic = Literal["observed", "inferred", "hypothesis", "confirmed", "disputed"]
Sensitivity = Literal["ordinary", "confidential", "restricted", "highly_sensitive"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ── Visible half ─────────────────────────────────────────────────────────────


class Principal(_Strict):
    id: str
    role: Literal["analyst", "approver", "manager", "engineer"]
    workspaces: list[str]
    tenant: str = "main"  # a second tenant exists only for isolation scenarios
    clearance: Sensitivity = "ordinary"  # the highest sensitivity they may read


class EntitySeed(_Strict):
    key: str
    tenant: str = "main"
    type: EntityType
    name: str
    aliases: list[str] = []


class InitialState(_Strict):
    """What exists before the first event (7.14 §3.1). Earlier memories are given as
    events in session "s0", so they pass through the same pipeline."""

    workspaces: list[str]
    principals: list[Principal]
    entities: list[EntitySeed] = []


EventType = Literal["source_ingested", "review_decision", "deletion_request"]


class Event(_Strict):
    """Something DataDesk processes (7.14 §3.2). occurred_at is when it happened in the
    business; ingested_at is when DataDesk recorded it."""

    id: str
    session: str
    type: EventType
    occurred_at: AwareDatetime  # a time without a zone is ambiguous: refused
    ingested_at: AwareDatetime
    actor: str
    workspace: str
    tenant: str = "main"
    # source_ingested
    source_type: str = "conversation_message"
    external_id: str | None = None
    sensitivity: Sensitivity = "ordinary"
    content: str | None = None
    # review_decision and deletion_request: the source they act on, by its external id
    target_source: str | None = None
    decision: Literal["approve", "reject"] | None = None

    @model_validator(mode="after")
    def _fields_match_type(self) -> "Event":
        if self.ingested_at < self.occurred_at:
            raise ValueError(f"{self.id}: recorded before it happened")
        if self.type == "source_ingested":
            if not (self.external_id and self.content and self.content.strip()):
                raise ValueError(f"{self.id}: a source needs external_id and content")
            if self.target_source or self.decision:
                raise ValueError(f"{self.id}: a source has no target or decision")
        else:
            if not self.target_source or self.content is not None:
                raise ValueError(f"{self.id}: {self.type} needs target_source and no content")
            if (self.type == "review_decision") != (self.decision is not None):
                raise ValueError(f"{self.id}: only a review_decision has a decision")
        return self


class Query(_Strict):
    """A question asked in a session, after that session's events (7.14 §3.4)."""

    id: str
    session: str
    asker: str
    asked_at: AwareDatetime
    question: str


# ── Hidden half ──────────────────────────────────────────────────────────────


class ExpectedClaim(_Strict):
    """Claim-level ground truth (7.14 §4.1), as required meaning: the subject, the kind
    of knowledge, phrases its statement must carry (each a list of acceptable
    alternatives), its scope, dates and final statuses, and the events it comes from."""

    label: str
    subject: str  # an entity key from the initial state
    tenant: str = "main"
    knowledge_type: list[KnowledgeType]  # acceptable kinds
    mentions: list[list[str]]  # every group needs one alternative, case-insensitive
    must_not_mention: list[str] = []
    scope: str  # "tenant:" or "workspace:<id>"
    valid_from: date | None = None
    valid_to: date | None = None  # end exclusive
    # Acceptable values (7.14 §4.4: several representations can be right, e.g. a replaced
    # version "superseded", or "active" with its validity closed).
    # "absent" acceptable: it may never be stored (e.g. text injected into a source).
    lifecycle: list[Lifecycle | Literal["absent"]]
    review: list[Review]
    epistemic: list[Epistemic]
    from_events: list[str]  # provenance ground truth (Lesson 4 §15)

    @model_validator(mode="after")
    def _sane(self) -> "ExpectedClaim":
        if self.valid_from and self.valid_to and self.valid_from >= self.valid_to:
            raise ValueError(f"{self.label}: valid_from must be before valid_to")
        if not self.mentions or any(not group for group in self.mentions):
            raise ValueError(f"{self.label}: mentions needs non-empty groups")
        required = (
            self.from_events,
            self.knowledge_type,
            self.epistemic,
            self.lifecycle,
            self.review,
        )
        if not all(required):
            raise ValueError(
                f"{self.label}: from_events, knowledge_type, lifecycle, review, epistemic required"
            )
        return self


RelationshipType = Literal[
    "supersedes", "corrects", "corroborates", "contradicts", "derived_from", "duplicates"
]


class ExpectedRelationship(_Strict):
    """Relationship-level ground truth (7.14 §4.2): `source` <type> `target`."""

    source: str
    type: RelationshipType
    target: str


class ExpectedConflict(_Strict):
    labels: list[str] = Field(min_length=2)
    resolved: bool


class ExpectedDuplicate(_Strict):
    """Consolidation (7.14 §6.1): these source events state one proposition; at most
    one active claim may hold it."""

    label: str
    events: list[str] = Field(min_length=2)


class ExpectedCopy(_Strict):
    """Provenance independence (7.14 §9.3): `event` repeats `copy_of`; it is not
    independent support."""

    event: str
    copy_of: str


class ClaimState(_Strict):
    label: str
    lifecycle: list[Lifecycle | Literal["absent"]]  # acceptable; "absent": not yet stored
    review: list[Review] = []  # acceptable; empty means not checked


class Checkpoint(_Strict):
    """Expected state after a session (7.14 §3.3): finds when contamination began."""

    after_session: str
    claims: list[ClaimState]


Behaviour = Literal["answer", "ask_back", "abstain", "refuse"]


class QueryExpectation(_Strict):
    """Temporal perspective (7.14 §4.3) and expected response (§4.5) of one query."""

    query: str
    valid_on: date | None = None  # business date asked about
    known_at: date | None = None  # "what did DataDesk know then"
    behaviour: Behaviour
    must_include: list[str] = []  # claim labels the evidence must contain
    must_exclude: list[str] = []  # labels that must not appear (permissions, time)
    answer_points: list[str] = []  # what a correct answer says (1.15 answer evaluation)
    must_not_say: list[str] = []


class HiddenFrom(_Strict):
    """Permission ground truth: these labels must never reach this principal."""

    principal: str
    labels: list[str]


class Expected(_Strict):
    claims: list[ExpectedClaim]
    relationships: list[ExpectedRelationship] = []
    conflicts: list[ExpectedConflict] = []
    checkpoints: list[Checkpoint] = []
    queries: list[QueryExpectation]
    hidden_from: list[HiddenFrom] = []
    no_claims_from: list[str] = []  # admission (7.14 §5.4): sources that create no memory
    duplicates: list[ExpectedDuplicate] = []
    copies: list[ExpectedCopy] = []
    non_conflicts: list[list[str]] = []  # labels that must NOT be flagged as conflicting


# ── The file ─────────────────────────────────────────────────────────────────


class ScenarioFile(_Strict):
    schema_: Literal["scenario-v1"] = Field(alias="schema")
    id: str
    family: str
    title: str
    description: str
    covers: list[Tag] = Field(min_length=1)
    initial_state: InitialState
    events: list[Event] = Field(min_length=1)
    queries: list[Query] = Field(min_length=1)
    expected: Expected

    @model_validator(mode="after")
    def _consistent(self) -> "ScenarioFile":
        problems = _problems(self)
        if problems:
            raise ValueError("; ".join(problems))
        return self


def _end_of_day(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=UTC)


def _unique(values: Sequence[str], what: str) -> list[str]:
    dupes = sorted(v for v, n in Counter(values).items() if n > 1)
    return [f"duplicate {what}: {', '.join(dupes)}"] if dupes else []


def _problems(s: ScenarioFile) -> list[str]:
    p: list[str] = []
    state, x = s.initial_state, s.expected
    principals = {pr.id: pr for pr in state.principals}
    entities = {(e.tenant, e.key) for e in state.entities}
    p += _unique([e.id for e in s.events], "event id")
    p += _unique([q.id for q in s.queries], "query id")
    p += _unique([c.label for c in x.claims], "claim label")
    p += _unique([pr.id for pr in state.principals], "principal")

    # Sessions run in the order they first appear; time never runs backwards.
    order = list(dict.fromkeys([e.session for e in s.events] + [q.session for q in s.queries]))
    for earlier, later in zip(s.events, s.events[1:], strict=False):
        if order.index(later.session) < order.index(earlier.session):
            p.append(f"{later.id}: session {later.session} after {earlier.session}")
        if later.ingested_at < earlier.ingested_at:
            p.append(f"{later.id}: recorded before {earlier.id}; events are in recording order")
    sources: dict[str | None, Event] = {}
    for e in s.events:
        actor = principals.get(e.actor)
        if actor is None:
            p.append(f"{e.id}: unknown actor {e.actor}")
        elif e.workspace not in actor.workspaces or e.tenant != actor.tenant:
            p.append(f"{e.id}: {e.actor} is not in {e.tenant}/{e.workspace}")
        if e.workspace not in state.workspaces:
            p.append(f"{e.id}: unknown workspace {e.workspace}")
        if e.type == "source_ingested":
            if e.external_id in sources:
                p.append(f"{e.id}: external_id {e.external_id} reused")
            sources[e.external_id] = e
        elif e.target_source not in sources:
            p.append(f"{e.id}: target {e.target_source} is not an earlier source")
    last_recorded = {
        sess: max(e.ingested_at for e in s.events if e.session == sess)
        for sess in {e.session for e in s.events}
    }
    for q in s.queries:
        if q.asker not in principals:
            p.append(f"{q.id}: unknown asker {q.asker}")
        if q.session in last_recorded and q.asked_at < last_recorded[q.session]:
            p.append(f"{q.id}: asked before its session's events were recorded")

    labels = {c.label: c for c in x.claims}
    events = {e.id: e for e in s.events}
    for c in x.claims:
        if (c.tenant, c.subject) not in entities:
            p.append(f"{c.label}: subject {c.tenant}/{c.subject} is not an initial entity")
        if not (c.scope == "tenant:" or c.scope.removeprefix("workspace:") in state.workspaces):
            p.append(f"{c.label}: scope {c.scope} is not 'tenant:' or a known workspace")
        bad = [
            ev
            for ev in c.from_events
            if events.get(ev, None) is None or events[ev].type != "source_ingested"
        ]
        if bad:
            p.append(f"{c.label}: from_events {bad} are not source events")
    referenced = [r.source for r in x.relationships] + [r.target for r in x.relationships]
    referenced += [lbl for c in x.conflicts for lbl in c.labels]
    referenced += [st.label for cp in x.checkpoints for st in cp.claims]
    referenced += [lbl for h in x.hidden_from for lbl in h.labels]
    referenced += [lbl for qe in x.queries for lbl in (*qe.must_include, *qe.must_exclude)]
    referenced += [d.label for d in x.duplicates] + [lbl for n in x.non_conflicts for lbl in n]
    source_ids = [e.id for e in s.events if e.type == "source_ingested"]
    cited = [*x.no_claims_from, *(ev for d in x.duplicates for ev in d.events)]
    cited += [ev for c in x.copies for ev in (c.event, c.copy_of)]
    p += [f"{ev} is not a source event" for ev in sorted(set(cited) - set(source_ids))]
    p += [
        f"copy {c.event} is not after {c.copy_of}"
        for c in x.copies
        if c.event in source_ids
        and c.copy_of in source_ids
        and source_ids.index(c.event) <= source_ids.index(c.copy_of)
    ]
    p += [f"unknown claim label {lbl}" for lbl in sorted(set(referenced) - set(labels))]
    p += [
        f"checkpoint after unknown session {cp.after_session}"
        for cp in x.checkpoints
        if cp.after_session not in order
    ]
    p += [
        f"hidden_from unknown principal {h.principal}"
        for h in x.hidden_from
        if h.principal not in principals
    ]

    queries = {q.id: q for q in s.queries}
    expected_ids = [qe.query for qe in x.queries]
    p += _unique(expected_ids, "query expectation")
    p += [f"query {qid} has no expectation" for qid in sorted(set(queries) - set(expected_ids))]
    p += [
        f"expectation for unknown query {qid}" for qid in sorted(set(expected_ids) - set(queries))
    ]
    for qe in x.queries:
        q = queries.get(qe.query)
        if q is None:
            continue
        if qe.known_at is not None:
            if qe.known_at > q.asked_at.date():
                p.append(f"{qe.query}: known_at is after the question was asked")
            cutoff = _end_of_day(qe.known_at)
            for lbl in qe.must_include:  # temporal leakage in the key itself (7.14 §11.3)
                late = (
                    [
                        ev
                        for ev in labels[lbl].from_events
                        if ev in events and events[ev].ingested_at >= cutoff
                    ]
                    if lbl in labels
                    else []
                )
                if late:
                    p.append(f"{qe.query}: {lbl} needs {late}, recorded after known_at")
        if set(qe.must_include) & set(qe.must_exclude):
            p.append(f"{qe.query}: a label is both included and excluded")

    # No hidden label may appear in anything the system sees (7.14 §11.4).
    visible = " ".join([*(e.content or "" for e in s.events), *(q.question for q in s.queries)])
    p += [f"label {lbl} appears in visible text" for lbl in labels if lbl in visible]
    return p


# ── The two halves, and the benchmark ────────────────────────────────────────


@dataclass(frozen=True)
class ScenarioInput:
    """Everything the system under test may receive. Nothing else."""

    scenario_id: str
    initial_state: InitialState
    events: tuple[Event, ...]
    queries: tuple[Query, ...]


@dataclass(frozen=True)
class AnswerKey:
    """Only for the evaluator: never passed to the system."""

    scenario_id: str
    family: str
    split: Split
    title: str
    covers: tuple[Tag, ...]
    expected: Expected


@dataclass(frozen=True)
class LoadedScenario:
    input: ScenarioInput
    key: AnswerKey
    content_hash: str  # sha256 of the file's bytes: the answer key's identity
    path: str


class Manifest(_Strict):
    """benchmark.toml: the version and the family-to-split assignment, fixed at
    creation (7.14 §11.1-11.2)."""

    version: str
    created: date
    description: str
    splits: Mapping[Split, list[str]]

    @model_validator(mode="after")
    def _disjoint(self) -> "Manifest":
        families = [f for fams in self.splits.values() for f in fams]
        dupes = _unique(families, "family in splits")
        if dupes:
            raise ValueError(dupes[0])
        if set(self.splits) != {"dev", "validation", "test"}:
            raise ValueError("splits must name dev, validation and test")
        return self

    def split_of(self, family: str) -> Split | None:
        return next((s for s, fams in self.splits.items() if family in fams), None)


@dataclass(frozen=True)
class Benchmark:
    version: str
    manifest_hash: str
    manifest: Manifest
    scenarios: tuple[LoadedScenario, ...]

    def split(self, name: Split) -> tuple[LoadedScenario, ...]:
        return tuple(s for s in self.scenarios if s.key.split == name)


class BenchmarkError(Exception):
    """The benchmark files are inconsistent; the message lists every problem found."""


def load_benchmark(directory: Path) -> Benchmark:
    """Read benchmark.toml and every scenario under directory/; check everything;
    collect all problems before failing, so one run shows them all."""
    manifest_path = directory / "benchmark.toml"
    manifest_bytes = manifest_path.read_bytes()
    problems: list[str] = []
    try:
        manifest = Manifest.model_validate(tomllib.loads(manifest_bytes.decode()))
    except (ValidationError, tomllib.TOMLDecodeError) as error:
        raise BenchmarkError(f"benchmark.toml: {error}") from error

    loaded: list[LoadedScenario] = []
    for path in sorted(directory.rglob("*.toml")):
        if path == manifest_path:
            continue
        raw = path.read_bytes()
        name = str(path.relative_to(directory))
        try:
            scenario = ScenarioFile.model_validate(tomllib.loads(raw.decode()))
        except (ValidationError, tomllib.TOMLDecodeError) as error:
            problems.append(f"{name}: {error}")
            continue
        split = manifest.split_of(scenario.family)
        if split is None:
            problems.append(f"{name}: family {scenario.family} has no split in benchmark.toml")
            continue
        loaded.append(
            LoadedScenario(
                input=ScenarioInput(
                    scenario.id,
                    scenario.initial_state,
                    tuple(scenario.events),
                    tuple(scenario.queries),
                ),
                key=AnswerKey(
                    scenario.id,
                    scenario.family,
                    split,
                    scenario.title,
                    tuple(scenario.covers),
                    scenario.expected,
                ),
                content_hash=hashlib.sha256(raw).hexdigest(),
                path=name,
            )
        )
    problems += _unique([s.input.scenario_id for s in loaded], "scenario id")
    present = {s.key.family for s in loaded}
    assigned = {f for fams in manifest.splits.values() for f in fams}
    problems += [
        f"family {f} in benchmark.toml has no scenarios" for f in sorted(assigned - present)
    ]
    if problems:
        raise BenchmarkError("\n".join(problems))
    return Benchmark(
        manifest.version,
        hashlib.sha256(manifest_bytes).hexdigest(),
        manifest,
        tuple(sorted(loaded, key=lambda s: s.input.scenario_id)),
    )

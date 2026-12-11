"""``graph_history_replay`` — the knowledge-time reconstruction authority (T2.1).

The pending authority temporal360 resolves: reconstruct the graph state Aether
actually had at a knowledge instant τ (system time), from the append-only
mutation ledger + ``graph_fact_versions``. Read-only, digest-verifiable,
tenant-scoped, and never a second history store — the bitemporal ledger stays
the record.

* **KNOWN_THEN** — :meth:`GraphHistoryReplay.known_as_of` replays the ledger
  prefix closed at τ (``recorded_at <= τ``, ledger order, via
  :meth:`repositories.graph_mutation_ledger.GraphMutationLedgerRepository.list_records_known_as_of`)
  into a fresh in-memory graph (:func:`replay_state`) and returns the
  materialized vertices/edges Aether had at τ.
* **KNOWN_NOW** — :meth:`GraphHistoryReplay.known_now` replays the full ledger
  (the current known state).
* **Corrections** — :meth:`GraphHistoryReplay.corrections_between` diffs two
  reconstructed snapshots (topology + property supersessions) so a correction
  surfaces as a change — never as a silent rewrite of history.

Digest-verifiable: a snapshot's ``digest`` is the sha256 over the reconstructed
state, identical to replaying the same prefix again — reconstruct twice and the
digests must match.

Recompute + erasure honesty (temporal360 T2.3): reconstruction persists nothing
and rebuilds from the ledger prefix at every read, so no cached artifact needs a
DSR component and no stale snapshot can outlive a canonical change. A row that
arrives late (``recorded_at <= tau`` appended after an earlier answer) is
honoured by the next read at the same ``tau`` — the fuller prefix, recomputed
idempotently. An erasure is a terminal canonical state (the append-only ledger
tombstones the vertex/edge rather than deleting the row): KNOWN_NOW serves the
erased state and never resurrects the pre-erasure live fact, while KNOWN_THEN
before the erase remains the honest audit record of what was known then.

No write path: nothing here appends, closes, or mutates canonical state; the
authority only ever reads the ledger and returns reconstructed state.
"""

from __future__ import annotations

import dataclasses

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Optional

from repositories.graph_mutation_ledger import GraphMutationLedgerRepository
from shared.common.common import BadRequestError
from shared.temporal.instant import TemporalError, coerce_utc_lenient, parse_instant_strict
from shared.graph.graph import Edge, Vertex
from shared.graph.mutation_gateway import GraphReplayState, _digest_state, replay_state

# list_records truncates at this ceiling; reconstruction of "known now" reads
# the whole tenant ledger (bounded, paginated reads remain available).
_KNOWN_NOW_LIMIT = 100_000


def _instant(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return coerce_utc_lenient(value)
    try:
        return parse_instant_strict(str(value))
    except TemporalError:
        return coerce_utc_lenient(value)


# Operations that assert a fact (as opposed to revoking or annotating one).
_ASSERTING_OPERATIONS = frozenset({"node_created", "node_versioned", "node_restored",
                                   "edge_created", "edge_versioned"})


def select_valid_rows(rows: list[dict], valid_at: str) -> tuple[list[dict], int]:
    """Rows in effect at ``valid_at``, in valid-time order; and the excluded count.

    A row's effective time is ``valid_from`` or, when the source gave no world
    time, ``recorded_at``. Rows that take effect after ``valid_at`` are
    excluded (counted). An asserting row whose own ``valid_to`` is at or
    before ``valid_at`` had stopped holding and is skipped.
    """
    cutoff = _instant(valid_at)
    keep: list[tuple[datetime, int, dict]] = []
    future = 0
    for index, row in enumerate(rows):
        effective = _instant(row.get("valid_from")) or _instant(row.get("recorded_at"))
        if effective is None or cutoff is None or effective > cutoff:
            future += 1
            continue
        ended = _instant(row.get("valid_to"))
        if ended is not None and ended <= cutoff and row.get("operation") in _ASSERTING_OPERATIONS:
            continue
        keep.append((effective, int(row.get("ledger_offset") or index), row))
    keep.sort(key=lambda item: (item[0], item[1]))
    return [row for _, _, row in keep], future


def _strict_instant(value: str) -> None:
    """Reject a naive or malformed knowledge cutoff (no assumed zone)."""
    try:
        parse_instant_strict(value)
    except TemporalError as exc:
        raise BadRequestError(f"invalid as-of instant (needs a timezone offset): {value}") from exc


# ── Structure-only history under erasure (C2) ───────────────────────────────
#
# A data-subject erasure appends tombstone rows (reason ``dsr_erasure``) and the
# ledger keeps every earlier version as the lawful audit trail. History is served
# as structure only: a reconstruction still shows that a vertex, edge or mutation
# existed (ids, types, times, actor, reason), but a since-erased personal payload
# is hidden under the current erasure, in KNOWN_THEN and KNOWN_NOW alike. The
# integrity digest still covers the raw ledger state, so parity and replay
# verification are unaffected; the served view carries its own digest.

ERASURE_REASON = "dsr_erasure"
REDACTION_POLICY = "structure_only"
ERASED_VALUE = "[erased]"

# Properties that describe structure, not the person; kept in a redacted view.
STRUCTURAL_PROPERTIES = frozenset({
    "tenant_id", "tenantId", "erased", "revoked", "revoked_at", "revoked_reason",
    "revocation_reason", "provenance", "created_at", "updated_at", "valid_from",
    "valid_to", "first_seen", "last_seen", "entity_type", "kind", "type",
})


def _row_offset(row: Any) -> Optional[int]:
    """A ledger row's offset, or None when it carries none."""
    value = row.get("ledger_offset") if isinstance(row, dict) else getattr(row, "ledger_offset", None)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class ErasureIndex:
    """What the current ledger says was erased for one tenant."""

    vertices: frozenset[str] = frozenset()
    edges: frozenset[tuple[str, str, str]] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.vertices or self.edges)

    def edge_erased(self, edge_type: str, from_id: str, to_id: str) -> bool:
        return (
            (edge_type, from_id, to_id) in self.edges
            or from_id in self.vertices
            or to_id in self.vertices
        )

    @classmethod
    def from_rows(cls, rows: list[dict]) -> "ErasureIndex":
        vertices: set[str] = set()
        edges: set[tuple[str, str, str]] = set()
        for row in rows:
            payload = row.get("payload") or {}
            kind = payload.get("kind")
            if kind == "node" and payload.get("vertex_id"):
                vertices.add(str(payload["vertex_id"]))
            elif kind in ("edge_revocation", "edge") or str(row.get("operation", "")).startswith("edge_"):
                edges.add((
                    str(payload.get("edge_type", "")),
                    str(payload.get("from_vertex_id", "")),
                    str(payload.get("to_vertex_id", "")),
                ))
            elif str(row.get("operation", "")).startswith("node_") and row.get("aggregate_id"):
                vertices.add(str(row["aggregate_id"]))
        return cls(vertices=frozenset(vertices), edges=frozenset(edges))


def structural_properties(properties: dict[str, Any]) -> dict[str, Any]:
    """The structure-only view of a property map (personal payload removed)."""
    kept = {k: v for k, v in (properties or {}).items() if k in STRUCTURAL_PROPERTIES}
    kept["redacted"] = REDACTION_POLICY
    return kept


def _redact_state(state: GraphReplayState, erased: ErasureIndex) -> tuple[GraphReplayState, dict[str, int]]:
    vertices = dict(state.vertices)
    hidden_vertices = 0
    for vid in erased.vertices & set(vertices):
        v = vertices[vid]
        vertices[vid] = Vertex(vertex_type=v.vertex_type, vertex_id=v.vertex_id,
                               properties=structural_properties(v.properties))
        hidden_vertices += 1
    edges: list[Edge] = []
    hidden_edges = 0
    for e in state.edges:
        if erased.edge_erased(e.edge_type, e.from_vertex_id, e.to_vertex_id):
            e = replace(e, properties=structural_properties(e.properties))
            hidden_edges += 1
        edges.append(e)
    view = GraphReplayState(vertices=vertices, edges=edges,
                            digest=_digest_state(vertices.values(), edges))
    return view, {"vertices": hidden_vertices, "edges": hidden_edges}


def _view_digest(integrity: str, policy: str) -> str:
    """Digest of a served subject view: bound to the raw digest and the policy."""
    import hashlib

    return hashlib.sha256(f"{policy}:{integrity}".encode()).hexdigest()


def _redact_delta(changed: Optional[dict[str, dict[str, Any]]]) -> Optional[dict[str, dict[str, Any]]]:
    """Keep which properties changed; hide since-erased values."""
    if not changed:
        return changed
    return {
        key: delta if key in STRUCTURAL_PROPERTIES
        else {"before": ERASED_VALUE, "after": ERASED_VALUE}
        for key, delta in changed.items()
    }


def _edge_identity(edge: Edge) -> tuple[str, str, str]:
    """An edge's three-part key (the graph's unique edge identity)."""
    return (edge.edge_type, edge.from_vertex_id, edge.to_vertex_id)


def _props_changed(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """True when two property maps differ (supersession of a vertex/edge)."""
    return left != right


def _edge_live(edge: Edge) -> bool:
    """A live edge is one the graph serves today — a revoked edge stays in the
    canonical edge list (flagged ``revoked: True``, exactly the digest view)
    but is no longer live. ``corrections_between`` reasons over live topology,
    so a revocation reads as the edge being removed, not silently rewritten."""
    return not bool((edge.properties or {}).get("revoked"))


def _row_is_revocation(row: dict) -> bool:
    """True for an edge-revocation ledger row (the canonical close-and-append
    revocation the gateway writes carries ``payload.kind == edge_revocation``)."""
    return ((row.get("payload") or {}).get("kind")) == "edge_revocation"


def _row_touches_subject(row: dict, subject_id: str) -> bool:
    """Whether a ledger row concerns ``subject_id``: the row's own aggregate
    (a vertex write's aggregate is its vertex id; an edge's aggregate is its
    three-part key — both match a subject) or, for an incident edge, one of
    its endpoints. Vertex writes for OTHER vertices never mention this subject,
    so this set is exactly the subject's own evolution."""
    payload = row.get("payload") or {}
    if str(row.get("aggregate_id") or "") == subject_id:
        return True
    if payload.get("vertex_id") == subject_id:
        return True
    if payload.get("from_vertex_id") == subject_id:
        return True
    if payload.get("to_vertex_id") == subject_id:
        return True
    return False


def _prop_delta(
    before: dict[str, Any], after: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Keys whose value changed between two property maps (supersession)."""
    return {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in set(before) | set(after)
        if before.get(key) != after.get(key)
    }


@dataclass(frozen=True)
class SubjectEvent:
    """One ledger transition touching a subject, in ledger order.

    ``kind`` is the derived transition — ``vertex_created`` /
    ``vertex_superseded`` for the subject's own node rows, ``edge_added`` /
    ``edge_revoked`` for incident edge rows. ``changed`` carries the
    superseded properties (before/after) for a vertex supersession. Every
    event names its source ledger row (``mutation_id`` + ``ledger_offset``) so
    a timeline entry is evidence-grounded.
    """

    recorded_at: str
    ledger_offset: int
    kind: str
    operation: str
    aggregate_type: str
    aggregate_id: str
    mutation_id: str
    valid_from: Optional[str] = None
    vertex_id: Optional[str] = None
    edge_type: Optional[str] = None
    from_vertex_id: Optional[str] = None
    to_vertex_id: Optional[str] = None
    changed: Optional[dict[str, dict[str, Any]]] = None
    reason: Optional[str] = None
    #: The observation that caused the mutation, when the ledger row names one.
    source_event_id: Optional[str] = None


@dataclass(frozen=True)
class SubjectHistory:
    """A subject's own local history reconstructed from its ledger rows.

    ``vertex`` is the subject's reconstructed property state at the anchor
    (``as_of``); ``present`` is whether that vertex is known. ``events`` are
    the subject's ordered transitions. ``digest`` is sha256 over the
    subject-scoped prefix (replaying exactly those rows reproduces it), so a
    subject timeline is verifiable exactly like a full reconstruction.
    """

    subject_id: str
    as_of: Optional[str]
    present: bool
    vertex: Optional[dict[str, Any]]
    first_recorded: Optional[str]
    last_recorded: Optional[str]
    event_count: int
    events: tuple[SubjectEvent, ...]
    live_edges: tuple[tuple[str, str, str], ...]
    vertex_supersessions: int
    incident_edge_adds: int
    incident_edge_revocations: int
    digest: str
    integrity_digest: str = ""
    redaction: Optional[dict[str, Any]] = None
    #: Completeness watermark: True when the replay read the tenant's whole
    #: ledger prefix (fewer rows than the read limit), so the history is
    #: complete through ``ledger_through_offset``. False when the read hit the
    #: limit and later rows may exist; None when not measured.
    ledger_complete: Optional[bool] = None
    ledger_through_offset: Optional[int] = None


@dataclass(frozen=True)
class KnownState:
    """A tenant graph state as Aether knew it at a knowledge instant.

    ``state`` is the materialized reconstruction (vertices/edges + sha256
    ``digest``); ``row_count`` / ``last_offset`` identify the exact ledger
    prefix that produced it, so a reconstruction is reproducible.
    """

    as_of: str
    state: GraphReplayState
    row_count: int
    last_offset: Optional[int]
    # sha256 over the RAW ledger state (verification/parity). Equals
    # ``state.digest`` unless erased payloads were hidden from the served view.
    integrity_digest: str = ""
    # ``{"policy": "structure_only", "vertices": n, "edges": n}`` when hidden.
    redaction: Optional[dict[str, Any]] = None
    # True when the reconstruction hit the row ceiling (an incomplete prefix).
    truncated: bool = False
    # Set for a bitemporal read: the world instant the state answers for.
    valid_at: Optional[str] = None
    # Rows known at τ but not yet in effect at ``valid_at`` (excluded).
    future_valid_rows: int = 0


class GraphHistoryReplay:
    """Read-side knowledge-time reconstruction authority (no write path)."""

    def __init__(
        self, ledger: Optional[GraphMutationLedgerRepository] = None,
        checkpoints: Any = None,
    ) -> None:
        """``ledger`` may be injected (tests / shared instance); the default is
        the process ledger repository. ``checkpoints`` (a
        :class:`~graph.temporal360.history_checkpoints.HistoryCheckpointStore`)
        lets whole-tenant KNOWN_THEN reads resume from a stored prefix."""
        self._ledger = ledger or GraphMutationLedgerRepository()
        self._checkpoints = checkpoints

    async def known_as_of(
        self,
        tenant_id: str,
        as_of: str,
        *,
        aggregate_id: Optional[str] = None,
    ) -> KnownState:
        """Reconstruct the graph state Aether knew at the knowledge instant
        ``as_of`` (ISO-8601). ``KNOWN_THEN``.

        ``state.edges`` is the canonical edge list — a revoked edge stays in it
        flagged ``revoked: True`` (the digest view); live topology reasoning is
        :meth:`corrections_between`'s job.

        Raises ``BadRequestError`` for an unparseable ``as_of``; never mutates
        the ledger.
        """
        _strict_instant(as_of)  # raises BadRequestError — never a silent empty
        if self._checkpoints is not None and aggregate_id is None:
            resumed = await self._resume_from_checkpoint(tenant_id, as_of)
            if resumed is not None:
                return resumed
        rows = await self._ledger.list_records_known_as_of(
            tenant_id, as_of, aggregate_id=aggregate_id, limit=_KNOWN_NOW_LIMIT
        )
        return self._from_rows(as_of, rows, await self._erasures(tenant_id))

    async def _resume_from_checkpoint(self, tenant_id: str, as_of: str) -> Optional[KnownState]:
        """KNOWN_THEN from the newest checkpoint recorded by τ, plus later rows."""
        try:
            found = await self._checkpoints.latest_before(tenant_id, as_of)
        except Exception:  # an unreadable checkpoint store means a full replay
            return None
        if found is None:
            return None
        base, meta = found
        rows = await self._ledger.list_records_known_as_of(
            tenant_id, as_of, limit=_KNOWN_NOW_LIMIT, after_offset=int(meta["ledger_offset"]))
        raw = replay_state(rows, initial=base)
        erased = await self._erasures(tenant_id)
        served, redaction = raw, None
        if erased:
            served, hidden = _redact_state(raw, erased)
            if hidden["vertices"] or hidden["edges"]:
                redaction = {"policy": REDACTION_POLICY, **hidden}
            else:
                served = raw
        return KnownState(
            as_of=as_of, state=served, row_count=int(meta.get("row_count") or 0) + len(rows),
            last_offset=rows[-1].get("ledger_offset") if rows else meta.get("ledger_offset"),
            integrity_digest=raw.digest, redaction=redaction,
            truncated=len(rows) >= _KNOWN_NOW_LIMIT)

    async def known_now(
        self,
        tenant_id: str,
        *,
        aggregate_id: Optional[str] = None,
    ) -> KnownState:
        """Reconstruct the current known state (the full ledger). ``KNOWN_NOW``."""
        rows = await self._ledger.list_records(
            tenant_id, aggregate_id=aggregate_id, limit=_KNOWN_NOW_LIMIT
        )
        return self._from_rows("now", rows, await self._erasures(tenant_id))

    async def valid_as_of(
        self,
        tenant_id: str,
        valid_at: str,
        *,
        known_at: Optional[str] = None,
        aggregate_id: Optional[str] = None,
    ) -> KnownState:
        """Bitemporal reconstruction: what held in the world at ``valid_at``,
        as Aether knew it at ``known_at`` (KNOWN_THEN), or now (KNOWN_NOW).

        Knowledge time selects the rows (the ledger prefix closed at τ). Valid
        time then selects and orders them: a row is in effect from its
        ``valid_from`` (falling back to ``recorded_at`` when the source gave no
        world time), and rows are applied in valid-time order, ledger order
        breaking ties. So a late-arriving backfill lands where it held in the
        world, and a change that took effect after ``valid_at`` is excluded even
        if Aether already knew about it. An assertion whose own ``valid_to`` is
        at or before ``valid_at`` had already stopped holding and is skipped.
        Erasure redaction applies exactly as for KNOWN_THEN.
        """
        _strict_instant(valid_at)
        if known_at is not None:
            _strict_instant(known_at)
            rows = await self._ledger.list_records_known_as_of(
                tenant_id, known_at, aggregate_id=aggregate_id, limit=_KNOWN_NOW_LIMIT
            )
        else:
            rows = await self._ledger.list_records(
                tenant_id, aggregate_id=aggregate_id, limit=_KNOWN_NOW_LIMIT
            )
        selected, future = select_valid_rows(rows, valid_at)
        state = self._from_rows(known_at or "now", selected, await self._erasures(tenant_id))
        return replace(state, valid_at=valid_at, future_valid_rows=future,
                       truncated=len(rows) >= _KNOWN_NOW_LIMIT)

    async def digest_known_as_of(
        self,
        tenant_id: str,
        as_of: str,
        *,
        aggregate_id: Optional[str] = None,
    ) -> str:
        """The reconstruction digest at τ (deterministic — verifiable)."""
        return (await self.known_as_of(tenant_id, as_of, aggregate_id=aggregate_id)).integrity_digest

    async def subject_history(
        self,
        tenant_id: str,
        subject_id: str,
        *,
        as_of: Optional[str] = None,
        valid_at: Optional[str] = None,
    ) -> SubjectHistory:
        """A subject's local history reconstructed from its own ledger rows.

        ``valid_at`` adds the world-time axis: only rows in effect at that
        instant are replayed, in valid-time order (see :meth:`valid_as_of`).

        KNOWN_THEN (``as_of`` set, prefix closed at τ) or KNOWN_NOW (full
        ledger). The subject's own node rows (its supersessions) and the
        incident edge rows (adds/revocations) are replayed in ledger order into
        an ordered :class:`SubjectEvent` timeline plus the reconstructed vertex
        state — the raw material a ``timeline``/``findings`` section is built
        from. Read-only and digest-verifiable (``digest`` reproduces when the
        same subject rows are replayed); never mutates the ledger.

        A vertex the ledger never mentions is ``present: False`` with no events
        — an honest ``unknown`` subject, never a fabricated empty one.
        """
        if as_of is not None:
            _strict_instant(as_of)
            rows = await self._ledger.list_records_known_as_of(
                tenant_id, as_of, limit=_KNOWN_NOW_LIMIT
            )
        else:
            rows = await self._ledger.list_records(
                tenant_id, limit=_KNOWN_NOW_LIMIT
            )
        subject_rows = [r for r in rows if _row_touches_subject(r, subject_id)]
        if valid_at is not None:
            _strict_instant(valid_at)
            subject_rows, _future = select_valid_rows(subject_rows, valid_at)
        history = self._history_from_rows(
            subject_id, as_of, subject_rows, await self._erasures(tenant_id)
        )
        offsets = [o for o in (_row_offset(r) for r in rows) if o is not None]
        return dataclasses.replace(
            history,
            ledger_complete=len(rows) < _KNOWN_NOW_LIMIT,
            ledger_through_offset=max(offsets) if offsets else None,
        )

    async def subject_state(
        self,
        tenant_id: str,
        subject_id: str,
        *,
        as_of: Optional[str] = None,
    ) -> KnownState:
        """The reconstructed vertices/edges around one subject (its own rows).

        KNOWN_THEN when ``as_of`` is set, else KNOWN_NOW. Only rows touching
        the subject are replayed, so a consumer that needs one subject's edge
        properties at τ (Geographic 360 "as of") does not rebuild the tenant.
        Structure-only erasure applies exactly as for a full reconstruction.
        """
        if as_of is not None:
            _strict_instant(as_of)
            rows = await self._ledger.list_records_known_as_of(
                tenant_id, as_of, limit=_KNOWN_NOW_LIMIT
            )
        else:
            rows = await self._ledger.list_records(tenant_id, limit=_KNOWN_NOW_LIMIT)
        subject_rows = [r for r in rows if _row_touches_subject(r, subject_id)]
        return self._from_rows(as_of or "now", subject_rows, await self._erasures(tenant_id))

    async def _erasures(self, tenant_id: str) -> ErasureIndex:
        """The tenant's current erasures (tombstones the ledger holds now)."""
        reader = getattr(self._ledger, "list_erasure_records", None)
        if reader is None:  # an injected ledger without the erasure read
            return ErasureIndex()
        return ErasureIndex.from_rows(await reader(tenant_id, ERASURE_REASON))

    # ── Subject-history reconstruction (pure, unit-testable) ───────────────

    @staticmethod
    def _history_from_rows(
        subject_id: str,
        as_of: Optional[str],
        rows: list[dict],
        erased: ErasureIndex = ErasureIndex(),
    ) -> SubjectHistory:
        """Replay subject-scoped rows into a :class:`SubjectHistory`.

        Pure and deterministic: the same rows always produce the same events
        and digest. Node rows carry the subject's vertex supersessions;
        incident edge rows carry adds/revocations.
        """
        vertex_props: Optional[dict[str, Any]] = None
        live_edges: set[tuple[str, str, str]] = set()
        events: list[SubjectEvent] = []
        supersessions = 0
        edge_adds = 0
        edge_revocations = 0

        for row in rows:
            payload = row.get("payload") or {}
            kind = payload.get("kind")
            operation = row.get("operation", "")
            common = dict(
                recorded_at=str(row.get("recorded_at") or ""),
                ledger_offset=int(row.get("ledger_offset") or 0),
                operation=operation,
                aggregate_type=str(row.get("aggregate_type") or ""),
                aggregate_id=str(row.get("aggregate_id") or ""),
                mutation_id=str(row.get("mutation_id") or ""),
                valid_from=row.get("valid_from"),
                source_event_id=(str(row["source_event_id"]) if row.get("source_event_id") else None),
            )

            if kind == "node" and payload.get("vertex_id") == subject_id:
                new_props = dict(payload.get("properties") or {})
                if vertex_props is None:
                    events.append(
                        SubjectEvent(
                            kind="vertex_created",
                            vertex_id=subject_id,
                            changed=_prop_delta({}, new_props) or None,
                            **common,
                        )
                    )
                else:
                    delta = _prop_delta(vertex_props, new_props)
                    supersessions += 1
                    events.append(
                        SubjectEvent(
                            kind="vertex_superseded",
                            vertex_id=subject_id,
                            changed=delta or None,
                            **common,
                        )
                    )
                vertex_props = new_props

            elif kind == "edge" and _row_touches_subject(row, subject_id):
                key = (
                    str(payload["edge_type"]),
                    str(payload["from_vertex_id"]),
                    str(payload["to_vertex_id"]),
                )
                if key in live_edges:
                    # A live edge is never re-added (changes revoke-then-re-add);
                    # a duplicate would be a ledger anomaly — skip the noise.
                    continue
                live_edges.add(key)
                edge_adds += 1
                events.append(
                    SubjectEvent(
                        kind="edge_added",
                        edge_type=key[0],
                        from_vertex_id=key[1],
                        to_vertex_id=key[2],
                        **common,
                    )
                )

            elif _row_is_revocation(row) and _row_touches_subject(row, subject_id):
                key = (
                    str(payload.get("edge_type", "")),
                    str(payload.get("from_vertex_id", "")),
                    str(payload.get("to_vertex_id", "")),
                )
                if key in live_edges:
                    live_edges.remove(key)
                edge_revocations += 1
                events.append(
                    SubjectEvent(
                        kind="edge_revoked",
                        edge_type=key[0] or None,
                        from_vertex_id=key[1] or None,
                        to_vertex_id=key[2] or None,
                        reason=payload.get("reason"),
                        **common,
                    )
                )

        integrity = replay_state(rows).digest
        served_digest = integrity
        redaction: Optional[dict[str, Any]] = None
        if subject_id in erased.vertices:
            if vertex_props is not None:
                vertex_props = structural_properties(vertex_props)
            events = [replace(ev, changed=_redact_delta(ev.changed)) for ev in events]
            served_digest = _view_digest(integrity, REDACTION_POLICY)
            redaction = {"policy": REDACTION_POLICY, "vertices": 1, "edges": 0}

        return SubjectHistory(
            subject_id=subject_id,
            as_of=as_of,
            present=vertex_props is not None,
            vertex=dict(vertex_props) if vertex_props is not None else None,
            first_recorded=events[0].recorded_at if events else None,
            last_recorded=events[-1].recorded_at if events else None,
            event_count=len(events),
            events=tuple(events),
            live_edges=tuple(sorted(live_edges)),
            vertex_supersessions=supersessions,
            incident_edge_adds=edge_adds,
            incident_edge_revocations=edge_revocations,
            digest=served_digest,
            integrity_digest=integrity,
            redaction=redaction,
        )

    @staticmethod
    def corrections_between(then: KnownState, now: KnownState) -> dict[str, Any]:
        """Identity + supersession diff of ``now`` relative to ``then``.

        Pure function over live topology: a revoked edge (still present but
        flagged in the canonical list) reads as removed; a live edge whose
        three-part key persists but whose properties were superseded is
        "changed". Returns added/removed/changed vertex ids and edge keys plus
        live counts — the raw material a ``KNOWN_NOW`` vs ``KNOWN_THEN``
        correction story is built from.
        """
        then_vertices = set(then.state.vertices)
        now_vertices = set(now.state.vertices)
        then_edges = {_edge_identity(e) for e in then.state.edges if _edge_live(e)}
        now_edges = {_edge_identity(e) for e in now.state.edges if _edge_live(e)}

        then_v_props = {
            vid: dict(v.properties) for vid, v in then.state.vertices.items()
        }
        now_v_props = {
            vid: dict(v.properties) for vid, v in now.state.vertices.items()
        }
        then_e_props = {
            _edge_identity(e): dict(e.properties)
            for e in then.state.edges
            if _edge_live(e)
        }
        now_e_props = {
            _edge_identity(e): dict(e.properties)
            for e in now.state.edges
            if _edge_live(e)
        }

        shared_vertices = then_vertices & now_vertices
        changed_vertices = sorted(
            vid
            for vid in shared_vertices
            if _props_changed(then_v_props[vid], now_v_props.get(vid, {}))
        )
        shared_edges = then_edges & now_edges
        changed_edges = sorted(
            key
            for key in shared_edges
            if _props_changed(then_e_props[key], now_e_props.get(key, {}))
        )

        return {
            "added_vertices": sorted(now_vertices - then_vertices),
            "removed_vertices": sorted(then_vertices - now_vertices),
            "changed_vertices": changed_vertices,
            "added_edges": sorted(now_edges - then_edges),
            "removed_edges": sorted(then_edges - now_edges),
            "changed_edges": changed_edges,
            "vertex_count": {"then": len(then_vertices), "now": len(now_vertices)},
            "edge_count": {"then": len(then_edges), "now": len(now_edges)},
        }

    @staticmethod
    def _from_rows(
        as_of: str, rows: list[dict], erased: ErasureIndex = ErasureIndex()
    ) -> KnownState:
        raw = replay_state(rows)
        served, redaction = raw, None
        if erased:
            served, hidden = _redact_state(raw, erased)
            if hidden["vertices"] or hidden["edges"]:
                redaction = {"policy": REDACTION_POLICY, **hidden}
            else:
                served = raw
        return KnownState(
            as_of=as_of,
            state=served,
            row_count=len(rows),
            last_offset=rows[-1].get("ledger_offset") if rows else None,
            integrity_digest=raw.digest,
            redaction=redaction,
            truncated=len(rows) >= _KNOWN_NOW_LIMIT,
        )


__all__ = [
    "ERASURE_REASON",
    "ErasureIndex",
    "GraphHistoryReplay",
    "KnownState",
    "SubjectEvent",
    "SubjectHistory",
    "select_valid_rows",
]

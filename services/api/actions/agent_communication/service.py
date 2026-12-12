"""Agent communication ingest, reads and the audited payload open (WO-15 3.1 / 3.2 / 3.7a).

Observation only: Aether records what agents said to each other and to tools;
it never blocks, relays or answers a message.
"""
from __future__ import annotations

import base64
import dataclasses
import logging
import uuid
from datetime import datetime
from typing import Any, Iterable, Optional

from actions.agent_communication.analysis import analyse, covert_text_signals, review_calibration
from actions.agent_communication.capture import Captured, Rejected
from actions.agent_communication.graph import CommunicationGraphProjector
from actions.agent_communication.renderer import detect_language, render
from actions.agent_communication.resolution import resolve_observation
from actions.agent_communication.retention import DEFAULT_PRESET, body_cutoff, expired, stores_bodies
from actions.agent_communication.translation import TranslationUnavailable, Translator
from actions.agent_communication.store import (
    AgentCommunicationAnalysisRepository,
    AgentCommunicationInterpretationRepository,
    AgentCommunicationObservationRepository,
    AgentCommunicationPayloadRepository,
    observation_row,
)
from shared.agent_communication.contracts import PAYLOAD_PERMISSION
from shared.logger.logger import metrics

logger = logging.getLogger("aether.agent_communication")

DEFAULT_MAX_PAYLOAD_BYTES = 256 * 1024
#: Observations one structural analysis reads (newest first).
ANALYSIS_WINDOW = 5_000


class PayloadUnavailable(LookupError):
    """No stored body for this observation (not captured, oversize, erased or unknown)."""


class AgentCommunicationService:
    def __init__(
        self, *, observations: Optional[AgentCommunicationObservationRepository] = None,
        payloads: Optional[AgentCommunicationPayloadRepository] = None,
        crosswalk_repo: Any = None, max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        audit: Any = None, graph: Optional[CommunicationGraphProjector] = None,
        translator: Optional[Translator] = None,
        interpretations: Optional[AgentCommunicationInterpretationRepository] = None,
        analyses: Optional[AgentCommunicationAnalysisRepository] = None,
        retention_preset: str = DEFAULT_PRESET,
        lifecycle: Any = None,
    ) -> None:
        self.observations = observations or AgentCommunicationObservationRepository()
        self.payloads = payloads or AgentCommunicationPayloadRepository()
        self.crosswalk_repo = crosswalk_repo
        self.max_payload_bytes = max_payload_bytes
        self._audit = audit
        self.graph = graph or CommunicationGraphProjector()
        self.translator = translator or Translator(model_id="")
        self.interpretations = interpretations or AgentCommunicationInterpretationRepository()
        self.analyses = analyses or AgentCommunicationAnalysisRepository()
        stores_bodies(retention_preset)  # validates the preset name
        self.retention_preset = retention_preset
        self._lifecycle = lifecycle

    async def ingest(self, tenant_id: str, captured: Iterable[Captured],
                     rejected: Iterable[Rejected] = (), *, source: str) -> dict[str, Any]:
        from tenancy.surfaces.assignment import assign_observed, registry_for_ingestion

        registry = await registry_for_ingestion(tenant_id)
        cache: dict[str, dict[str, Any]] = {}
        stored: list[str] = []
        duplicate: list[str] = []
        repaired: list[str] = []
        graph: dict[str, dict[str, Any]] = {}
        for item in captured:
            obs = item.observation
            if obs.tenant_id != tenant_id:
                raise ValueError("captured observation belongs to another tenant")
            payload = item.payload
            if payload is not None and len(payload) > self.max_payload_bytes:
                # The fingerprint keeps the shape of an oversize body; the body itself is not kept.
                obs = dataclasses.replace(obs, decode_state="not_captured",
                                          opaque_reason="outside_capture_coverage", language=None,
                                          language_confidence=None)
                payload = None
            covert = None
            if payload is not None and obs.payload_kind == "natural_language" and obs.decode_state == "decoded":
                text = payload.decode("utf-8", errors="replace")
                guess = detect_language(text)
                if guess.language is not None:
                    obs = dataclasses.replace(obs, language=guess.language, language_confidence=guess.confidence)
                covert = covert_text_signals(text)
            if payload is not None and not stores_bodies(self.retention_preset):
                payload = None  # metadata_only: signals were taken above; the body is not kept
            surface = None
            if item.observed_identifiers:
                surface = assign_observed(registry, item.observed_identifiers, at=obs.occurred_at,
                                          environment=item.environment, path="agent_communication")
                if surface and surface.get("status") == "resolved" and surface.get("id"):
                    obs = dataclasses.replace(obs, tenant_surface_id=surface["id"])
            resolution = await resolve_observation(obs, repo=self.crosswalk_repo, cache=cache)
            row = observation_row(obs, fingerprint=item.fingerprint, resolution=resolution,
                                  tenant_surface=surface, payload_stored=payload is not None,
                                  resource_operation=item.resource_operation, covert_signals=covert)
            if not await self.observations.save(row):
                # A retry of an ingest that failed after the row was written but
                # before its body was: put the same body back (digest must match).
                if payload is not None and await self._restore_missing_body(tenant_id, obs, row, payload):
                    repaired.append(obs.observation_id)
                duplicate.append(obs.observation_id)
                continue
            if payload is not None:
                await self.payloads.save(obs, payload)
            stored.append(obs.observation_id)
            try:
                graph[obs.observation_id] = await self.graph.project(row)
            except Exception as exc:  # noqa: BLE001 — the observation stays stored; the failure is reported
                logger.warning("agent_communication_graph_failed tenant=%s: %s", tenant_id, exc)
                graph[obs.observation_id] = {"status": "failed", "edges": 0}
            metrics.increment("agent_communication_observations_total", labels={
                "tenant_id": tenant_id, "transport": obs.transport, "channel": obs.channel,
                "decode_state": obs.decode_state, "source": source})
        rejected = list(rejected)
        if rejected:
            metrics.increment("agent_communication_rejected_total",
                              labels={"tenant_id": tenant_id, "source": source}, value=len(rejected))
        return {
            "stored": stored,
            "duplicate": duplicate,
            "bodies_restored": repaired,
            "graph": graph,
            "rejected": [{"index": r.index, "reason": r.reason} for r in rejected],
        }

    async def _restore_missing_body(self, tenant_id: str, obs: Any, row: dict[str, Any], payload: bytes) -> bool:
        existing = await self.observations.get(tenant_id, obs.observation_id)
        if not existing or not existing.get("payload_stored"):
            return False  # never captured, or deliberately expired / erased
        if existing.get("payload_digest") != row.get("payload_digest"):
            return False  # a different body under the same id is not ours to write
        if await self.payloads.find_by_id(self.payloads.row_id(tenant_id, obs.observation_id)):
            return False
        await self.payloads.save(obs, payload)
        return True

    async def list(self, tenant_id: str, *, filters: Optional[dict[str, Any]] = None,
                   limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        return await self.observations.list_for_tenant(tenant_id, filters=filters, limit=limit, offset=offset)

    async def get(self, tenant_id: str, observation_id: str) -> Optional[dict[str, Any]]:
        return await self.observations.get(tenant_id, observation_id)

    async def record_payload_access(self, *, tenant_id: str, actor_id: str, observation_id: str,
                                    outcome: str, reason: Optional[str] = None, action: str = "open") -> None:
        """Every body access (open, render, translate) — allowed, blocked or failed — goes to the audit ledger."""
        try:
            audit = self._audit
            if audit is None:
                from governance.security.audit_ledger import AuditLedger

                audit = AuditLedger()
            await audit.record(
                actor_id=actor_id, actor_type="tenant_user", event_type="agent_payload_open",
                resource_type="agent_communication_payload", action=action, outcome=outcome,
                tenant_id=tenant_id, resource_id=observation_id,
                metadata={"permission": PAYLOAD_PERMISSION, **({"reason": reason} if reason else {})},
            )
        except Exception as exc:  # noqa: BLE001 — a failed audit write fails the open, below
            logger.error("agent_payload_audit_failed tenant=%s: %s", tenant_id, exc)
            raise

    async def open_payload(self, tenant_id: str, observation_id: str, *, actor_id: str) -> dict[str, Any]:
        """The stored body for one observation. The audit entry is written before the body is returned."""
        row = await self.observations.get(tenant_id, observation_id)
        body = await self.payloads.get_body(tenant_id, observation_id) if row else None
        if row is None or body is None:
            await self.record_payload_access(tenant_id=tenant_id, actor_id=actor_id,
                                             observation_id=observation_id, outcome="failed",
                                             reason="payload_unavailable")
            raise PayloadUnavailable(observation_id)
        await self.record_payload_access(tenant_id=tenant_id, actor_id=actor_id,
                                         observation_id=observation_id, outcome="allowed")
        out: dict[str, Any] = {
            "observation_id": observation_id,
            "layer": "source_evidence",
            "payload_digest": row.get("payload_digest"),
            "payload_kind": row.get("payload_kind"),
            "decode_state": row.get("decode_state"),
            "length_bytes": len(body),
            "payload_base64": base64.b64encode(body).decode("ascii"),
        }
        if row.get("decode_state") == "decoded" and row.get("payload_kind") in ("natural_language", "code", "math",
                                                                                "structured"):
            try:
                out["payload_text"] = body.decode("utf-8")
            except UnicodeDecodeError:
                pass
        return out


    async def _body_for(self, tenant_id: str, observation_id: str, *, actor_id: str,
                        action: str) -> tuple[dict[str, Any], bytes]:
        row = await self.observations.get(tenant_id, observation_id)
        body = await self.payloads.get_body(tenant_id, observation_id) if row else None
        if row is None or body is None:
            await self.record_payload_access(tenant_id=tenant_id, actor_id=actor_id, observation_id=observation_id,
                                             outcome="failed", reason="payload_unavailable", action=action)
            raise PayloadUnavailable(observation_id)
        return row, body

    async def render(self, tenant_id: str, observation_id: str, *, actor_id: str,
                     target_language: Optional[str] = None) -> dict[str, Any]:
        """The three layers, kept apart. A translation is shown only when already cached; never computed here."""
        row, body = await self._body_for(tenant_id, observation_id, actor_id=actor_id, action="render")
        await self.record_payload_access(tenant_id=tenant_id, actor_id=actor_id, observation_id=observation_id,
                                         outcome="allowed", action="render")
        cached = None
        if target_language and row.get("payload_digest"):
            hit = await self.translator.cache.get(tenant_id, row["payload_digest"], target_language)
            if hit is not None:
                # Shown for this observation, so erasing its subject must reach
                # the translation too (erasure follows ``observation_ids``).
                hit = (await self.translator.cache.remember_use(hit, observation_id)) or hit
                cached = {k: hit.get(k) for k in ("target_language", "method", "model_version", "uncertain",
                                                  "layer", "text", "translated_at")}
        interpretations = await self.interpretations.for_observation(tenant_id, observation_id)
        return render(row, body, translation=cached, interpretations=interpretations)

    async def translate(self, tenant_id: str, observation_id: str, *, actor_id: str,
                        target_language: str) -> dict[str, Any]:
        row, body = await self._body_for(tenant_id, observation_id, actor_id=actor_id, action="translate")
        decoded = render(row, body)["decoded_content"]
        if decoded.get("text") is None:
            await self.record_payload_access(tenant_id=tenant_id, actor_id=actor_id, observation_id=observation_id,
                                             outcome="failed", reason="nothing_decoded", action="translate")
            raise TranslationUnavailable("nothing_decoded")
        await self.record_payload_access(tenant_id=tenant_id, actor_id=actor_id, observation_id=observation_id,
                                         outcome="allowed", action="translate")
        return await self.translator.translate(
            row, decoded["text"], target_language=target_language, source_language=decoded.get("language"),
            source_confidence=float(decoded.get("language_confidence") or 0.0))


    # ── Structural analysis, review and retention (3.5 / 3.7b) ──────────────

    async def analyse(self, tenant_id: str, *, window: int = ANALYSIS_WINDOW) -> dict[str, Any]:
        """Analyse the newest ``window`` observations; store interpretations and the snapshot."""
        rows = await self.observations.list_for_tenant(tenant_id, limit=window)
        reviewed = [r for r in await self.interpretations.list_for_tenant(tenant_id) if r.get("reviews")]
        result = analyse(rows, calibration=review_calibration(reviewed))
        run_id = "acrun_" + uuid.uuid4().hex[:20]
        saved = await self.interpretations.save_all(tenant_id, result.interpretations, run_id=run_id)
        snapshot = {
            "analysis_run_id": run_id, "observation_ids_read": len(rows), "window": window,
            "truncated": len(rows) >= window, "swarms": result.swarms, "dark_channels": result.dark_channels,
            "language_mix": result.language_mix, "contacts": result.contacts, "stats": result.stats,
            "interpretation_ids": [i["interpretation_id"] for i in result.interpretations],
            # Every observation the snapshot cites, so erasing one removes the snapshot.
            "cited_observation_ids": result.lineage(),
        }
        await self.analyses.replace(tenant_id, snapshot)
        off_roster = [c for c in result.contacts if c["off_roster"]]
        if off_roster:
            metrics.increment("agent_communication_off_roster_contacts_total",
                              labels={"tenant_id": tenant_id}, value=len(off_roster))
        return {**snapshot, "interpretations_saved": saved}

    async def latest_analysis(self, tenant_id: str) -> Optional[dict[str, Any]]:
        return await self.analyses.latest(tenant_id)

    async def list_interpretations(self, tenant_id: str, *, method: Optional[str] = None,
                                   review_state: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
        rows = await self.interpretations.list_for_tenant(tenant_id)
        rows = [r for r in rows if (method is None or r.get("method") == method)
                and (review_state is None or r.get("review_state") == review_state)]
        rows.sort(key=lambda r: (-float(r.get("confidence") or 0), r.get("interpretation_id", "")))
        return rows[:limit]

    async def review_interpretation(self, tenant_id: str, interpretation_id: str, *, verdict: str,
                                    reviewer: str, note: Optional[str] = None) -> dict[str, Any]:
        row = await self.interpretations.review(tenant_id, interpretation_id, verdict=verdict,
                                                reviewer=reviewer, note=note)
        metrics.increment("agent_communication_interpretation_reviews_total",
                          labels={"tenant_id": tenant_id, "method": row.get("method", ""), "verdict": verdict})
        return row

    @property
    def lifecycle(self) -> Any:
        if self._lifecycle is None:
            from shared.storage.lifecycle import StorageLifecycle  # lazy

            self._lifecycle = StorageLifecycle()
        return self._lifecycle

    async def _retention_holds(self, tenant_id: str) -> list[dict[str, Any]]:
        """Every active legal hold that could cover a body or a translation."""
        repo = self.lifecycle.hold_repo
        out: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = await repo.find_many(filters={"tenant_id": tenant_id, "status": "active"},
                                        limit=_HOLD_PAGE, offset=offset)
            out.extend(h for h in page if h.get("tenant_id") == tenant_id and h.get("status") == "active"
                       and (h.get("resource_type") or "") in _HELD_RESOURCES)
            if len(page) < _HOLD_PAGE:
                return out
            offset += _HOLD_PAGE

    async def _translation_hold(self, tenant_id: str, holds: list[dict[str, Any]],
                                row: dict[str, Any]) -> Optional[dict[str, Any]]:
        """A hold covering the translations of ``row``'s digest, checked against
        every observation that shares it (and every one in a cached translation's
        lineage): deletion removes the digest's translations for all of them."""
        hold = _covering_hold(holds, TRANSLATIONS_RESOURCE, row)
        digest = row.get("payload_digest")
        if hold is not None or not digest or not any(
                (h.get("resource_type") or "") in ("", TRANSLATIONS_RESOURCE) for h in holds):
            return hold
        linked: set[str] = set()
        for cached in await self.translator.cache.find_many(
                filters={"tenant_id": tenant_id, "payload_digest": digest}, limit=_HOLD_PAGE):
            if cached.get("tenant_id") == tenant_id:
                linked.update(str(i) for i in cached.get("observation_ids") or [])
        offset = 0
        while True:
            page = await self.observations.find_many(
                filters={"tenant_id": tenant_id, "payload_digest": digest}, limit=_HOLD_PAGE, offset=offset)
            for other in page:
                if other.get("tenant_id") != tenant_id:
                    continue
                linked.discard(str(other.get("observation_id")))
                found = _covering_hold(holds, TRANSLATIONS_RESOURCE, other)
                if found is not None:
                    return found
            if len(page) < _HOLD_PAGE:
                break
            offset += _HOLD_PAGE
        for observation_id in sorted(linked):
            other = await self.observations.get(tenant_id, observation_id)
            if other is not None:
                found = _covering_hold(holds, TRANSLATIONS_RESOURCE, other)
                if found is not None:
                    return found
        return None

    async def apply_retention(self, tenant_id: str, *, now: Optional[datetime] = None,
                              batch: int = 500, max_rows: int = 50_000, cursor: int = 0,
                              translation_cursor: int = 0) -> dict[str, Any]:
        """Delete bodies (and their cached translations) older than the preset allows.

        Only rows that still hold a body are read (``payload_stored`` true), in
        a stable order. An expired row drops out of that set as its body goes,
        so ``cursor`` counts only the rows kept; an incomplete sweep returns the
        cursor to resume from, and a fresh sweep never rereads cleared rows.

        Active legal holds are honoured. A hold on ``agent_communication_payloads``
        (or a tenant-wide hold) keeps the body, and the row stays marked as
        holding it; a hold on ``agent_communication_translations`` keeps the
        cached translations. A subject-scoped hold covers every row that names
        the subject anywhere, as erasure matches it. Translations are shared by
        digest, so a translation hold on any observation with the same digest
        (or in the translation's lineage) keeps them for all. Held rows are counted in
        the report, never silently skipped.

        A row whose body expired while its translations were held is marked
        ``translations_pending``; every sweep revisits those rows (after the
        body pass, with ``translation_cursor`` counting the ones still held)
        and deletes the translations once no hold covers them.
        """
        cutoff = body_cutoff(self.retention_preset, now)
        holds = await self._retention_holds(tenant_id)
        deleted = translations = scanned = held_bodies = held_translations = 0
        hold_ids: set[str] = set()
        handled: set[str] = set()  # rows this sweep already decided
        kept = max(0, int(cursor))
        exhausted = False
        while scanned < max_rows:
            want = min(batch, max_rows - scanned)
            rows = await self.observations.find_many(
                filters={"tenant_id": tenant_id, "payload_stored": True}, limit=want,
                offset=kept, sort_by="created_at", sort_order="asc")
            exhausted = len(rows) < want
            rows = [r for r in rows if r.get("tenant_id") == tenant_id]
            if not rows:
                exhausted = True
                break
            scanned += len(rows)
            for row in rows:
                if not expired(row, cutoff):
                    kept += 1
                    continue
                handled.add(str(row["observation_id"]))
                body_hold = _covering_hold(holds, PAYLOADS_RESOURCE, row)
                translation_hold = await self._translation_hold(tenant_id, holds, row)
                if translation_hold is not None and row.get("payload_digest"):
                    held_translations += 1
                    hold_ids.add(str(translation_hold.get("hold_id")))
                elif row.get("payload_digest"):
                    translations += await self.translator.cache.delete_for_tenant_where(
                        tenant_id, "payload_digest", [row["payload_digest"]])
                if body_hold is not None:
                    held_bodies += 1
                    hold_ids.add(str(body_hold.get("hold_id")))
                    kept += 1
                    continue
                if await self.payloads.delete_body(tenant_id, row["observation_id"]):
                    deleted += 1
                await self.observations.update(
                    self.observations.row_id(tenant_id, row["observation_id"]),
                    {"payload_stored": False, "payload_retention": "expired_by_preset",
                     "translations_pending": translation_hold is not None and bool(row.get("payload_digest"))})
            if exhausted:
                break
        # Translations kept by a hold after their body expired.
        still_held = max(0, int(translation_cursor))
        pending_done = False
        while scanned < max_rows:
            want = min(batch, max_rows - scanned)
            rows = await self.observations.find_many(
                filters={"tenant_id": tenant_id, "translations_pending": True}, limit=want,
                offset=still_held, sort_by="created_at", sort_order="asc")
            pending_done = len(rows) < want
            rows = [r for r in rows if r.get("tenant_id") == tenant_id]
            if not rows:
                pending_done = True
                break
            scanned += len(rows)
            for row in rows:
                hold = await self._translation_hold(tenant_id, holds, row)
                if hold is not None:
                    if str(row["observation_id"]) not in handled:
                        held_translations += 1
                    hold_ids.add(str(hold.get("hold_id")))
                    still_held += 1
                    continue
                if row.get("payload_digest"):
                    translations += await self.translator.cache.delete_for_tenant_where(
                        tenant_id, "payload_digest", [row["payload_digest"]])
                await self.observations.update(
                    self.observations.row_id(tenant_id, row["observation_id"]), {"translations_pending": False})
            if pending_done:
                break
        complete = exhausted and pending_done
        return {"preset": self.retention_preset, "cutoff": cutoff.isoformat(), "scanned": scanned,
                "bodies_deleted": deleted, "translations_deleted": translations,
                "bodies_held": held_bodies, "translations_held": held_translations,
                "legal_holds": sorted(hold_ids), "complete": complete,
                "cursor": None if complete else kept,
                "translation_cursor": None if complete else (still_held if exhausted else 0)}


PAYLOADS_RESOURCE = "agent_communication_payloads"
TRANSLATIONS_RESOURCE = "agent_communication_translations"
_HELD_RESOURCES = frozenset({"", PAYLOADS_RESOURCE, TRANSLATIONS_RESOURCE})
_HOLD_PAGE = 500


def _mentions(value: Any, ref: str) -> bool:
    if isinstance(value, str):
        return value == ref
    if isinstance(value, dict):
        return any(_mentions(v, ref) for v in value.values())
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_mentions(v, ref) for v in value)
    return False


def _covering_hold(holds: list[dict[str, Any]], resource_type: str,
                   row: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The first hold on ``resource_type`` (or tenant-wide) that covers the row."""
    for hold in holds:
        if (hold.get("resource_type") or "") not in ("", resource_type):
            continue
        subject = hold.get("subject_ref") or ""
        if not subject or _mentions(row, subject):
            return hold
    return None


__all__ = ["AgentCommunicationService", "DEFAULT_MAX_PAYLOAD_BYTES", "PayloadUnavailable"]

"""Agent communication ingest, reads and the audited payload open (WO-15 3.1 / 3.2 / 3.7a).

Observation only: Aether records what agents said to each other and to tools;
it never blocks, relays or answers a message.
"""
from __future__ import annotations

import base64
import dataclasses
import logging
from typing import Any, Iterable, Optional

from actions.agent_communication.capture import Captured, Rejected
from actions.agent_communication.graph import CommunicationGraphProjector
from actions.agent_communication.renderer import detect_language, render
from actions.agent_communication.resolution import resolve_observation
from actions.agent_communication.translation import TranslationUnavailable, Translator
from actions.agent_communication.store import (
    AgentCommunicationObservationRepository,
    AgentCommunicationPayloadRepository,
    observation_row,
)
from shared.agent_communication.contracts import PAYLOAD_PERMISSION
from shared.logger.logger import metrics

logger = logging.getLogger("aether.agent_communication")

DEFAULT_MAX_PAYLOAD_BYTES = 256 * 1024


class PayloadUnavailable(LookupError):
    """No stored body for this observation (not captured, oversize, erased or unknown)."""


class AgentCommunicationService:
    def __init__(
        self, *, observations: Optional[AgentCommunicationObservationRepository] = None,
        payloads: Optional[AgentCommunicationPayloadRepository] = None,
        crosswalk_repo: Any = None, max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        audit: Any = None, graph: Optional[CommunicationGraphProjector] = None,
        translator: Optional[Translator] = None,
    ) -> None:
        self.observations = observations or AgentCommunicationObservationRepository()
        self.payloads = payloads or AgentCommunicationPayloadRepository()
        self.crosswalk_repo = crosswalk_repo
        self.max_payload_bytes = max_payload_bytes
        self._audit = audit
        self.graph = graph or CommunicationGraphProjector()
        self.translator = translator or Translator(model_id="")

    async def ingest(self, tenant_id: str, captured: Iterable[Captured],
                     rejected: Iterable[Rejected] = (), *, source: str) -> dict[str, Any]:
        from tenancy.surfaces.assignment import assign_observed, registry_for_ingestion

        registry = await registry_for_ingestion(tenant_id)
        cache: dict[str, dict[str, Any]] = {}
        stored: list[str] = []
        duplicate: list[str] = []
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
            if payload is not None and obs.payload_kind == "natural_language" and obs.decode_state == "decoded":
                guess = detect_language(payload.decode("utf-8", errors="replace"))
                if guess.language is not None:
                    obs = dataclasses.replace(obs, language=guess.language, language_confidence=guess.confidence)
            surface = None
            if item.observed_identifiers:
                surface = assign_observed(registry, item.observed_identifiers, at=obs.occurred_at,
                                          environment=item.environment, path="agent_communication")
                if surface and surface.get("status") == "resolved" and surface.get("id"):
                    obs = dataclasses.replace(obs, tenant_surface_id=surface["id"])
            resolution = await resolve_observation(obs, repo=self.crosswalk_repo, cache=cache)
            row = observation_row(obs, fingerprint=item.fingerprint, resolution=resolution,
                                  tenant_surface=surface, payload_stored=payload is not None,
                                  resource_operation=item.resource_operation)
            if not await self.observations.save(row):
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
            "graph": graph,
            "rejected": [{"index": r.index, "reason": r.reason} for r in rejected],
        }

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
                cached = {k: hit.get(k) for k in ("target_language", "method", "model_version", "uncertain",
                                                  "layer", "text", "translated_at")}
        return render(row, body, translation=cached, interpretations=row.get("interpretations") or [])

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


__all__ = ["AgentCommunicationService", "DEFAULT_MAX_PAYLOAD_BYTES", "PayloadUnavailable"]

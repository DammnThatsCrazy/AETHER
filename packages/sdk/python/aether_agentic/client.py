"""Dependency-free canonical intake. Use one client per device/session."""
from __future__ import annotations

import http.client
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping
from urllib.parse import urlsplit

from .agentic import AGENT_BEHAVIOR_EVENT_TYPES, AgentEventEnvelope, _CONTENT_KEYS
from .generated_purposes import EVENT_PURPOSES, PURPOSES
from .ingestion import BatchHealth, parse_batch_health


# Mirrors the intake EventContext. Reject malformed context before a single
# invalid envelope can cause an HTTP 422 for the entire queued batch.
_CONTEXT_TYPES = {
    **dict.fromkeys((
        'library', 'page', 'device', 'os', 'network', 'consent', 'campaign', 'fingerprint',
        'journey', 'requestEvidence', 'agentProtocol', 'provenance', 'semantic', 'trafficSource',
        'acquisitionEvidence', 'privacy', 'sampling', 'sequence', 'application', 'operatingSystem',
        'semanticInput', 'semanticHints', 'dataQuality', 'correlation', 'agentDeployment',
        'agent_deployment', 'actor_context', 'authority_context', 'execution_context',
        'protocol_context',
    ), dict),
    **dict.fromkeys((
        'locale', 'timezone', 'timeZoneSource', 'clockSource', 'userAgent', 'ip', 'tenantId',
        'orgId', 'actorId', 'actorKind', 'beneficiaryActorId', 'delegationId', 'rewardCampaignId',
        'rewardRuleId', 'rewardIdempotencyKey', 'rewardWalletAddress', 'attributionResultId',
        'fraudDecisionId', 'consentSnapshotId', 'schemaVersion', 'surface', 'correlationId',
        'causationId', 'traceId',
    ), str),
    **dict.fromkeys((
        'utcOffsetMinutes',
    ), int),
    **dict.fromkeys((
        'delegationScope', 'identitySignals',
    ), list[str]),
    **dict.fromkeys((
        'identityConfidence',
    ), float),
    **dict.fromkeys((
        'impressions',
    ), list[dict]),
}


def _validate_context(context: Mapping[str, Any]) -> None:
    for key, value in context.items():
        expected = _CONTEXT_TYPES.get(key)
        if expected is None:
            raise ValueError(f"unsupported event context field: {key}")
        if value is None:
            continue
        if expected in (list[str], list[dict]):
            item_type = str if expected == list[str] else dict
            valid = isinstance(value, list) and all(isinstance(item, item_type) for item in value)
        elif expected is float:
            valid = type(value) in (int, float)
        else:
            valid = isinstance(value, expected)
        if not valid:
            raise ValueError(f"invalid event context field: {key}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class IngestionError(Exception):
    """The server did not confirm delivery. Pending items remain queued."""


def _purposes(values: Iterable[str]) -> list[str]:
    keys = sorted(set(values))
    if not keys or not PURPOSES.issuperset(keys):
        raise ValueError("expected one or more registered consent purposes")
    return keys


class IngestionClient:
    """Queue bounded batches; flush on size, interval, explicit flush or context exit.

    Initial consent describes existing choices, never evidence of new grants.
    Only grant()/revoke() request new anonymous device receipts.
    """

    def __init__(
        self, endpoint: str, api_key: str, *, anonymous_id: str, site_id: str | None = None,
        session_id: str | None = None, consent: Mapping[str, bool] | None = None,
        batch_size: int = 50, max_queue: int = 1000, flush_interval: float = 5,
        timeout: float = 10, retries: int = 2,
    ):
        url = urlsplit(endpoint)
        local = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if (not url.hostname or url.username is not None or url.query or url.fragment
                or not (url.scheme == "https" or (local and url.scheme == "http"))):
            raise ValueError("use an HTTPS endpoint or local HTTP test server")
        if not api_key.strip() or not anonymous_id.strip() or (api_key.startswith("pk_") and not site_id):
            raise ValueError("API key, anonymous id and publishable key site binding required")
        if len(anonymous_id) > 256 or (session_id is not None and (
            not session_id.strip() or len(session_id) > 256
        )):
            raise ValueError("invalid device or session id")
        if not 1 <= batch_size <= min(max_queue, 500) or flush_interval < 0 or timeout <= 0 or retries < 0:
            raise ValueError("invalid ingestion limits")
        if consent and (not PURPOSES.issuperset(consent) or any(type(v) is not bool for v in consent.values())):
            raise ValueError("invalid consent state")
        self._url, self._timeout, self._retries = url, timeout, retries
        self._headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        if site_id:
            self._headers["X-Aether-Site"] = site_id
        self._anonymous = anonymous_id
        self._session = session_id or str(uuid.uuid4())
        self._batch_size, self._limit, self._interval = batch_size, max_queue, flush_interval
        self._consent = dict(consent or {})
        self._events: list[dict] = []
        self._decisions: list[dict] = []
        self._sequence = self._dropped = 0
        self._timer: threading.Timer | None = None
        self._lock = threading.RLock()
        self._closed = False
        self.last_error: IngestionError | None = None
        self.last_response: dict | None = None
        self.last_health = BatchHealth()

    def _schedule(self) -> None:
        if not self._closed and self._interval and self._timer is None:
            self._timer = threading.Timer(self._interval, self._tick)
            self._timer.daemon = True
            self._timer.start()

    def _tick(self) -> None:
        with self._lock:
            self._timer = None
            if not self._closed and (self._events or self._decisions):
                try:
                    self.flush()
                except IngestionError:
                    # Report the failure and retain the batch for the next tick.
                    self._schedule()

    def _post(self, path: str, payload: dict) -> dict:
        # http.client never follows redirects with the bearer credential.
        connection = (http.client.HTTPSConnection if self._url.scheme == "https"
                      else http.client.HTTPConnection)
        body = json.dumps(payload, allow_nan=False).encode()
        for attempt in range(self._retries + 1):
            conn = connection(self._url.hostname, self._url.port, timeout=self._timeout)
            try:
                conn.request("POST", self._url.path.rstrip("/") + path, body, self._headers)
                response = conn.getresponse()
                status = response.status
                if 200 <= status < 300:
                    result = json.loads(response.read())
                    if isinstance(result, dict):
                        return result
                elif status != 429 and status < 500:
                    raise IngestionError(f"{path} refused (HTTP {status})")
            except (OSError, http.client.HTTPException, ValueError):
                pass
            finally:
                conn.close()
            if attempt < self._retries:
                time.sleep(min(0.2 * 2**attempt, 5))
        raise IngestionError(f"{path} delivery unconfirmed")

    def _choice(self, purposes: Iterable[str], granted: bool) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("client closed")
            keys = _purposes(purposes)
            self._consent.update(dict.fromkeys(keys, granted))
            # A later grant cannot resurrect an event discarded on withdrawal.
            if not granted:
                kept = [e for e in self._events if not set(keys).intersection(EVENT_PURPOSES[e["type"]])]
                self._dropped += len(self._events) - len(kept)
                self._events = kept
            self._decisions.append({
                "snapshot_id": str(uuid.uuid4()), "sdk_decision_at": _now(),
                "anonymous_id": self._anonymous, "purposes": keys, "granted": granted,
                "mode": "opt_in", "source": "python_sdk",
            })
            self.flush()

    def grant(self, purposes: Iterable[str]) -> None:
        self._choice(purposes, True)

    def revoke(self, purposes: Iterable[str]) -> None:
        self._choice(purposes, False)

    def track(self, name: str, properties: Mapping[str, Any] | None = None, **kwargs) -> str | None:
        if not name.strip():
            raise ValueError("event name required")
        return self.observe("track", {**(properties or {}), "event": name}, **kwargs)

    def enqueue(self, event: Mapping[str, Any]) -> str | None:
        """Submit a prebuilt batch event, retaining its identity and occurrence time."""
        if event.get("anonymousId") != self._anonymous or event.get("sessionId") != self._session:
            raise ValueError("event belongs to a different device or session")
        if not event.get("id") or not event.get("timestamp"):
            raise ValueError("prebuilt event requires id and timestamp")
        return self.observe(
            event["type"], event.get("properties"), event_id=event["id"],
            timestamp=event["timestamp"], user_id=event.get("userId"), context=event.get("context"),
        )

    def observe(
        self, kind: str | AgentEventEnvelope, properties: Mapping[str, Any] | None = None, *,
        event_id: str | None = None, user_id: str | None = None,
        context: Mapping[str, Any] | None = None, timestamp: str | None = None,
    ) -> str | None:
        with self._lock:
            if self._closed:
                raise RuntimeError("client closed")
            if isinstance(kind, AgentEventEnvelope):
                if properties is not None:
                    raise ValueError("pass an envelope or properties, not both")
                data = kind.to_dict()
                kind = data.pop("event_name")
                data.pop("tenant_id")
                context = {**data.pop("context", {}), **(context or {})}
                properties = data
            if kind not in EVENT_PURPOSES:
                raise ValueError("event type is not SDK-emittable")
            if event_id is not None and (not event_id.strip() or len(event_id) > 128):
                raise ValueError("invalid event id")
            if timestamp is not None:
                datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if user_id and len(user_id) > 256:
                raise ValueError("invalid user id")
            if kind in AGENT_BEHAVIOR_EVENT_TYPES and _CONTENT_KEYS.intersection(properties or {}):
                raise ValueError("agent behavior events cannot contain content")
            if (properties or {}).get("execution_by_aether") is True:
                raise ValueError("execution_by_aether must be false")
            snapshot = (context or {}).get("consent", self._consent)
            if not isinstance(snapshot, Mapping) or any(
                self._consent.get(p) is not True or snapshot.get(p) is not True
                for p in EVENT_PURPOSES[kind]
            ):
                self._dropped += 1
                return None
            if len(self._events) >= self._limit:
                raise BufferError("ingestion queue full")
            event = {
                "id": event_id or str(uuid.uuid4()), "type": kind, "timestamp": timestamp or _now(),
                "anonymousId": self._anonymous, "sessionId": self._session,
                "properties": dict(properties or {}),
                "context": {**(context or {}), "surface": "server", "schemaVersion": "1.0.0",
                            "library": {"name": "@aether/python", "version": "0.1.0-alpha.0"},
                            "sequence": {"event": self._sequence}, "consent": dict(snapshot)},
            }
            if user_id:
                event["userId"] = user_id
            # Freeze caller-owned nested values and reject invalid JSON before enqueue.
            frozen = json.loads(json.dumps(event, allow_nan=False))
            _validate_context(frozen["context"])
            self._events.append(frozen)
            self._sequence += 1
            self._schedule()
            if len(self._events) >= self._batch_size:
                self.flush()
            return event["id"]

    def flush(self) -> BatchHealth:
        with self._lock:
            accepted = duplicate = rejected = 0
            try:
                while self._decisions:
                    receipt = self._post("/v1/consent/records", self._decisions[0])
                    data = receipt.get("data")
                    ids = data.get("authoritative_receipt_ids") if isinstance(data, dict) else None
                    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
                        raise IngestionError("consent receipt unconfirmed")
                    self._decisions.pop(0)
                while self._events:
                    batch = self._events[:self._batch_size]
                    result = self._post("/v1/batch", {
                        "batch": batch, "sentAt": _now(),
                        "consents": [p for p, allowed in self._consent.items() if allowed],
                    })
                    counts = parse_batch_health(result)
                    numbers = (counts.accepted, counts.duplicate, counts.rejected)
                    if min(numbers) < 0 or sum(numbers) != len(batch):
                        raise IngestionError("batch counts unconfirmed")
                    self.last_response = result
                    accepted += counts.accepted
                    duplicate += counts.duplicate
                    rejected += counts.rejected
                    del self._events[:len(batch)]
                self.last_error = None
            except IngestionError as error:
                self.last_error = error
                self._schedule()
                raise
            finally:
                self.last_health = BatchHealth(accepted, duplicate, rejected, self._dropped, len(self._events))
                self._dropped = 0
            return self.last_health

    def close(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._closed = True
            self.flush()

    def __enter__(self) -> IngestionClient:
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

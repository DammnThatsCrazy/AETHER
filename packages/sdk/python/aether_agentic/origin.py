"""Origin reporting: who started a piece of agent work, how it ran, which model
answered, which requests it made, and what they changed.

Each step is one record, linked to the step before it, sent to
``POST /v1/observability/agent/origins/records``. Wrap the calls your agent makes
in ``run.call(...)`` and the chain is reported for you, with Aether's own receipt
attached when the answer carried one::

    origins = OriginReporter(endpoint, api_key, namespace="shop-bot/prod-1")
    run = origins.start(issuer="https://idp.example", producer="shop-bot", trigger_kind="schedule")
    answer, entry = run.call(lambda request_id: order(request_id), destination="shop", protocol="https")
    run.effect(entry, resource_namespace="shop:orders", object_id=answer.id, result="created")
    origins.flush()

Nothing here decides anything: a report that cannot be sent waits, and never
fails the work itself. No prompts, answers or arguments are taken. ``flush`` does
network calls and blocks; call it from a thread when that matters.

The Node twin is ``packages/sdk/server/src/origin.ts``; both make the records in
``tests/fixtures/origin/reporter-v1.json``.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Optional, TypeVar

_PATH = "/v1/observability/agent/origins/records"
#: An unsent record waits; past this many, the oldest is dropped and counted.
MAX_WAITING = 10_000
#: No answer, a busy server or a key that is not accepted yet: the record is still good.
_TRY_LATER = frozenset({0, 401, 403, 404, 408, 429})

#: The destination of a request to Aether itself. A receipt confirms only the caller of that destination.
AETHER_API = "aether-api"

T = TypeVar("T")


def origin_record_id(namespace: str, run_id: str, kind: str, *local: Any) -> str:
    """The same step always has the same ID, so sending it twice is one step."""
    text = "\x1f".join([namespace, run_id, kind, *(str(part) for part in local)])
    return f"{kind}.{hashlib.sha256(text.encode('utf-8')).hexdigest()[:40]}"


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


def _read_answer(value: Any) -> tuple[Optional[str], Optional[str], str]:
    """Reads only what an answer says about itself: request ID, receipt, and whether it was refused."""
    headers = _field(value, "headers")
    lower = {str(k).lower(): v for k, v in headers.items()} if hasattr(headers, "items") else {}
    interaction = _field(value, "interaction")
    if interaction is None:
        interaction = _field(_field(value, "structuredContent"), "interaction")
    status = _field(value, "status_code")
    if status is None:
        status = _field(value, "status")
    refused = (isinstance(status, int) and status >= 400) or _field(value, "isError") is True
    request_id = (lower.get("x-correlation-id") or lower.get("x-request-id")
                  or _field(interaction, "api_request_id") or _field(interaction, "request_id"))
    receipt = lower.get("x-aether-origin-receipt") or _field(interaction, "origin_receipt")
    return request_id, receipt, "rejected" if refused else "accepted"


def _post(url: str, api_key: str, body: bytes, timeout: float) -> int:
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {api_key}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:  # noqa: S310 - the caller's own endpoint
            return int(answer.status)
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:  # noqa: BLE001 - no answer: the record waits
        return 0


class OriginRun:
    """One run of an agent. ``context`` is what an agent in another process needs to go on for it."""

    def __init__(self, reporter: "OriginReporter", context: Mapping[str, str], task_token: Optional[str]) -> None:
        self._reporter = reporter
        self.context = dict(context)
        self._task_token = task_token

    def _add(self, kind: str, local: list[Any], relation: str, refs: list[str], **fields: Any) -> str:
        return self._reporter._add(kind, self.context["run_id"], local, [(relation, ref) for ref in refs],
                                   {**fields, "task_token": self._task_token})

    def child(self, **options: Any) -> "OriginRun":
        """Another agent, or another go, working for this run."""
        return self._reporter.join(self.context, **{"task_token": self._task_token, **options})

    def model(
        self, *, action_id: str, invocation_id: str, requested_model: Optional[str] = None,
        served_model: Optional[str] = None, revision: Optional[str] = None, runtime: Optional[str] = None,
        failover: Optional[list[str]] = None, retries: Optional[int] = None, provider: Optional[str] = None,
        wire_protocol: Optional[str] = None, endpoint: Optional[str] = None,
        provider_response_id: Optional[str] = None, finish_reason: Optional[str] = None,
    ) -> str:
        """One model answer. Give ``served_model`` only when the provider's own answer named it."""
        return self._add(
            "model_invocation", [invocation_id], "invoked_in", [self.context["run_record_id"]],
            action_id=action_id, invocation_id=invocation_id, requested_model=requested_model, served_model=served_model,
            revision=revision, runtime=runtime, failover=list(failover) if failover else None, retries=retries,
            provider=provider, wire_protocol=wire_protocol, endpoint=endpoint,
            provider_response_id=provider_response_id, finish_reason=finish_reason)

    def entry(
        self, *, destination: str, protocol: str, request_id: str, status: str, receipt: Optional[str] = None,
        attempt: int = 1, capability: Optional[str] = None, authenticated_caller: Optional[str] = None,
        task_ref: Optional[str] = None, asked_by: Optional[str] = None,
    ) -> str:
        """One request that already happened. Prefer ``call``, which reports it for you.

        ``asked_by`` is the model answer that asked for it, as ``model`` returned it.
        """
        return self._add(
            "application_entry", [request_id, attempt], "entered_from",
            [self.context["run_record_id"], *([asked_by] if asked_by else [])],
            destination=destination, protocol=protocol, request_id=request_id, status=status, receipt=receipt,
            attempt=attempt, capability=capability, authenticated_caller=authenticated_caller, task_ref=task_ref)

    def call(self, make: Callable[[str], T], *, request_id: Optional[str] = None, **target: Any) -> tuple[T, str]:
        """Make one request and report it.

        ``make`` is given a request ID to send as ``X-Correlation-ID``. The answer
        is returned as it came, and an error is raised on as it came: ``rejected``
        when it carries an answer's status, ``timed_out`` when no answer arrived.
        Every try is its own record: pass ``attempt=2`` for a second one.
        """
        asked = request_id or str(uuid.uuid4())
        try:
            value = make(asked)
        except Exception as exc:
            answer = getattr(exc, "response", None)
            status = next((s for s in (getattr(exc, "code", None), _field(answer, "status_code"),
                                       getattr(exc, "status", None)) if isinstance(s, int)), None)
            self.entry(**target, request_id=asked, status="timed_out" if status is None else "rejected")
            raise
        answered, receipt, state = _read_answer(value)
        return value, self.entry(**target, request_id=answered or asked, status=state, receipt=receipt)

    def effect(
        self, entry: str, *, resource_namespace: str, object_id: str, result: str, revision: Optional[str] = None,
        operation_id: Optional[str] = None, receipt_id: Optional[str] = None,
    ) -> str:
        """What a request changed, as this application says it. Only the system holding the object can confirm it."""
        return self._add(
            "effect", [resource_namespace, object_id, operation_id or result, revision or ""], "effect_of", [entry],
            resource_namespace=resource_namespace, object_id=object_id, result=result, revision=revision,
            operation_id=operation_id, receipt_id=receipt_id)


class OriginReporter:
    """Keeps an installation's origin records until Aether has them.

    ``namespace`` names this installation: application plus account, device or
    instance. Two installations that count their own work from 1 then never share
    a record. ``spool_file`` keeps unsent records over a restart; give each
    process its own file.
    """

    def __init__(
        self, endpoint: str, api_key: str, *, namespace: str, spool_file: Optional[str] = None, timeout: float = 10.0,
        post: Callable[[str, str, bytes, float], int] = _post, now: Optional[Callable[[], datetime]] = None,
    ) -> None:
        if not namespace:
            raise ValueError("OriginReporter needs a namespace naming this installation")
        self._url = endpoint.rstrip("/") + _PATH
        self._api_key = api_key
        self._namespace = namespace
        self._spool_file = spool_file
        self._timeout = timeout
        self._post = post
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._lock = threading.RLock()
        self._sending = threading.Lock()
        self._waiting: list[dict[str, Any]] = []
        self._counts = {"sent": 0, "refused": 0, "dropped": 0}
        self._load()

    def start(
        self, *, issuer: str, producer: str, trigger_kind: str, run_id: Optional[str] = None,
        root_task: Optional[str] = None, task_token: Optional[str] = None, agent: Optional[str] = None,
        role: Optional[str] = None, grant_ref: Optional[str] = None, instance_id: Optional[str] = None,
        application_id: Optional[str] = None, workspace: Optional[str] = None, surface: Optional[str] = None,
        session: Optional[str] = None, turn: Optional[str] = None, external_subject: Optional[str] = None,
        account_mapping_ref: Optional[str] = None,
    ) -> OriginRun:
        """Work somebody or something started."""
        run_id = run_id or str(uuid.uuid4())
        root_task = root_task or run_id
        started = self._add("initiation", run_id, [], [], dict(
            issuer=issuer, producer=producer, trigger_kind=trigger_kind, application_id=application_id,
            workspace=workspace, surface=surface, session=session, turn=turn, external_subject=external_subject,
            account_mapping_ref=account_mapping_ref, task_token=task_token))
        record_id = self._add("run", run_id, [], [("initiated_by", started)], dict(
            root_task=root_task, run_id=run_id, agent=agent, role=role, grant_ref=grant_ref, instance_id=instance_id,
            task_token=task_token))
        return OriginRun(self, dict(root_task=root_task, run_id=run_id, run_record_id=record_id), task_token)

    def join(
        self, parent: Mapping[str, str], *, run_id: Optional[str] = None, agent: Optional[str] = None,
        role: Optional[str] = None, grant_ref: Optional[str] = None, instance_id: Optional[str] = None,
        child_ref: Optional[str] = None, child_task: Optional[str] = None, task_token: Optional[str] = None,
    ) -> OriginRun:
        """Go on for a run in another process, from the context it handed over."""
        run_id = run_id or str(uuid.uuid4())
        record_id = self._add("run", run_id, [], [("child_of", parent["run_record_id"])], dict(
            root_task=parent["root_task"], run_id=run_id, parent_task=parent["run_id"], child_task=child_task,
            child_ref=child_ref, agent=agent, role=role, grant_ref=grant_ref, instance_id=instance_id,
            task_token=task_token))
        return OriginRun(self, dict(root_task=parent["root_task"], run_id=run_id, run_record_id=record_id), task_token)

    def _add(self, kind: str, run_id: str, local: list[Any], parents: list[tuple[str, str]],
             fields: Mapping[str, Any]) -> str:
        record_id = origin_record_id(self._namespace, run_id, kind, *local)
        moment = self._now().astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        record = {"origin_schema_version": "1", "kind": kind, "record_id": record_id, "occurred_at": moment,
                  "parent_refs": [{"relation": relation, "ref": ref} for relation, ref in parents],
                  **{name: value for name, value in fields.items() if value is not None}}
        with self._lock:
            self._waiting.append(record)
            while len(self._waiting) > MAX_WAITING:
                self._waiting.pop(0)
                self._counts["dropped"] += 1
            self._save()
        return record_id

    def pending(self) -> list[dict[str, Any]]:
        """The records not sent yet, oldest first."""
        with self._lock:
            return list(self._waiting)

    def health(self) -> dict[str, int]:
        """``sent``; ``waiting``; ``refused`` (Aether would not take them, not sent again); ``dropped`` (lost)."""
        with self._lock:
            return {**self._counts, "waiting": len(self._waiting)}

    def flush(self) -> dict[str, int]:
        """Send what is waiting, oldest first. Stops, and keeps the rest, when Aether cannot be reached."""
        with self._sending:
            while waiting := self.pending():
                record = waiting[0]
                status = self._post(self._url, self._api_key, json.dumps(record).encode("utf-8"), self._timeout)
                done = 200 <= status < 300
                if not done and (status in _TRY_LATER or status >= 500):
                    break
                with self._lock:
                    self._counts["sent" if done else "refused"] += 1
                    # A full queue may have dropped it while it was on its way.
                    if self._waiting and self._waiting[0] is record:
                        self._waiting.pop(0)
                    self._save()
        return self.health()

    def _load(self) -> None:
        if not self._spool_file or not os.path.exists(self._spool_file):
            return
        with open(self._spool_file, encoding="utf-8") as lines:
            for line in filter(str.strip, lines):
                try:
                    self._waiting.append(json.loads(line))
                except ValueError:
                    self._counts["dropped"] += 1

    def _save(self) -> None:
        if not self._spool_file:
            return
        try:
            temporary = f"{self._spool_file}.tmp"
            with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
                out.writelines(json.dumps(record) + "\n" for record in self._waiting)
            os.replace(temporary, self._spool_file)
        except OSError:
            pass  # A full disk must not stop the work; the records are still in memory.


__all__ = ["AETHER_API", "OriginReporter", "OriginRun", "origin_record_id"]

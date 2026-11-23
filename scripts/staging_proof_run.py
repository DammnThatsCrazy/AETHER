#!/usr/bin/env python3
"""U7 proof run: one test tenant sends data through every entry point, end to end.

Runs over HTTP against any Aether API (a local stack or staging) and records an
explicit result per gate: ``pass``, ``fail`` (with the owning subsystem) or
``skip`` (with the reason the entry point could not be exercised there).

Entry points:

* ``sdk``      — create an SDK site and publishable key, record consent, send
                 identify / page / product_viewed / order_completed through
                 ``POST /v1/batch`` with only that key (as an installed SDK).
* ``cli``      — the real Access Kit CLI (``aether ingest``) with the same key.
* ``mcp``      — the real Access Kit MCP server (``aether-mcp``, stdio): it must
                 initialize and list its tools.
* ``import``   — create a file import, upload a CSV, analyze, take the
                 suggested mapping, accept it, and wait for the commit.
* ``provider`` — sync a connected provider connection named with
                 ``--connection-id`` (there is no tenant list route; skipped
                 when none is named, e.g. a fresh local stack).
* ``webhook``  — provider webhooks are signed by the provider, so the run
                 reads that connection's health for an observed delivery
                 (skipped when none is reported).

Then it reads back what the tenant sees: first value, the identified
person's resolved profile and Profile 360 frame, and the import status.

Authentication:

* local (loopback, ``AETHER_ENV=local``): ``--dev-session`` creates the
  backend development session;
* staging: ``AETHER_PROOF_API_KEY`` (sent as ``X-API-Key``) or
  ``AETHER_PROOF_SESSION_TOKEN`` (sent as ``X-Session-Token``), for a tenant
  admin of the proof tenant. Never pass a secret on the command line.

Usage:
  python scripts/staging_proof_run.py --base-url http://127.0.0.1:8000 --dev-session
  AETHER_PROOF_API_KEY=... python scripts/staging_proof_run.py \\
      --base-url https://api.staging.olympuslabsml.com --report proof.json

Exit status: 0 when no gate failed (skips are listed, not fatal), 1 otherwise;
``--require-all`` makes any skipped entry point fatal.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
ACCESS_KIT = ROOT / "packages" / "access-kit" / "bin"
TIMEOUT = 30
MCP_TIMEOUT_SECONDS = 30
#: Experience 360 slot states that carry data (shared/intelligence_projections).
SLOT_STATES_WITH_DATA = frozenset({"available", "degraded"})
PURPOSES = ("analytics", "commerce", "marketing", "personalization")


@dataclass
class Gate:
    gate: str
    entry_point: str
    status: str  # pass | fail | skip
    detail: str = ""
    owner: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)


class ApiError(RuntimeError):
    def __init__(self, status: int, body: Any):
        super().__init__(f"HTTP {status}: {str(body)[:300]}")
        self.status = status
        self.body = body


class Api:
    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/")
        self.headers: dict[str, str] = {}

    def request(self, method: str, path: str, body: Any = None, *, headers: Optional[dict] = None,
                raw: Optional[bytes] = None, content_type: str = "application/json") -> Any:
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("accept", "application/json")
        if data is not None:
            req.add_header("content-type", content_type)
        for key, value in {**self.headers, **(headers or {})}.items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                text = resp.read().decode() or "{}"
                set_cookie = resp.headers.get_all("set-cookie") or []
        except urllib.error.HTTPError as exc:
            text = exc.read().decode(errors="replace")
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = text
            raise ApiError(exc.code, parsed) from None
        payload = json.loads(text)
        if isinstance(payload, dict):
            payload.setdefault("_set_cookie", set_cookie)
        return payload


def _data(payload: Any) -> Any:
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


class ProofRun:
    def __init__(self, api: Api, run_id: str, *, local: bool = False,
                 connection_id: Optional[str] = None, commit_polls: int = 30):
        self.api = api
        self.local = local
        self.connection_id = connection_id
        self.commit_polls = commit_polls
        self.run_id = run_id
        self.gates: list[Gate] = []
        self.user_id = f"proof-user-{run_id}"
        self.anonymous_id = f"proof-anon-{run_id}"
        self.session_id = f"proof-session-{run_id}"
        self.site_id: Optional[str] = None
        self.publishable_key: Optional[str] = None
        self.session_token: Optional[str] = None
        self.import_id: Optional[str] = None
        self.sequence = 0

    # -- bookkeeping ---------------------------------------------------------
    def record(self, gate: str, entry: str, status: str, detail: str = "", owner: str = "", **evidence: Any) -> Gate:
        result = Gate(gate, entry, status, detail, owner, evidence)
        self.gates.append(result)
        mark = {"pass": "PASS", "fail": "FAIL", "skip": "SKIP"}[status]
        print(f"[{mark}] {entry:<8} {gate}{(' — ' + detail) if detail else ''}", flush=True)
        return result

    def attempt(self, gate: str, entry: str, owner: str, fn) -> Any:
        try:
            value = fn()
        except ApiError as exc:
            self.record(gate, entry, "fail", str(exc), owner)
            return None
        except Exception as exc:  # noqa: BLE001 - every failure is reported, never raised
            self.record(gate, entry, "fail", f"{type(exc).__name__}: {exc}", owner)
            return None
        return value

    # -- auth ----------------------------------------------------------------
    def authenticate(self, dev_session: bool) -> bool:
        if dev_session:
            def create():
                payload = self.api.request("POST", "/v1/auth/development-session")
                for cookie in payload.get("_set_cookie", []):
                    name, _, rest = cookie.partition("=")
                    token = rest.split(";", 1)[0]
                    if token:
                        self.session_token = token
                if not self.session_token:
                    raise RuntimeError("development session returned no session cookie")
                self.api.headers["X-Session-Token"] = self.session_token
                return _data(payload)
            data = self.attempt("development session", "auth", "tenancy.auth", create)
            if data is None:
                return False
            self.record("development session", "auth", "pass", f"tenant {data.get('tenant_id')}")
            return True
        key = os.environ.get("AETHER_PROOF_API_KEY")
        token = os.environ.get("AETHER_PROOF_SESSION_TOKEN")
        if key:
            self.api.headers["X-API-Key"] = key
        elif token:
            self.api.headers["X-Session-Token"] = token
            self.session_token = token
        else:
            self.record("credential", "auth", "fail",
                        "set AETHER_PROOF_API_KEY or AETHER_PROOF_SESSION_TOKEN (or --dev-session locally)",
                        "operator")
            return False
        status = self.attempt("tenant credential", "auth", "tenancy.auth",
                              lambda: _data(self.api.request("GET", "/v1/activation/status")))
        if status is None:
            return False
        self.record("tenant credential", "auth", "pass", f"activation state {status.get('state')}")
        return True

    # -- SDK -----------------------------------------------------------------
    def _context(self, purposes: list[str]) -> dict[str, Any]:
        self.sequence += 1
        return {
            "library": {"name": "@olympuslabs/aether-web", "version": "0.1.0-alpha.0"},
            "page": {"url": f"https://proof.aether.test/p/{self.run_id}", "path": "/p", "title": "Proof"},
            "consent": {"purposes": purposes},
            "schemaVersion": "1.0.0",
            "surface": "web",
            "sequence": {"event": self.sequence},
            "locale": "en-US",
            "timezone": "UTC",
            "utcOffsetMinutes": 0,
            "timeZoneSource": "device",
            "clockSource": "device",
        }

    def _event(self, event_type: str, properties: dict[str, Any], *, user: bool = True) -> dict[str, Any]:
        event: dict[str, Any] = {
            "id": f"proof-{self.run_id}-{event_type}-{uuid.uuid4().hex[:8]}",
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "sessionId": self.session_id,
            "anonymousId": self.anonymous_id,
            "properties": properties,
            "context": self._context(list(PURPOSES)),
        }
        if user:
            event["userId"] = self.user_id
        return event

    def sdk(self) -> None:
        site = self.attempt("create SDK site", "sdk", "sdk.sites", lambda: _data(self.api.request(
            "POST", "/v1/sdk/sites", {"name": f"Proof {self.run_id}", "platform": "web",
                                      "origins": ["https://proof.aether.test"], "environment": "development"})))
        if not site:
            return
        site = site.get("site") or site
        self.site_id = site.get("site_id") or site.get("id")
        issued = self.attempt("issue publishable key", "sdk", "sdk.keys", lambda: _data(self.api.request(
            "POST", f"/v1/sdk/sites/{self.site_id}/keys", {"name": f"proof-{self.run_id}"})))
        if not issued:
            return
        self.publishable_key = issued.get("api_key") or issued.get("key")
        if not self.publishable_key:
            self.record("issue publishable key", "sdk", "fail", "response carried no raw key", "sdk.keys")
            return
        self.record("create site and key", "sdk", "pass", f"site {self.site_id}")
        sdk = Api(self.api.base)
        sdk.headers = {"X-API-Key": self.publishable_key, "X-Aether-Site": self.site_id,
                       "Origin": "https://proof.aether.test"}
        consent = self.attempt("record consent", "sdk", "consent", lambda: sdk.request(
            "POST", "/v1/consent/records", {"anonymous_id": self.anonymous_id, "user_id": self.user_id,
                                            "purposes": list(PURPOSES), "granted": True, "mode": "opt_in",
                                            "source": "proof_run",
                                            "idempotency_key": f"proof-consent-{self.run_id}"}))
        if consent is None:
            return
        events = [
            self._event("identify", {"email": f"proof+{self.run_id}@aether.test"}),
            self._event("page", {"url": f"https://proof.aether.test/p/{self.run_id}"}),
            self._event("product_viewed", {"productId": f"proof-product-{self.run_id}", "name": "Proof Mug",
                                           "price": 12, "currency": "USD"}),
            self._event("order_completed", {"orderId": f"proof-order-{self.run_id}", "revenue": 12,
                                            "currency": "USD"}),
        ]
        batch = self.attempt("send batch", "sdk", "ingestion.batch", lambda: sdk.request(
            "POST", "/v1/batch", {"batch": events, "sentAt": events[-1]["timestamp"]}))
        if batch is None:
            return
        accepted = batch.get("accepted", 0)
        if accepted != len(events):
            self.record("send batch", "sdk", "fail",
                        f"accepted {accepted}/{len(events)}: {batch.get('events')}", "ingestion.batch")
            return
        self.record("send batch", "sdk", "pass", f"{accepted} events accepted", batch_id=batch.get("batchId"))

    # -- CLI / MCP -----------------------------------------------------------
    def _node_env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("AETHER_")}
        env["AETHER_API_URL"] = self.api.base
        if self.publishable_key and self.site_id:
            env["AETHER_PUBLISHABLE_KEY"] = self.publishable_key
            env["AETHER_SITE_ID"] = self.site_id
        if self.session_token:
            env["AETHER_SESSION_TOKEN"] = self.session_token
        elif os.environ.get("AETHER_PROOF_API_KEY"):
            env["AETHER_API_KEY"] = os.environ["AETHER_PROOF_API_KEY"]
        return env

    def cli(self) -> None:
        if not self.publishable_key:
            self.record("aether ingest", "cli", "skip", "no publishable key (SDK gate failed)")
            return
        self.sequence += 1
        cmd = ["node", str(ACCESS_KIT / "aether.js"), "ingest", "proof_cli_observed",
               "--event-id", f"proof-{self.run_id}-cli", "--session-id", self.session_id,
               "--anonymous-id", self.anonymous_id, "--sequence", str(self.sequence),
               "--properties-json", json.dumps({"run": self.run_id}), "--json"]
        try:
            done = subprocess.run(cmd, env=self._node_env(), capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.record("aether ingest", "cli", "fail", str(exc), "access-kit.cli")
            return
        if done.returncode != 0:
            self.record("aether ingest", "cli", "fail", (done.stderr or done.stdout)[-300:], "access-kit.cli")
            return
        self.record("aether ingest", "cli", "pass", done.stdout.strip()[:160])

    def mcp(self) -> None:
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "aether-proof-run", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        stdin = "".join(json.dumps(m) + "\n" for m in messages)
        try:
            proc = subprocess.Popen(["node", str(ACCESS_KIT / "aether-mcp.js")], env=self._node_env(),
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True)
        except OSError as exc:
            self.record("initialize and list tools", "mcp", "fail", str(exc), "access-kit.mcp")
            return
        # Closing stdin ends the stdio session; communicate() enforces the
        # deadline even if the server never writes or never exits.
        try:
            stdout, _ = proc.communicate(stdin, timeout=MCP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, _ = proc.communicate()
        tools: list[str] = []
        for line in (stdout or "").splitlines():
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("id") == 2:
                tools = [tool.get("name") for tool in (message.get("result") or {}).get("tools", [])]
                break
        if not tools:
            self.record("initialize and list tools", "mcp", "fail", "no tools/list response", "access-kit.mcp")
            return
        self.record("initialize and list tools", "mcp", "pass", f"{len(tools)} tools", tools=tools[:20])

    # -- import --------------------------------------------------------------
    def imports(self) -> None:
        created = self.attempt("create import", "import", "ingestion.imports",
                               lambda: _data(self.api.request("POST", "/v1/imports", {})))
        if not created:
            return
        self.import_id = created.get("import_id") or created.get("id")
        csv = (f"email,first_name,last_name,external_id\n"
               f"proof-import+{self.run_id}@aether.test,Proof,Import,proof-import-{self.run_id}\n").encode()
        steps = [
            ("upload", lambda: self.api.request("POST", f"/v1/imports/{self.import_id}/files?filename=customers.csv",
                                                raw=csv, content_type="text/csv")),
            ("analyze", lambda: self.api.request("POST", f"/v1/imports/{self.import_id}/analyze", {})),
        ]
        for name, fn in steps:
            if self.attempt(name, "import", "ingestion.imports", fn) is None:
                return
        suggestion = self.attempt("suggested mapping", "import", "ingestion.imports", lambda: _data(
            self.api.request("GET", f"/v1/imports/{self.import_id}/mapping/suggested")))
        if not suggestion:
            return
        body = {"fields": suggestion.get("fields") or [], "template_name": f"Proof {self.run_id}"}
        accepted = self.attempt("accept mapping", "import", "ingestion.imports", lambda: _data(self.api.request(
            "POST", f"/v1/imports/{self.import_id}/accept", body)))
        if accepted is None:
            return
        self.record("accept suggested mapping", "import", "pass",
                    f"{len(body['fields'])} fields, state {accepted.get('status')}")
        state = None
        for _ in range(self.commit_polls):
            current = self.attempt("read import", "import", "ingestion.imports", lambda: _data(
                self.api.request("GET", f"/v1/imports/{self.import_id}")))
            if current is None:
                return
            state = (current.get("session") or current).get("status")
            if state in ("committed", "completed", "succeeded", "failed", "rejected"):
                break
            time.sleep(2)
        if state in ("committed", "completed", "succeeded"):
            self.record("commit import", "import", "pass", f"import {self.import_id} {state}")
        elif state in ("failed", "rejected"):
            self.record("commit import", "import", "fail", f"import {self.import_id} ended {state}",
                        "ingestion.imports.commit")
        elif self.local:
            self.record("commit import", "import", "skip",
                        f"commit queued ({state}); no jobs worker runs in a local API process")
        else:
            self.record("commit import", "import", "fail",
                        f"import {self.import_id} still {state} after {self.commit_polls * 2}s",
                        "jobs.worker / ingestion.imports.commit")

    # -- provider / webhook ----------------------------------------------------
    def provider(self) -> None:
        connection_id = self.connection_id
        if not connection_id:
            reason = "no connected provider connection named (--connection-id)"
            self.record("sync a connected provider", "provider", "skip", reason)
            self.record("webhook delivery observed", "webhook", "skip", reason)
            return
        connection = self.attempt("read connection", "provider", "connectors.provider_runtime", lambda: _data(
            self.api.request("GET", f"/v1/provider-connections/{connection_id}")))
        if connection is None:
            return
        synced = self.attempt("sync a connected provider", "provider", "connectors.provider_runtime.sync",
                              lambda: _data(self.api.request(
                                  "POST", f"/v1/provider-connections/{connection_id}/sync", {})))
        if synced is not None:
            self.record("sync a connected provider", "provider", "pass",
                        f"{connection.get('provider_identity') or connection_id}")
        health = self.attempt("connection health", "webhook", "connectors.provider_runtime", lambda: _data(
            self.api.request("GET", f"/v1/provider-connections/{connection_id}/health")))
        if health is None:
            return
        flat = json.dumps(health)
        last = next((health.get(k) for k in ("last_webhook_at", "last_delivery_at", "last_webhook_received_at")
                     if isinstance(health, dict) and health.get(k)), None)
        if last:
            self.record("webhook delivery observed", "webhook", "pass", f"last delivery {last}")
        else:
            self.record("webhook delivery observed", "webhook", "skip",
                        "connection health reports no webhook delivery", health=flat[:300])

    # -- read back -------------------------------------------------------------
    def read_back(self) -> None:
        first_value = self.attempt("first value", "read", "activation", lambda: _data(
            self.api.request("GET", "/v1/activation/first-value")))
        if first_value is not None:
            self.record("first value", "read", "pass", json.dumps(first_value)[:160])
        resolved = None
        last_error: Optional[ApiError] = None
        for _ in range(10):
            try:
                resolved = _data(self.api.request("POST", "/v1/profile/resolve", {"user_id": self.user_id}))
                last_error = None
            except ApiError as exc:
                resolved, last_error = None, exc
                if exc.status == 403:
                    break
            if resolved and (resolved.get("canonical_entity_id") or resolved.get("entity_id")):
                break
            time.sleep(2)
        entity = (resolved or {}).get("canonical_entity_id") or (resolved or {}).get("entity_id")
        if not entity:
            code = (last_error.body or {}).get("code") if last_error and isinstance(last_error.body, dict) else None
            if code == "SERVICE_NOT_AVAILABLE":
                detail = (last_error.body or {}).get("detail")
                status = "skip" if self.local else "fail"
                self.record("resolve identified person", "read", status,
                            f"tenant plan: {detail}", "" if self.local else "billing.entitlements (proof tenant plan)")
                return
            self.record("resolve identified person", "read", "fail",
                        f"no entity for {self.user_id}: {last_error or json.dumps(resolved)[:200]}",
                        "identity.resolution")
            return
        self.record("resolve identified person", "read", "pass", entity)
        frame = self.attempt("Profile 360 frame", "read", "experience360", lambda: _data(self.api.request(
            "POST", "/v1/experience360/frames", {"surfaceId": "profile360",
                                                 "subject": {"kind": "entity", "id": entity}})))
        if frame is None:
            return
        slots = frame.get("slots") or []
        present = [slot["id"] for slot in slots if slot.get("state") in SLOT_STATES_WITH_DATA]
        status = "pass" if present else "fail"
        self.record("Profile 360 frame", "read", status, f"{len(present)}/{len(slots)} slots with data",
                    "" if present else "experience360.profile360", slots=present)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--dev-session", action="store_true", help="loopback development session (local only)")
    parser.add_argument("--report", help="write the JSON report here")
    parser.add_argument("--connection-id", help="a connected provider connection of the proof tenant")
    parser.add_argument("--require-all", action="store_true", help="treat skipped entry points as failures")
    args = parser.parse_args()

    run = ProofRun(Api(args.base_url), uuid.uuid4().hex[:10], local=args.dev_session,
                   connection_id=args.connection_id, commit_polls=5 if args.dev_session else 60)
    started = datetime.now(timezone.utc)
    try:
        health = Api(args.base_url).request("GET", "/v1/health")
        run.record("API reachable", "health", "pass", str(_data(health))[:120])
    except Exception as exc:  # noqa: BLE001
        run.record("API reachable", "health", "fail", str(exc)[:200], "deployment")
    if run.gates[-1].status == "pass" and run.authenticate(args.dev_session):
        run.sdk()
        run.cli()
        run.mcp()
        run.imports()
        run.provider()
        run.read_back()

    failed = [g for g in run.gates if g.status == "fail"]
    skipped = [g for g in run.gates if g.status == "skip"]
    report = {
        "run_id": run.run_id,
        "base_url": args.base_url,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "verdict": "fail" if failed or (args.require_all and skipped) else "pass",
        "counts": {s: sum(1 for g in run.gates if g.status == s) for s in ("pass", "fail", "skip")},
        "entry_points": sorted({g.entry_point for g in run.gates}),
        "gates": [asdict(g) for g in run.gates],
    }
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("run_id", "verdict", "counts")}))
    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())

"""An instrumented task reports its whole chain through the public route, with no origin record written by hand."""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest

from actions.origin.receipts import ACCESS_AUDIENCE, mint_receipt
from shared.integration_contracts.origin import OriginRecordIn

from .conftest import make_client

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "packages/sdk/python"))
from aether_agentic import AETHER_API, OriginReporter  # noqa: E402

BASE = "/v1/observability/agent/origins"
NODE = (ROOT / "packages/sdk/server/src/origin.ts").read_text()
PYTHON = (ROOT / "packages/sdk/python/aether_agentic/origin.py").read_text()


def _reporter(client, namespace="shop-bot/prod-1", outage=None):
    def post(url, _key, body, _timeout):
        if outage:
            return outage.pop(0)
        return client.post(url.removeprefix("https://api.example"), content=body, headers={"Content-Type": "application/json"}).status_code

    return OriginReporter("https://api.example", "k", namespace=namespace, post=post, now=lambda: datetime.now(timezone.utc))


def _work(origins, receipt, run_id="run-1"):
    run = origins.start(issuer="https://idp.example", producer="shop-bot", trigger_kind="schedule", run_id=run_id, agent="planner")
    child = run.child(run_id=f"{run_id}-child", agent="buyer")
    decided = child.model(action_id="a1", invocation_id="i1", requested_model="model-a", served_model="model-a-1")
    answer = SimpleNamespace(status_code=201, headers={"x-correlation-id": f"req-{run_id}", "x-aether-origin-receipt": receipt})
    _, entry = child.call(lambda _r: answer, destination=AETHER_API, protocol="https", authenticated_caller="svc-1", asked_by=decided)
    child.effect(entry, resource_namespace="shop:orders", object_id="o-1", result="created")


def test_the_chain_reads_back_with_its_receipt_and_a_redelivery_changes_nothing(service, keyring, tenant_id, monkeypatch) -> None:
    client = make_client(service, keyring, tenant_id, monkeypatch)
    receipt = mint_receipt(keyring, tenant_id=tenant_id, audience=ACCESS_AUDIENCE, request_id="req-run-1", principal="svc-1").token
    origins = _reporter(client, outage=[0, 503])
    _work(origins, receipt)
    records = origins.pending()
    assert origins.flush()["waiting"] == 6 and origins.flush()["waiting"] == 6
    assert origins.flush() == {"sent": 6, "waiting": 0, "refused": 0, "dropped": 0}

    read = client.get(f"{BASE}/requests/req-run-1/explain").json()["data"]
    assert read["summary"]["hop_kinds_missing"] == [] and read["gaps"] == []
    entry = next(hop for hop in read["hops"] if hop["kind"] == "application_entry")
    assert entry["fields"]["authenticated_caller"]["state"] == "confirmed"
    # What the application says it changed is its own word, until the shop confirms it.
    assert read["effects"][0]["fields"]["result"]["state"] == "candidate"

    for record in records:
        assert client.post(f"{BASE}/records", json=record).status_code == 201
    again = client.get(f"{BASE}/requests/req-run-1/explain").json()["data"]
    assert len(again["hops"]) == len(read["hops"]) and len(again["effects"]) == 1


def test_two_installations_with_the_same_local_ids_keep_their_own_chains(service, keyring, tenant_id, monkeypatch) -> None:
    client = make_client(service, keyring, tenant_id, monkeypatch)
    for namespace in ("shop-bot/laptop-a", "shop-bot/laptop-b"):
        origins = _reporter(client, namespace)
        _work(origins, "")
        assert origins.flush()["refused"] == 0


def test_every_recorded_shape_in_the_shared_fixture_is_accepted(service, keyring, tenant_id, monkeypatch) -> None:
    client = make_client(service, keyring, tenant_id, monkeypatch)
    records = json.loads((ROOT / "tests/fixtures/origin/reporter-v1.json").read_text())
    assert {record["kind"] for record in records} == {"initiation", "run", "model_invocation", "application_entry", "effect"}
    assert {client.post(f"{BASE}/records", json=record).status_code for record in records} == {201}


# Fields the reporters leave out on purpose: they are for the source that holds the evidence.
NOT_OFFERED = {"independent_source", "claimed_user", "evidence_ref", "effective_at", "valid_from", "valid_to",
               "team_interval", "cancellation", "handoff", "span_id"}


@pytest.mark.parametrize("source", [NODE, PYTHON], ids=["node", "python"])
def test_both_reporters_know_every_field_of_the_record(source) -> None:
    fields = {name for model in get_args(get_args(OriginRecordIn)[0]) for name in model.model_fields}
    missing = {name for name in fields if not re.search(rf"\b{name}\b", source)}
    assert missing == NOT_OFFERED

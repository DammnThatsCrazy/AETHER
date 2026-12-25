"""The web tests read real API answers. This keeps the saved copy current.

To refresh it after a deliberate change: ``AETHER_UPDATE_WEB_FIXTURE=1 pytest <this file>``.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from intelligence.work_evidence.economics import routes, service as service_module, synthetic

from .test_routes import P, World, world  # noqa: F401 (fixture)
from .test_shares import two  # noqa: F401 (fixture)

FIXTURE = Path(__file__).parents[4] / "apps/aether-web/src/test/fixtures/agent-economics.json"
G = synthetic.GROUP
READS = {
    "reference": ("/reference", {}),
    "overview": ("/overview", {}),
    "overview:uncertain": ("/overview", {"sample": "uncertain"}),
    "operator": ("/lenses/operator", {"scope": G}),
    "seller": ("/lenses/seller", {"scope": G}),
    "buyer": ("/lenses/buyer", {"scope": G}),
    "platform": ("/lenses/platform", {"scope": G}),
    "counts": ("/counts", {}),
    "explain": ("/explain", {"operation": "client-0"}),
    "next": ("/next-evidence", {"scope": G, "sample": "uncertain"}),
    "compare": ("/compare", {"scope": G, "then": "2026-04-02T00:00:00Z"}),
    "orders": ("/orders", {}),
    "money": ("/money", {}),
    "accounts": ("/accounts", {}),
    "signals": ("/signals", {"sample": "sponsor"}),
    "methods": ("/methods", {"scope": G, "sample": "sponsor"}),
    "minimum-data": ("/minimum-data", {}),
    "agent": ("/agents/atlas", {}),
    "task": ("/tasks/job-0", {}),
    "casebook": ("/casebook", {}),
    "shared-wallet": ("/casebook/shared-wallet", {"have": ["bind", "sign", "allow", "final", "delivery"]}),
    "cross-chain": ("/casebook/cross-chain", {"status": "PROCESSING"}),
}


def shared(two, monkeypatch) -> dict:  # noqa: F811
    """What the first company sees of an order that both agreed to look at."""
    a, b = two
    monkeypatch.setattr(routes.service(), "clock", lambda: datetime(2026, 12, 25, tzinfo=timezone.utc))
    monkeypatch.setattr(service_module, "uuid", SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="0" * 32)))
    made = a.post(f"{P}/shares", json={"own_name": "North Labs", "purpose": "Check our invoices", "until": "2027-03-01T00:00:00Z",
                                       "orders": {"INV-7": "po-1", "INV-8": "po-2"}}).json()
    offer = b.post(f"{P}/shares/read", json={"code": made["code"]}).json()
    b.post(f"{P}/shares/answer", json={"code": made["code"], "own_name": "The Shop", "orders": {"INV-7": "so-9"}})
    waiting = a.get(f"{P}/shares").json()
    a.post(f"{P}/shares/confirm", json={"share_id": made["share_id"]})
    return {"offer": offer, "shares:confirm": waiting, "shares": a.get(f"{P}/shares").json(),
            "share": a.get(f"{P}/shares/{made['share_id']}").json()}


def test_the_web_fixture_is_what_the_api_answers(world: World, two, monkeypatch) -> None:  # noqa: F811
    client = world.client()
    found = {}
    for name, (path, params) in READS.items():
        takes_a_window = not path.startswith(("/reference", "/casebook"))
        found[name] = client.get(P + path, params={**({"sample": "baseline"} if takes_a_window else {}), **params}).json()
    found["stress"] = client.post(f"{P}/stress", json={
        "scope": G, "sample": "baseline", "shocks": [{"kind": "lose_payer", "payer": "largest"}]}).json()
    found |= shared(two, monkeypatch)
    if os.environ.get("AETHER_UPDATE_WEB_FIXTURE"):
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(found, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == found

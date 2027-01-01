"""Per-viewer views of fenced data (PC-07): full, redacted, existence only or
nothing, per data category, inside one tenant."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = ROOT / "services" / "api"

for _mod in ("jwt", "cryptography", "cryptography.hazmat"):
    if _mod not in sys.modules:
        sys.modules[_mod] = MagicMock()
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("AETHER_ENV", "local")
os.environ.setdefault("JWT_SECRET", "test-secret")

from repositories.repos import reset_in_memory_stores  # noqa: E402
import governance.security.audit_ledger as audit_mod  # noqa: E402
from governance.policy import fences, viewer_rules as vr  # noqa: E402
from governance.policy.viewer_rules import ViewerRuleError, apply_view  # noqa: E402
from governance.security.request_context import bind_current_request  # noqa: E402
from shared.auth.auth import Role, TenantContext  # noqa: E402
from shared.common.common import BadRequestError, ForbiddenError  # noqa: E402


@pytest.fixture(autouse=True)
def _reset():
    reset_in_memory_stores()
    audit_mod._TENANT_TAIL.clear()
    audit_mod._TENANT_SEQ.clear()
    fences.fence_resolver.clear_cache()
    vr.viewer_rules.clear_cache()
    bind_current_request(None)
    yield
    bind_current_request(None)
    vr.viewer_rules.clear_cache()
    reset_in_memory_stores()


def _ctx(tenant="t1", role=Role.VIEWER, permissions=None):
    return TenantContext(tenant_id=tenant, user_id="u1", role=role, permissions=permissions or ["read"])


def _request(tenant="t1", role=Role.VIEWER, permissions=None):
    return SimpleNamespace(state=SimpleNamespace(tenant=_ctx(tenant, role, permissions)),
                           client=None, headers={})


async def _rule(others_see="redacted", category="precise_location", permission="location:read"):
    return await vr.viewer_rules.set_rule(tenant_id="t1", data_category=category,
                                          full_permission=permission, others_see=others_see,
                                          actor_id="admin")


# --- resolution --------------------------------------------------------------

async def test_no_rule_means_every_viewer_sees_the_category_in_full():
    assert await vr.viewer_rules.view_for("t1", "precise_location", _ctx()) == "full"


async def test_a_rule_restricts_viewers_without_the_permission():
    await _rule("existence")
    assert await vr.viewer_rules.view_for("t1", "precise_location", _ctx()) == "existence"
    holder = _ctx(permissions=["read", "location:read"])
    assert await vr.viewer_rules.view_for("t1", "precise_location", holder) == "full"
    assert await vr.viewer_rules.view_for("t1", "precise_location", _ctx(role=Role.ADMIN)) == "full"
    assert await vr.viewer_rules.view_for("t1", "device", _ctx()) == "full"


async def test_rules_belong_to_one_tenant():
    await _rule("none")
    assert await vr.viewer_rules.view_for("t2", "precise_location", _ctx("t2")) == "full"


async def test_background_work_has_no_viewer_and_is_not_restricted():
    await _rule("none")
    assert await vr.viewer_rules.view_for("t1", "precise_location", None) == "full"


async def test_unreadable_rules_fail_closed_for_a_viewer(monkeypatch):
    async def boom(tenant_id):
        raise RuntimeError("store down")

    monkeypatch.setattr(vr.viewer_rules, "list_rules", boom)
    assert await vr.viewer_rules.view_for("t1", "precise_location", _ctx()) == "none"


@pytest.mark.parametrize("kwargs, message", [
    ({"data_category": "no_such_category"}, "unknown data category"),
    ({"others_see": "full"}, "others_see"),
    ({"full_permission": "Not A Permission"}, "full_permission"),
])
async def test_invalid_rules_are_refused(kwargs, message):
    args = {"tenant_id": "t1", "data_category": "precise_location", "full_permission": "location:read",
            "others_see": "redacted", "actor_id": "a", **kwargs}
    with pytest.raises(ViewerRuleError, match=message):
        await vr.viewer_rules.set_rule(**args)


# --- what each view shows ----------------------------------------------------

def _section():
    return {"entity_id": "e1", "tenant_id": "t1", "kind": "location_history", "window": "30d",
            "items": [{"city": "Lisbon", "lat": 38.7, "computed_at": "2027-01-01T00:00:00+00:00",
                       "tags": ["home"], "meta": {"classification": "primary"}}],
            "summary": {"top_city": "Lisbon"}, "provenance": {"sources": ["gold"]},
            "pagination": {"limit": 1, "count": 1, "has_more": True}}


def test_redacted_keeps_shape_and_time_but_masks_every_value():
    shown = apply_view(_section(), "redacted", "precise_location")
    assert shown["items"] == [{"city": "[redacted]", "lat": "[redacted]",
                               "computed_at": "2027-01-01T00:00:00+00:00", "tags": ["[redacted]"],
                               "meta": {"classification": "[redacted]"}}]
    assert shown["summary"] == {"view": "redacted", "data_category": "precise_location", "count": 1}
    assert "Lisbon" not in repr(shown)
    assert shown["pagination"]["has_more"] is True


def test_existence_says_only_whether_anything_is_there():
    shown = apply_view(_section(), "existence", "precise_location")
    assert shown["items"] == []
    assert shown["summary"] == {"view": "existence", "data_category": "precise_location", "present": True}
    assert shown["pagination"] == {"limit": 1, "count": 0, "has_more": False}
    assert "Lisbon" not in repr(shown)


def test_none_withholds_the_section():
    shown = apply_view(_section(), "none", "precise_location")
    assert shown["items"] == []
    assert shown["summary"]["withheld"] is True
    assert shown["summary"]["denied_reason"] == "viewer_not_permitted"


def test_full_is_unchanged():
    assert apply_view(_section(), "full", "precise_location") == _section()


# --- Profile360 --------------------------------------------------------------

class _Rows:
    def __init__(self, rows):
        self._rows = rows
        self.reads = 0

    async def get_metrics(self, *_a, **_k):
        self.reads += 1
        return self._rows


def _aggregator():
    from identity.profile.intelligence import IntelligenceAggregator

    rows = _Rows([{"tenant_id": "t1", "materialized_at": "2999-01-01T00:00:00+00:00",
                   "dimensions": {"city": "Lisbon", "classification": "primary"}}])
    return IntelligenceAggregator(location_history_repo=rows), rows


async def test_profile_location_follows_the_viewer_rule():
    agg, _ = _aggregator()
    await _rule("redacted")

    bind_current_request(_request())
    redacted = await agg.location_history("e1", "t1")
    assert redacted["items"] and "Lisbon" not in repr(redacted["items"])
    assert redacted["summary"]["view"] == "redacted"

    bind_current_request(_request(permissions=["read", "location:read"]))
    full = await agg.location_history("e1", "t1")
    assert "Lisbon" in repr(full["items"])


async def test_a_viewer_who_sees_nothing_does_not_trigger_the_read():
    agg, rows = _aggregator()
    await _rule("none")
    bind_current_request(_request())
    shown = await agg.location_history("e1", "t1")
    assert shown["summary"]["denied_reason"] == "viewer_not_permitted"
    assert rows.reads == 0


async def test_a_fence_still_wins_over_a_viewer_who_may_see_in_full():
    agg, _ = _aggregator()
    await fences.fence_resolver.set_override(
        tenant_id="t1", data_category="precise_location", fence="vault", actor_id="a")
    bind_current_request(_request(role=Role.ADMIN))
    shown = await agg.location_history("e1", "t1")
    assert shown["summary"]["withheld"] is True
    assert shown["summary"]["denied_reason"] == "fence_blocked:vault:view"


async def test_a_request_for_another_tenant_is_not_this_tenants_viewer():
    assert vr.current_viewer("t1") is None
    bind_current_request(_request("t2"))
    assert vr.current_viewer("t1") is None
    bind_current_request(_request("t1"))
    assert vr.current_viewer("t1").tenant_id == "t1"


# --- routes ------------------------------------------------------------------

async def test_routes_set_list_and_clear_a_rule():
    from governance.policy import routes

    admin = _request(role=Role.ADMIN)
    out = await routes.set_viewer_rule(
        "precise_location", routes.ViewerRuleBody(full_permission="location:read", others_see="existence"),
        admin)
    assert out["viewer_rule"]["others_see"] == "existence"

    listed = await routes.list_viewer_rules(_request())
    assert listed["viewer_rules"][0]["your_view"] == "existence"
    assert listed["viewer_rules"][0]["full_permission"] == "location:read"

    assert (await routes.clear_viewer_rule("precise_location", admin))["cleared"] is True
    assert (await routes.list_viewer_rules(_request()))["count"] == 0

    events = await audit_mod.audit_ledger._repo.list_for_tenant("t1", limit=50)
    assert {e["event_type"] for e in events} >= {"data_boundary.viewer_rule_set",
                                                 "data_boundary.viewer_rule_clear"}


async def test_setting_a_rule_needs_consent_manage():
    from governance.policy import routes

    with pytest.raises(ForbiddenError):
        await routes.set_viewer_rule(
            "precise_location", routes.ViewerRuleBody(full_permission="location:read", others_see="none"),
            _request(permissions=["read"]))


async def test_an_invalid_rule_is_a_bad_request_and_audited():
    from governance.policy import routes

    with pytest.raises(BadRequestError):
        await routes.set_viewer_rule(
            "no_such_category", routes.ViewerRuleBody(full_permission="x:read", others_see="none"),
            _request(role=Role.ADMIN))
    events = await audit_mod.audit_ledger._repo.list_for_tenant("t1", limit=50)
    # Only this call's events: other tests in a parallel worker share the ledger.
    mine = [e for e in events if e.get("resource_id") == "no_such_category"]
    assert [(e["event_type"], e["outcome"]) for e in mine] == [("data_boundary.viewer_rule_set", "blocked")]

"""Place summary: what a count measures, which records count, and what is not evaluated."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from graph.geo.location_policy import TenantLocationPolicy
from graph.geo.location_summary import normalize_level, place_entities, place_summary
from shared.common.common import utc_now


class _Store:
    def __init__(self, rows):
        self.rows = rows

    async def find_many(self, filters=None, limit=100):
        return [r for r in self.rows
                if all(r.get(k) == v for k, v in (filters or {}).items())][:limit]


class _Policies:
    async def for_tenant(self, tenant_id):
        return TenantLocationPolicy(tenant_id=tenant_id)


K = 10  # the commerce / observed-presence floor: smaller places are suppressed


def _group(prefix, *args, **kw):
    return [_fact(f"{prefix}{i}", *args, **kw) for i in range(K)]


def _fact(subject, city, country, *, role="observed_presence", state="active", days_ago=1, rtype="city", parent=None):
    rid = f"geo:{'city' if rtype == 'city' else 'metro'}:{country}:{city.lower()}"
    return {"tenant_id": "t1", "subject_id": subject, "role": role, "lifecycle_state": state,
            "last_recorded_at": (utc_now() - timedelta(days=days_ago)).isoformat(),
            "region": {"region_id": rid, "region_type": rtype, "name": city, "country_code": country,
                       "parent_region_id": parent or f"geo:country:{country}"}}


def _run(coro):
    return asyncio.run(coro)


def _summary(rows, **kw):
    return _run(place_summary("t1", store=_Store(rows), policies=_Policies(), **kw))


def test_metro_is_its_own_level_and_never_a_city():
    assert normalize_level("metro") == "metro"
    assert normalize_level("state") == "admin_region"
    assert normalize_level("metro", "geo:city:US:miami") == "city"  # older drill links


def test_metro_records_are_metro_children_not_cities():
    rows = _group("a", "Miami", "US") + _group("b", "SFBay", "US", rtype="metro_area")
    out = _summary(rows, level="country", geo_id="geo:country:US")
    levels = {c["geo_name"]: c["geo_level"] for c in out["children"]}
    assert levels == {"Miami": "city", "SFBay": "metro"}


def test_counts_say_what_they_measure_and_that_overlap_is_possible():
    # The same ten people have a US presence and a UK billing address; ten more are UK only.
    rows = _group("p", "Miami", "US") + _group("p", "London", "GB", role="billing_address") + _group("q", "London", "GB")
    out = _summary(rows)
    assert out["entity_count"] == 20
    assert sum(c["entity_count"] for c in out["children"]) == 30
    assert out["subjects_in_multiple_children"] == 10
    assert out["roles"] == ["billing_address", "observed_presence"] and out["roles_mixed"] is True
    assert out["measure"] == "distinct_subjects_with_location_association"
    assert out["current_presence_asserted"] is False


def test_anomalies_and_conversion_are_not_evaluated_rather_than_zero():
    out = _summary(_group("p", "Miami", "US"))
    assert out["anomaly_flags"] is None and out["conversion_rate"] is None
    assert out["unavailable_metrics"]["anomaly_flags"] == "not_evaluated_for_places"
    assert all(c["anomaly_flags"] is None for c in out["children"])


def test_observed_in_window_counts_superseded_places_current_does_not():
    rows = (_group("p", "Miami", "US", state="superseded", days_ago=25)
            + _group("p", "London", "GB", state="superseded", days_ago=15)
            + _group("p", "Dubai", "AE", days_ago=2))
    current = _summary(rows, window="30d")
    history = _summary(rows, window="30d", basis="observed_in_window")
    assert {c["geo_id"] for c in current["children"]} == {"geo:country:AE"}
    assert {c["geo_id"] for c in history["children"]} == {"geo:country:US", "geo:country:GB", "geo:country:AE"}
    assert history["window_basis"] == "association_recorded_in_window_including_superseded"


def test_a_record_with_no_time_does_not_count_in_a_window():
    row = _fact("p1", "Miami", "US")
    row.pop("last_recorded_at")
    assert _summary([row], window="30d")["entity_count"] == 0
    assert _summary([row])["entity_count"] == 1


def test_entities_report_their_association_roles_not_presence():
    rows = _group("p", "London", "GB") + _group("p", "London", "GB", role="billing_address")
    out = _run(place_entities("t1", level="country", geo_id="geo:country:GB",
                              store=_Store(rows), policies=_Policies()))
    assert out["entities"][0]["association_roles"] == ["billing_address", "observed_presence"]
    assert out["current_presence_asserted"] is False


def test_history_leaves_out_places_erased_before_erasure_covered_history():
    """An erasure that ran before it revoked superseded rows left them superseded."""
    from graph.geo.location_summary import place_entities

    erased_at = utc_now() - timedelta(days=5)
    miami = _group("p", "Miami", "US", state="superseded", days_ago=25)
    for row in miami:
        row["superseded_at"] = (erased_at - timedelta(days=10)).isoformat()
    erasures = [{"tenant_id": "t1", "subject_id": row["subject_id"], "role": "observed_presence",
                 "lifecycle_state": "revoked", "revoke_reason": "dsr_erasure",
                 "revoked_at": erased_at.isoformat()} for row in miami]
    history = _summary(miami + erasures, window="30d", basis="observed_in_window")
    assert history["children"] == [] or all(c["geo_id"] != "geo:country:US" for c in history["children"])
    entities = _run(place_entities("t1", level="city", geo_id="geo:city:US:miami", window="30d",
                                   basis="observed_in_window", store=_Store(miami + erasures),
                                   policies=_Policies()))
    assert not entities.get("entities")
    # A place superseded after the erasure (the person was tracked again) still counts.
    for row in miami:
        row["superseded_at"] = (erased_at + timedelta(days=1)).isoformat()
    again = _summary(miami + erasures, window="30d", basis="observed_in_window")
    assert {c["geo_id"] for c in again["children"]} == {"geo:country:US"}

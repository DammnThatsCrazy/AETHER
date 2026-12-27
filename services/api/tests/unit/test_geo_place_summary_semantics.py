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


def test_hierarchy_crosses_explicit_tenant_links_and_stops_on_conflicts():
    rows = _group("s", "Oakland", "US", parent="geo:admin_subregion:alameda")

    def link(kind, code, parent, tenant="t1"):
        return {"tenant_id": tenant, "subject_id": "s0", "role": "observed_presence",
                "lifecycle_state": "active", "region": {
                    "region_id": f"geo:{kind}:{code}", "region_type": kind, "parent_region_id": parent}}

    rows.extend([
        link("admin_subregion", "alameda", "geo:admin_region:CA"),
        link("admin_region", "CA", "geo:country:US"),
        link("country", "US", "geo:subregion:north"),
        link("subregion", "north", "geo:continent:americas"),
        link("admin_subregion", "alameda", "geo:admin_region:foreign", tenant="t2"),
    ])
    for level, key, child in [("global", None, "geo:continent:americas"),
                              ("continent", "geo:continent:americas", "geo:subregion:north"),
                              ("country", "geo:country:US", "geo:admin_region:CA"),
                              ("admin_region", "geo:admin_region:CA", "geo:admin_subregion:alameda")]:
        summary = _summary(rows, level=level, geo_id=key)
        assert [(r["geo_id"], r["entity_count"]) for r in summary["children"]] == [(child, K)]
    args = dict(level="admin_region", geo_id="geo:admin_region:CA")
    assert _run(place_entities("t1", store=_Store(rows), policies=_Policies(), **args))["total"] == K
    rows.append(link("admin_subregion", "alameda", "geo:admin_region:other"))
    assert _summary(rows, **args)["entity_count"] == "suppressed"
    assert _run(place_entities("t1", store=_Store(rows), policies=_Policies(), **args))["entities"] == []


def test_cyclic_links_never_upgrade_the_observation():
    from graph.geo.location_summary import _region_chain

    region = {"region_id": "geo:city:x", "region_type": "city", "country_code": "CA"}
    chain = _region_chain(region, {"geo:city:x": "geo:admin_region:x", "geo:admin_region:x": "geo:city:x"})
    assert chain["admin_region"] is None and chain["country"] == "geo:country:CA"


def test_agent_and_person_with_same_id_are_distinct_in_summary_and_pages():
    rows = _group("p", "Miami", "US")
    rows += [dict(row, subject_type="agent", role="agent_execution_region") for row in rows]
    assert _summary(rows, window="lifetime")["entity_count"] == 2 * K
    page = _run(place_entities("t1", level="country", geo_id="geo:country:US", limit=2,
                               store=_Store(rows), policies=_Policies()))
    assert page["total"] == 2 * K
    assert [(r["entity_id"], r["subject_type"]) for r in page["entities"]] == [("p0", "agent"), ("p0", "entity")]


def test_history_uses_equal_intervals_distinct_subjects_and_suppression(monkeypatch):
    from graph.geo import location_summary

    now = utc_now()
    monkeypatch.setattr(location_summary, "utc_now", lambda: now)
    rows = []
    for i, days in enumerate((40, 30, 20, 10)):
        for j in range(40):
            us = j < (10, 20, 30, 20)[i]
            fact = _fact(f"p{j}", "Miami" if us else "London", "US" if us else "GB", state="superseded")
            fact["last_recorded_at"] = (now - timedelta(days=days)).isoformat()
            rows.extend([fact, fact.copy()])
    rows.extend(_group("noise", "Berlin", "DE", role="network_egress"))
    rows.append(dict(_fact("future", "Berlin", "DE"), last_recorded_at=now.isoformat()))
    opts = dict(window="40d", basis="observed_in_window")
    def history(records):
        return _summary(records, **opts)["regional_baseline"]["observed_history"]

    result = history(rows)
    assert result["bounds"][-1] == now.isoformat()
    us = result["regions"]["geo:country:US"]
    assert us["shares"] == [0.25, 0.5, 0.75, 0.5]
    assert us["prior_mean"] == 0.5 and us["prior_variance"] == 1 / 24 and us["change"] == 0
    assert "geo:country:DE" not in result["regions"]
    assert history(rows[2:]) is None  # one bucket falls to nine, its complement is protected too
    assert _summary(rows, basis="observed_in_window")["regional_baseline"]["observed_history"] is None
    monkeypatch.setattr(location_summary, "_SCAN_LIMIT", 20)
    assert _summary(rows, **opts)["regional_baseline"] is None


def test_infrastructure_requires_jurisdiction_on_the_same_fact_and_respects_role_floor():
    rows = _group("p", "Berlin", "DE", role="network_egress")
    # Jurisdiction alone is valid evidence. It cannot locate a network endpoint.
    rows.extend({"tenant_id": "t1", "subject_id": f"p{i}", "lifecycle_state": "active",
                 "role": "billing_address", "jurisdiction": {"jurisdiction_id": "billing"}} for i in range(K))
    evidence = _summary(rows)["association_evidence"]
    assert evidence["jurisdictions"] == [{"jurisdiction_id": "billing", "subjects": K}]
    assert evidence["infrastructure_jurisdictions"] == []
    for row in rows[:K - 1]:
        row["jurisdiction"] = {"jurisdiction_id": "egress"}
    assert _summary(rows)["association_evidence"]["infrastructure_jurisdictions"] == []
    rows[K - 1]["jurisdiction"] = {"jurisdiction_id": "egress"}
    evidence = _summary(rows + rows)["association_evidence"]
    assert evidence["infrastructure_jurisdictions"] == [
        {"country": "geo:country:DE", "role": "network_egress", "jurisdiction_id": "egress", "subjects": K}]
    germany = _summary(rows, level="country", geo_id="geo:country:DE")
    assert germany["association_evidence"]["jurisdictions"] == [{"jurisdiction_id": "egress", "subjects": K}]


def test_incomplete_erasure_scan_cannot_disclose_superseded_people(monkeypatch):
    from graph.geo import location_summary
    from governance.consent.erasure_jobs import LOCATION_FACT_ERASURE_REASON

    rows = _group("p", "London", "GB", state="superseded")
    rows.extend(dict(r, lifecycle_state="revoked", revoke_reason=LOCATION_FACT_ERASURE_REASON,
                     revoked_at=utc_now().isoformat()) for r in _group("other", "Paris", "FR"))
    monkeypatch.setattr(location_summary, "_SCAN_LIMIT", K)
    history = _summary(rows, basis="observed_in_window")
    assert history["truncated"] and not history["children"]
    page = _run(place_entities("t1", level="country", geo_id="geo:country:GB", basis="observed_in_window",
                               store=_Store(rows), policies=_Policies()))
    assert page["truncated"] and not page["entities"]


def test_current_authorities_are_scoped_suppressed_and_not_projected_into_history(monkeypatch):
    from actions.agent import deployments

    rows = _group("agent", "Berlin", "DE", role="agent_execution_region")
    records = []
    for index, row in enumerate(rows):
        key = f"private-key-{index}"
        rights = f"agent_deployment:{key}"
        row.update(subject_type="agent", validation_version="v1", rights_ref=rights, evidence_refs=[rights],
                   jurisdiction={"jurisdiction_id": "DE", "kind": "country", "policy_scope_ref": "private-policy"})
        records.append(dict(id=key, tenant_id="t1", agent_id=row["subject_id"], status="active",
                            agent_source_namespace="sdk", environment="production", external_platform="api_agent",
                            authorized_execution_countries=["FR"]))

    class Registry:
        async def list(self, tenant_id, status):
            assert (tenant_id, status) == ("t1", "active")
            return records

    monkeypatch.setattr(deployments, "get_deployment_repository", Registry)
    key = "current_authority_coverage"
    result = _summary(rows + rows)[key]
    assert result["jurisdiction_policy_scopes"] == [{"jurisdiction_id": "DE", "kind": "country", "subjects": K}]
    assert result["registered_deployments"] == [
        {"country": "geo:country:DE", "environment": "production", "platform": "api_agent",
         "territory": "outside_declaration", "subjects": K}]
    assert "private" not in str(result)
    assert _summary(rows, basis="observed_in_window")[key] is None
    assert _summary(rows + [{**rows[0], "jurisdiction": {**rows[0]["jurisdiction"], "policy_scope_ref": "other"}}]
                    )[key]["jurisdiction_policy_scopes"] == []
    for patch in [dict(conflict_state="disputed"), dict(valid_to=utc_now().isoformat()), dict(evidence_refs=[]),
                  dict(subject_type="person"), dict(rights_ref="agent_deployment:unknown")]:
        assert not _summary([{**rows[0], **patch}, *rows[1:]])[key]["registered_deployments"]
    for patch in [dict(status="revoked"), dict(tenant_id="t2"), dict(agent_id="different")]:
        with monkeypatch.context() as change:
            for field, value in patch.items():
                change.setitem(records[0], field, value)
            assert not _summary(rows)[key]["registered_deployments"]

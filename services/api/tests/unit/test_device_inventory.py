"""Workstream E, Task 4: ``devices list`` inventory (T05).

One person's registered installations, each with the newest runtime
evidence that names it by exact installation ID, and a coverage ratio over
the installations still eligible (not revoked).
"""

from __future__ import annotations

from typing import Any, Optional

import pytest

from ingestion.mobile.inventory import DeviceInventoryReader

TENANT = "tenant-a"
SCOPE = f"t:{TENANT}"
START = "2026-12-01T00:00:00+00:00"
END = "2026-12-08T00:00:00+00:00"


def _inst(installation_id: str, **over: Any) -> dict[str, Any]:
    row = {
        "id": installation_id,
        "tenant_scope": SCOPE,
        "principal_id": "user-7",
        "app_kind": "aether-mobile",
        "platform": "ios",
        "bundle_id": "com.example.app",
        "environment": "production",
        "trust_state": "trusted",
        "device_name": "Ana's iPhone",
        "app_version": "1.4.0",
        "distribution_profile": "app_store",
        "push_token": "tok-secret",
        "created_at": "2026-11-01T00:00:00+00:00",
        "updated_at": "2026-11-01T00:00:00+00:00",
        "revoked_at": None,
    }
    row.update(over)
    return row


class FakeSources:
    def __init__(
        self,
        installations: Optional[list[dict]] = None,
        reports: Optional[list[dict]] = None,
        facts: Optional[list[dict]] = None,
        fail: tuple[str, ...] = (),
    ) -> None:
        self._installations = installations or []
        self._reports = reports or []
        self._facts = facts or []
        self._fail = fail

    async def installations(self, tenant_id: str, principal_id: str) -> list[dict]:
        if "installations" in self._fail:
            raise RuntimeError("down")
        return [
            r
            for r in self._installations
            if r["tenant_scope"] == f"t:{tenant_id}" and r["principal_id"] == principal_id
        ]

    async def client_reports(self, tenant_id: str, start: str, end: str) -> list[dict]:
        if "client_reports" in self._fail:
            raise RuntimeError("down")
        return [r for r in self._reports if r["tenant_id"] == tenant_id]

    async def model_calls(self, tenant_id: str, start: str, end: str) -> list[dict]:
        if "model_calls" in self._fail:
            raise RuntimeError("down")
        return [f for f in self._facts if f["tenant_id"] == tenant_id]


async def _list(sources: FakeSources, **kw: Any) -> dict[str, Any]:
    return await DeviceInventoryReader(sources).list(
        TENANT, "user-7", start=kw.pop("start", START), end=kw.pop("end", END), **kw
    )


@pytest.mark.asyncio
async def test_two_phones_for_one_person_both_appear():
    out = await _list(FakeSources([_inst("inst-1"), _inst("inst-2", platform="android")]))
    assert sorted(d["installation_id"] for d in out["devices"]) == ["inst-1", "inst-2"]
    assert out["coverage"]["eligible"] == 2


@pytest.mark.asyncio
async def test_revoked_installation_is_listed_and_not_eligible():
    out = await _list(
        FakeSources(
            [_inst("inst-1"), _inst("inst-2", revoked_at="2026-11-20T00:00:00+00:00")],
            reports=[{"tenant_id": TENANT, "installation_id": "inst-1",
                      "observed_at": "2026-12-02T00:00:00+00:00"}],
        )
    )
    by_id = {d["installation_id"]: d for d in out["devices"]}
    assert by_id["inst-2"]["state"] == "revoked"
    assert by_id["inst-1"]["state"] == "registered"
    assert out["coverage"] == {"with_evidence": 1, "eligible": 1, "ratio": 1.0}


@pytest.mark.asyncio
async def test_evidence_joins_only_on_exact_installation_id():
    out = await _list(
        FakeSources(
            [_inst("inst-1")],
            reports=[{"tenant_id": TENANT, "installation_id": "inst-1x",
                      "observed_at": "2026-12-02T00:00:00+00:00"},
                     {"tenant_id": TENANT, "installation_id": "INST-1",
                      "observed_at": "2026-12-02T00:00:00+00:00"}],
            facts=[{"tenant_id": TENANT, "executing_installation_id": "inst-1",
                    "request_installation_id": None,
                    "observed_at": "2026-12-03T00:00:00+00:00"},
                   {"tenant_id": TENANT, "executing_installation_id": "inst-1",
                    "request_installation_id": None,
                    "observed_at": "2026-12-09T00:00:00+00:00"}],
        )
    )
    (device,) = out["devices"]
    assert device["last_evidence_at"] == "2026-12-03T00:00:00+00:00"
    assert device["roles"] == ["executor"]
    assert out["coverage"]["with_evidence"] == 1


@pytest.mark.asyncio
async def test_roles_come_from_how_the_installation_was_named():
    out = await _list(
        FakeSources(
            [_inst("inst-1")],
            reports=[{"tenant_id": TENANT, "installation_id": "inst-1",
                      "observed_at": "2026-12-02T00:00:00+00:00"}],
            facts=[{"tenant_id": TENANT, "executing_installation_id": None,
                    "request_installation_id": "inst-1",
                    "observed_at": "2026-12-01T05:00:00+00:00"}],
        )
    )
    (device,) = out["devices"]
    assert device["roles"] == ["reporter", "requester"]
    assert device["last_evidence_at"] == "2026-12-02T00:00:00+00:00"


@pytest.mark.asyncio
async def test_no_device_name_push_token_or_raw_identifier_is_returned():
    out = await _list(FakeSources([_inst("inst-1")]))
    (device,) = out["devices"]
    assert set(device) == {
        "installation_id", "platform", "app_kind", "environment", "app_version",
        "roles", "registered_at", "last_evidence_at", "state", "gaps",
    }
    text = repr(out)
    for secret in ("Ana", "tok-secret", "com.example.app"):
        assert secret not in text


@pytest.mark.asyncio
async def test_unknown_eligible_count_gives_null_ratio():
    out = await _list(FakeSources([_inst("inst-1")], fail=("installations",)))
    assert out["devices"] == []
    assert out["coverage"] == {"with_evidence": None, "eligible": None, "ratio": None}
    assert out["state"] == "unavailable"


@pytest.mark.asyncio
async def test_zero_eligible_gives_null_ratio():
    out = await _list(FakeSources([_inst("inst-1", revoked_at="2026-11-20T00:00:00+00:00")]))
    assert out["coverage"] == {"with_evidence": 0, "eligible": 0, "ratio": None}


@pytest.mark.asyncio
async def test_evidence_source_failure_is_a_gap_not_zero():
    out = await _list(FakeSources([_inst("inst-1")], fail=("model_calls",)))
    (device,) = out["devices"]
    assert device["last_evidence_at"] is None
    assert "evidence_partial" in device["gaps"]
    assert out["coverage"]["with_evidence"] is None
    assert out["coverage"]["ratio"] is None
    assert out["state"] == "partial"


@pytest.mark.asyncio
async def test_cursor_pages_through_devices():
    sources = FakeSources([_inst(f"inst-{i}", created_at=f"2026-11-0{i}T00:00:00+00:00")
                           for i in range(1, 6)])
    first = await _list(sources, limit=2)
    assert [d["installation_id"] for d in first["devices"]] == ["inst-5", "inst-4"]
    second = await _list(sources, limit=2, cursor=first["next_cursor"])
    assert [d["installation_id"] for d in second["devices"]] == ["inst-3", "inst-2"]
    third = await _list(sources, limit=2, cursor=second["next_cursor"])
    assert [d["installation_id"] for d in third["devices"]] == ["inst-1"]
    assert third["next_cursor"] is None
    assert third["coverage"]["eligible"] == 5


@pytest.mark.asyncio
async def test_bad_cursor_and_inverted_window_are_rejected():
    sources = FakeSources([_inst("inst-1")])
    with pytest.raises(ValueError):
        await _list(sources, cursor="not-a-cursor")
    with pytest.raises(ValueError):
        await _list(sources, start=END, end=START)


@pytest.mark.asyncio
async def test_repository_sources_list_registered_installations():
    import uuid

    from ingestion.mobile.inventory import RepositoryDeviceInventorySources
    from repositories.installation_repo import get_installation_repository

    tenant = f"tenant-{uuid.uuid4().hex[:8]}"
    repo = get_installation_repository()
    for iid in ("inst-a", "inst-b"):
        await repo.register(
            tenant_scope=f"t:{tenant}", principal_id="user-7", installation_id=f"{tenant}-{iid}",
            app_kind="aether-mobile", platform="ios", bundle_id="com.example.app",
            environment="production", device_name="Ana's iPhone", app_version="1.0.0",
        )
    out = await DeviceInventoryReader(RepositoryDeviceInventorySources()).list(
        tenant, "user-7", start=START, end=END
    )
    assert sorted(d["installation_id"] for d in out["devices"]) == [f"{tenant}-inst-a", f"{tenant}-inst-b"]
    assert "Ana" not in repr(out)
    other = await DeviceInventoryReader(RepositoryDeviceInventorySources()).list(
        "tenant-other", "user-7", start=START, end=END
    )
    assert other["devices"] == []


@pytest.mark.asyncio
async def test_old_evidence_never_crowds_out_the_window(monkeypatch):
    """The window applies before the cap, and hitting the cap keeps what was read."""
    import dataclasses
    import uuid

    from config.settings import settings
    from ingestion.mobile import inventory
    from ingestion.silver.projectors.ai_client_observation_projector import AI_CLIENT_OBSERVATIONS_STORE
    from shared.store import get_store
    from value.economic.ai_aggregation import AI_EXECUTION_FACTS_STORE

    monkeypatch.setattr(settings, "ai_economics", dataclasses.replace(
        settings.ai_economics, execution_facts_enabled=True))
    monkeypatch.setattr(inventory, "MAX_EVIDENCE_ROWS", 3)
    tenant = f"tenant-{uuid.uuid4().hex[:8]}"

    async def write(store: str, field: str, installation: str, i: int, at: str) -> None:
        await get_store(store).set(f"{tenant}:{installation}:{i}", {
            "tenant_id": tenant, field: installation, "observed_at": at, "invocation_id": f"{installation}-{i}"})

    for store, field in ((AI_CLIENT_OBSERVATIONS_STORE, "installation_id"),
                         (AI_EXECUTION_FACTS_STORE, "executing_installation_id")):
        for i in range(5):
            await write(store, field, "inst-old", i, "2026-10-01T00:00:00Z")
        await write(store, field, "inst-1", 0, "2026-12-02T00:00:00+00:00")

    class Sources(inventory.RepositoryDeviceInventorySources):
        async def installations(self, tenant_id: str, principal_id: str) -> list[dict]:
            return [_inst("inst-1", tenant_scope=f"t:{tenant}")]

    read = lambda: DeviceInventoryReader(Sources()).list(tenant, "user-7", start=START, end=END)  # noqa: E731
    out = await read()
    assert out["state"] == "complete"
    assert out["devices"][0]["roles"] == ["executor", "reporter"]
    assert out["coverage"]["ratio"] == 1.0

    for i in range(1, 5):
        await write(AI_CLIENT_OBSERVATIONS_STORE, "installation_id", "inst-1", i, "2026-12-03T00:00:00+00:00")
    out = await read()
    assert out["state"] == "partial" and out["coverage"]["ratio"] is None
    assert out["devices"][0]["roles"] == ["executor", "reporter"]

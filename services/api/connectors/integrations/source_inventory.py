"""Every source that brings data into one workspace, whichever system connected it.

Connections live in several stores: the native connector settings, the Universal
Provider Runtime, the financial accounts Aether reads itself, the older
measurement connectors, the server API feed, and collectors that run at the
tenant and only send reports. This module reads them side by side. It owns no
state, starts nothing and is not another runtime: each store keeps its own
lifecycle and remains the authority for it.

Rules:

* One entry per connection. Two connections of one provider, and two accounts of
  one connection, never collapse into one.
* ``hosting`` says who collects: ``aether`` holds the connection and reads, and
  ``tenant`` runs a collector of its own that Aether cannot start, stop or check.
* A store that cannot be read is named in ``systems`` as ``unavailable``. It is
  never shown as a workspace without sources.
* No credential, credential reference, configuration value or subject appears.
* The reserved ``olympus`` scope is read with the same function and is never
  mixed into a tenant's answer.
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Iterable, Optional

from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.integrations.source_inventory")

MAX_CONNECTIONS = 500
#: Collectors and feeds have no connection record, so they are found from their newest rows.
RECENT_ROWS = 500
MAX_RUNS = 500

Read = Callable[[str], Awaitable[tuple[list[dict[str, Any]], bool]]]


def _text(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def _entry(
    system: str, connection: str, *, provider: str, capability: str, hosting: str, state: str,
    label: str = "", accounts: Iterable[dict[str, Any]] = (), streams: Iterable[dict[str, Any]] = (),
    last_activity_at: Any = None, rights_sources: Iterable[str] = (),
) -> dict[str, Any]:
    return {
        "source_id": f"{system}:{connection}", "system": system, "connection_id": connection,
        "provider": provider, "capability": capability, "hosting": hosting, "label": label or provider,
        "state": state, "accounts": list(accounts), "streams": list(streams),
        "last_activity_at": str(last_activity_at) if last_activity_at else None,
        "_rights_sources": list(rights_sources),
    }


async def _native(tenant: str) -> tuple[list[dict[str, Any]], bool]:
    from connectors.integrations.connectors.service import connector_service

    rows = await connector_service.repo.find_many(filters={"tenant_id": tenant}, limit=MAX_CONNECTIONS + 1)
    return [_entry(
        "native_connector", str(row.get("connector_type")), provider=str(row.get("connector_type")),
        capability="ingestion.connector", hosting="aether", label=str(row.get("name") or ""),
        state="enabled" if row.get("enabled") else "disabled", last_activity_at=row.get("last_synced_at"),
    ) for row in rows[:MAX_CONNECTIONS]], len(rows) > MAX_CONNECTIONS


async def _provider(tenant: str) -> tuple[list[dict[str, Any]], bool]:
    from connectors.provider_runtime.connection import ProviderConnectionRepository
    from connectors.provider_runtime.rights_admission import provider_account_source_id, provider_stream_source_id
    from journeys.comms.sync_runs import SyncRunRepository
    from shared.integration_contracts.catalog import manifest_by_identity

    rows = await ProviderConnectionRepository().find_many(filters={"tenant_id": tenant}, limit=MAX_CONNECTIONS + 1)
    runs = await SyncRunRepository().list_for_tenant(tenant, limit=MAX_RUNS) if rows else []
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    for run in runs:  # Newest first, so the first one per account stays.
        newest.setdefault((str(run.get("connector_instance_id")), str(run.get("provider_account_id") or "")), run)

    def last_run(connection: str, account: str) -> Optional[dict[str, Any]]:
        run = newest.get((connection, account))
        return run and {name: run.get(name) for name in (
            "status", "started_at", "completed_at", "records_received", "records_rejected", "safe_error_code",
            "reconciliation_status")}

    found = []
    for row in rows[:MAX_CONNECTIONS]:
        connection, identity = str(row.get("connection_id") or row.get("id")), str(row.get("provider_identity") or "")
        family, _, capability = identity.partition(".")
        manifest = manifest_by_identity.get(identity)
        accounts = [str(account) for account in row.get("selected_accounts") or []]
        streams = [stream.stream_id for stream in manifest.streams] if manifest else []
        found.append(_entry(
            "provider_connection", connection, provider=family, capability=capability, hosting="aether",
            label=str(row.get("display_name") or ""), state=_text(row.get("state")) or "unknown",
            accounts=[{"account_id": account, "last_run": last_run(connection, account)} for account in accounts]
            or ([{"account_id": None, "last_run": run}] if (run := last_run(connection, "")) else []),
            streams=[{"stream": stream} for stream in streams],
            last_activity_at=row.get("last_successful_sync_at"),
            rights_sources=[*(provider_account_source_id(connection, account) for account in accounts),
                            *(provider_stream_source_id(connection, stream) for stream in streams)]))
    return found, len(rows) > MAX_CONNECTIONS or len(runs) >= MAX_RUNS


async def _financial(tenant: str) -> tuple[list[dict[str, Any]], bool]:
    from actions.agentic_observability.financial_accounts import (
        MAX_CONNECTIONS as most,
    )
    from actions.agentic_observability.financial_accounts import FinancialConnectionRepository
    from actions.agentic_observability.mcp_feed import account_rights_source

    rows = await FinancialConnectionRepository().all(tenant)
    return [_entry(
        "financial_account", row["id"], provider=str(row.get("provider")), capability="account.read",
        hosting="aether", label=str(row.get("label") or ""),
        state="paused" if row.get("status") == "paused" else str(row.get("state") or "new"),
        accounts=[{"account_id": row["id"], "access": row.get("access")}],
        streams=[{"stream": name, **{key: (known or {}).get(key) for key in ("state", "through", "reports", "gaps")}}
                 for name, known in sorted((row.get("sources") or {}).items())],
        last_activity_at=row.get("checked_at"), rights_sources=[account_rights_source(row["id"])],
    ) for row in rows[:most]], len(rows) > most


async def _measurement(tenant: str) -> tuple[list[dict[str, Any]], bool]:
    from journeys.measurement.repositories.measurement_connector_repo import MeasurementConnectorRepository

    rows = await MeasurementConnectorRepository().list_for_tenant(tenant)
    return [_entry(
        "measurement_connector", str(row.get("connector_id")), provider=str(row.get("connector_type")),
        capability="measurement.connector", hosting="aether", label=str(row.get("name") or ""),
        state=str(row.get("status") or "unknown"), last_activity_at=row.get("last_success_at"),
    ) for row in rows[:MAX_CONNECTIONS]], len(rows) > MAX_CONNECTIONS


async def _collectors(tenant: str) -> tuple[list[dict[str, Any]], bool]:
    from actions.agentic_observability.financial_accounts import FinancialConnectionRepository
    from actions.agentic_observability.mcp_feed import feed_rights_source, stored_rights_source
    from repositories.lake import BronzeRepository

    accounts = [row["id"] for row in await FinancialConnectionRepository().all(tenant)]
    rows = await BronzeRepository("sdk_events").find_feed_page(tenant, limit=RECENT_ROWS)
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        source, feed = stored_rights_source(payload, accounts), (payload.get("properties") or {}).get("mcpFeed") or {}
        name = str(feed.get("integration_id") or "")
        if not name or source != feed_rights_source(name):
            continue  # Aether read this one itself, and its connection is listed already.
        entry = found.setdefault(name, _entry(
            "tenant_collector", name, provider=str(feed.get("provider")), capability="financial.report",
            hosting="tenant", state="reporting", last_activity_at=row.get("received_at"), rights_sources=[source]))
        stream = f"{feed.get('server_name')}.{feed.get('tool_name')}"
        known = next((item for item in entry["streams"] if item["stream"] == stream), None)
        if known is None:
            entry["streams"].append({"stream": stream, "channel": feed.get("channel", "mcp"),
                                     "through": feed.get("observed_at"), "recent_reports": 1})
        else:
            known["recent_reports"] += 1
    return list(found.values()), len(rows) >= RECENT_ROWS


async def _feeds(tenant: str) -> tuple[list[dict[str, Any]], bool]:
    from ingestion.ingestion.feed_rights import feed_source_id
    from repositories.lake import BronzeRepository

    rows = await BronzeRepository("feeds").find_page_desc(filters={"tenant_id": tenant}, limit=RECENT_ROWS)
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        source = str(row.get("source") or "")
        if source:
            found.setdefault(source, _entry(
                "server_feed", source, provider=source, capability="feed.ingest", hosting="tenant",
                state="reporting", last_activity_at=row.get("created_at"), rights_sources=[feed_source_id(source)]))
    return list(found.values()), len(rows) >= RECENT_ROWS


SYSTEMS: dict[str, Read] = {
    "native_connector": _native, "provider_connection": _provider, "financial_account": _financial,
    "measurement_connector": _measurement, "tenant_collector": _collectors, "server_feed": _feeds,
}


async def _grants(tenant: str) -> Optional[dict[str, list[Any]]]:
    from connectors.integrations.data_rights.service import data_rights_service

    try:
        by_source: dict[str, list[Any]] = {}
        for grant in await data_rights_service.list_grants(tenant_id=tenant):
            by_source.setdefault(grant.source_id, []).append(grant)
        return by_source
    except Exception as exc:  # noqa: BLE001 - shown as unknown, never as granted
        logger.warning("source inventory could not read grants: %s", type(exc).__name__)
        return None


def _rights(sources: list[str], grants: Optional[dict[str, list[Any]]]) -> list[dict[str, Any]]:
    """What the grant ledger records. Whether a use is allowed is decided at ingestion, not here."""
    shown = []
    for source in sources:
        held = (grants or {}).get(source, [])
        active = [grant for grant in held if _text(grant.status) == "active" and grant.revoked_at is None]
        shown.append({
            "rights_source": source,
            "grant": "unknown" if grants is None else "recorded" if active else "withdrawn" if held else "none",
            "relationship": active[0].source_relationship if len(active) == 1 else None,
        })
    return shown


async def source_inventory(tenant_id: str) -> dict[str, Any]:
    """All sources of one scope: a tenant, or ``olympus`` for Aether's own."""
    if not tenant_id:
        raise ValueError("a source inventory needs a scope")

    async def read(name: str, reader: Read) -> tuple[str, Optional[tuple[list[dict[str, Any]], bool]]]:
        try:
            return name, await reader(tenant_id)
        except Exception as exc:  # noqa: BLE001 - one store never hides the others
            metrics.increment("source_inventory_unavailable_total", labels={"system": name})
            logger.warning("source inventory could not read %s: %s", name, type(exc).__name__)
            return name, None

    results = await asyncio.gather(*(read(name, reader) for name, reader in SYSTEMS.items()))
    grants = await _grants(tenant_id)
    items, systems = [], {}
    for name, result in results:
        if result is None:
            systems[name] = {"status": "unavailable", "count": None, "complete": False}
            continue
        entries, truncated = result
        systems[name] = {"status": "read", "count": len(entries), "complete": not truncated}
        for entry in entries:
            sources = entry.pop("_rights_sources")
            items.append({**entry, "rights": _rights(sources, grants)})
    items.sort(key=lambda item: (item["provider"], item["source_id"]))
    return {"scope": tenant_id, "items": items, "count": len(items), "systems": systems,
            "complete": grants is not None and all(system["complete"] for system in systems.values())}


__all__ = ["SYSTEMS", "source_inventory"]

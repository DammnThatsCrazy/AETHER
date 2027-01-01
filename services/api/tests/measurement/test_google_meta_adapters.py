"""Google and Meta adapters keep history, real currency and exact amounts."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from journeys.measurement.connectors import meta_ads as meta_module
from journeys.measurement.connectors.google_ads import GoogleAdsConnector
from journeys.measurement.connectors.meta_ads import MetaAdsConnector
from journeys.measurement.connectors.writer import WriteResult

START = datetime(2026, 11, 1, tzinfo=timezone.utc)
END = datetime(2026, 11, 1, 23, 59, 59, tzinfo=timezone.utc)


class _CapturingWriter:
    def __init__(self):
        self.metrics = []

    async def write_metrics(self, tenant_id, connector_id, metrics_list, **_):
        self.metrics.extend(metrics_list)
        return WriteResult(spend_records_written=len(metrics_list))


def _google_row(micros: int, currency: str = "EUR", tz: str = "Europe/Berlin"):
    return SimpleNamespace(
        campaign=SimpleNamespace(id=42, name="Spring"),
        customer=SimpleNamespace(currency_code=currency, time_zone=tz),
        segments=SimpleNamespace(date="2026-11-01"),
        metrics=SimpleNamespace(impressions=100, clicks=5, cost_micros=micros),
    )


class _GoogleClient:
    def __init__(self, rows):
        self.queries: list[str] = []
        self._rows = rows

    def get_service(self, _name):
        client = self

        class _Service:
            def search(self, customer_id, query, timeout):
                client.queries.append(query)
                return list(client._rows)

        return _Service()


def _google(rows):
    connector = GoogleAdsConnector("conn-g", "t-1", {"customer_id": "123"}, {})
    client = _GoogleClient(rows)
    writer = _CapturingWriter()
    connector._writer = writer

    async def _client():
        return client

    connector._get_client = _client
    return connector, client, writer


@pytest.mark.asyncio
async def test_google_query_includes_paused_history():
    connector, client, _ = _google([_google_row(1_000_000)])
    await connector.backfill(START, END)
    query = client.queries[0]
    assert "campaign.status" not in query
    assert "customer.currency_code" in query
    assert "customer.time_zone" in query


@pytest.mark.asyncio
async def test_google_micros_exact_decimal():
    connector, _, writer = _google([_google_row(1_234_567)])
    await connector.backfill(START, END)
    assert writer.metrics[0].spend == Decimal("1.234567")


@pytest.mark.asyncio
async def test_google_currency_and_timezone_from_account():
    connector, _, writer = _google([_google_row(5_000_000, "EUR", "Europe/Berlin")])
    await connector.backfill(START, END)
    assert writer.metrics[0].currency == "EUR"
    assert writer.metrics[0].source_timezone == "Europe/Berlin"


@pytest.mark.asyncio
async def test_google_row_without_currency_is_rejected():
    connector, _, writer = _google([_google_row(5_000_000, currency="")])
    result = await connector.backfill(START, END)
    assert writer.metrics == []
    assert result.errors


class _Resp:
    status = 200

    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body

    async def text(self):
        return ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _fake_aiohttp(calls, rows):
    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def get(self, url, params=None, timeout=None):
            calls.append((url, dict(params or {})))
            return _Resp({"data": rows, "paging": {}})

    return SimpleNamespace(ClientSession=_Session, ClientTimeout=lambda total: None)


def _meta(monkeypatch, rows, **config):
    calls: list = []
    import sys
    monkeypatch.setitem(sys.modules, "aiohttp", _fake_aiohttp(calls, rows))
    cfg = {"access_token": "token-0123456789", "ad_account_id": "act_1", **config}
    connector = MetaAdsConnector("conn-m", "t-1", cfg, {})
    writer = _CapturingWriter()
    connector._writer = writer
    return connector, calls, writer


_META_ROW = {"campaign_id": "c-1", "campaign_name": "Spring", "impressions": "10", "clicks": "1",
             "spend": "12.34", "date_start": "2026-11-01", "date_stop": "2026-11-01",
             "account_currency": "GBP"}


@pytest.mark.asyncio
async def test_meta_default_version_and_override(monkeypatch):
    connector, calls, _ = _meta(monkeypatch, [_META_ROW])
    await connector.backfill(START, END)
    assert "/v26.0/" in calls[0][0]
    assert meta_module.DEFAULT_API_VERSION == "v26.0"
    connector, calls, _ = _meta(monkeypatch, [_META_ROW], api_version="v25.0")
    await connector.backfill(START, END)
    assert "/v25.0/" in calls[0][0]


@pytest.mark.asyncio
async def test_meta_requests_account_currency(monkeypatch):
    connector, calls, writer = _meta(monkeypatch, [_META_ROW])
    await connector.backfill(START, END)
    assert "account_currency" in calls[0][1]["fields"].split(",")
    assert writer.metrics[0].currency == "GBP"
    assert writer.metrics[0].spend == Decimal("12.34")


@pytest.mark.asyncio
async def test_meta_row_without_currency_is_rejected(monkeypatch):
    row = {k: v for k, v in _META_ROW.items() if k != "account_currency"}
    connector, _, writer = _meta(monkeypatch, [row])
    result = await connector.backfill(START, END)
    assert writer.metrics == []
    assert result.errors

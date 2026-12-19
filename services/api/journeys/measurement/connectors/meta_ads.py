"""Meta Ads connector — imports campaign spend via Meta Marketing API."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from journeys.measurement.connectors.base import BaseConnector, ConnectorHealth, SyncResult
from journeys.measurement.connectors.writer import CampaignMeasurementWriter, ExternalCampaignMetric

logger = logging.getLogger("aether.measurement.connectors.meta_ads")

_CONNECTOR_TYPE = "meta_ads"
#: Graph API v19.0 is retired. Pin a supported release; override per connector
#: with config ``api_version`` when Meta deprecates this one.
DEFAULT_API_VERSION = "v26.0"


class MetaAdsConnector(BaseConnector):
    """Meta Ads (Facebook/Instagram) spend connector via Meta Marketing API.

    Required config keys (stored encrypted in measurement_connectors.config):
      - access_token: Long-lived Meta user access token or system user token
      - ad_account_id: Meta ad account ID (format: act_<id>)

    Cursor state:
      - last_sync_date: ISO date string of the last successfully synced day

    Rate limits: Meta throttles per-ad-account; uses cursor-based pagination
    (after parameter) to fetch without offset drift.
    Incremental sync fetches the last 3 days to handle late data delivery.
    """

    connector_type = _CONNECTOR_TYPE

    def __init__(self, connector_id: str, tenant_id: str, config: dict[str, Any], cursor_state: dict[str, Any]) -> None:
        super().__init__(connector_id, tenant_id, config, cursor_state)
        self._writer = CampaignMeasurementWriter()

    async def sync_incremental(self, cursor: dict[str, Any]) -> SyncResult:
        last_date_str = cursor.get("last_sync_date")
        if last_date_str:
            try:
                start = date.fromisoformat(last_date_str) - timedelta(days=3)
            except ValueError:
                start = date.today() - timedelta(days=3)
        else:
            start = date.today() - timedelta(days=3)

        end = self.incremental_end(start)
        return await self.backfill(
            datetime(start.year, start.month, start.day, tzinfo=timezone.utc),
            datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=timezone.utc),
        )

    async def backfill(self, start: datetime, end: datetime) -> SyncResult:
        errors: list[str] = []
        started_at = datetime.now(timezone.utc)
        account_id = str(self._config.get("ad_account_id", ""))

        try:
            if not await self.validate_credentials():
                raise RuntimeError("Meta Ads credentials unavailable")
            from decimal import Decimal
            rows = await self._fetch_spend(start.date(), end.date())
            metrics_list: list[ExternalCampaignMetric] = []
            for row in rows:
                currency = str(row.get("account_currency") or "").strip().upper()
                if not currency:
                    # Never assume a billing currency the provider did not report.
                    errors.append(f"Meta Ads row for campaign {row.get('campaign_id')} has no account currency; skipped")
                    continue
                period_start = datetime.combine(
                    date.fromisoformat(str(row["date_start"])), datetime.min.time()
                ).replace(tzinfo=timezone.utc)
                period_end = period_start + timedelta(days=1)
                metrics_list.append(ExternalCampaignMetric(
                    platform=_CONNECTOR_TYPE,
                    external_account_id=account_id,
                    external_campaign_id=str(row.get("campaign_id", "")),
                    external_campaign_name=row.get("campaign_name"),
                    period_start=period_start,
                    period_end=period_end,
                    impressions=int(row.get("impressions", 0)),
                    clicks=int(row.get("clicks", 0)),
                    spend=Decimal(str(row.get("spend", "0"))),
                    currency=currency,
                    raw_dimensions={"date_start": str(row.get("date_start"))},
                ))

            write_result = await self._writer.write_metrics(
                self.tenant_id, self.connector_id, metrics_list
            )
            errors.extend(write_result.errors)
            spend_written = write_result.spend_records_written

        except Exception as exc:
            errors.append(str(exc))
            logger.exception("Meta Ads sync failed: connector=%s", self.connector_id)
            spend_written = 0

        return SyncResult(
            connector_id=self.connector_id,
            connector_type=_CONNECTOR_TYPE,
            spend_records_written=spend_written,
            conversion_records_written=0,
            touchpoint_records_written=0,
            errors=errors,
            cursor_state=self.committed_cursor(errors, {"last_sync_date": end.date().isoformat()}),
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
        )

    async def health_check(self) -> ConnectorHealth:
        try:
            valid = await self.validate_credentials()
            if not valid:
                return ConnectorHealth(
                    connector_id=self.connector_id,
                    connector_type=_CONNECTOR_TYPE,
                    healthy=False,
                    status_message="Invalid or expired access token",
                )
            return ConnectorHealth(
                connector_id=self.connector_id,
                connector_type=_CONNECTOR_TYPE,
                healthy=True,
                status_message="Connected",
            )
        except Exception as exc:
            return ConnectorHealth(
                connector_id=self.connector_id,
                connector_type=_CONNECTOR_TYPE,
                healthy=False,
                status_message=str(exc)[:200],
            )

    async def validate_credentials(self) -> bool:
        token = self._config.get("access_token")
        return bool(token and len(token) > 10 and self._config.get("ad_account_id"))

    async def _fetch_spend(self, start_date: date, end_date: date) -> list[dict[str, Any]]:
        try:
            import aiohttp  # type: ignore[import]
        except ImportError:
            raise RuntimeError("aiohttp not installed — Meta Ads connector unavailable")

        token = self._config.get("access_token")
        ad_account_id = self._config.get("ad_account_id")
        api_version = str(self._config.get("api_version") or DEFAULT_API_VERSION)
        url = f"https://graph.facebook.com/{api_version}/{ad_account_id}/insights"
        params = {
            "access_token": token,
            "fields": "campaign_id,campaign_name,impressions,clicks,spend,account_currency,date_start,date_stop",
            "level": "campaign",
            "time_range": f'{{"since":"{start_date}","until":"{end_date}"}}',
            "time_increment": 1,
            "limit": 500,
        }

        rows = []
        async with aiohttp.ClientSession() as session:
            after: Optional[str] = None
            while True:
                if after:
                    params["after"] = after
                async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                    if resp.status != 200:
                        text = await resp.text()
                        raise RuntimeError(f"Meta API error {resp.status}: {text[:200]}")
                    body = await resp.json()

                data = body.get("data", [])
                rows.extend(data)

                paging = body.get("paging", {})
                cursors = paging.get("cursors", {})
                after = cursors.get("after")
                if not after or not data:
                    break

        return rows

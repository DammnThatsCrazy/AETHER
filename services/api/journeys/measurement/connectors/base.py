"""BaseConnector ABC — interface for all measurement connectors."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Optional

from shared.logger.logger import metrics


@dataclass
class SyncResult:
    connector_id: str
    connector_type: str
    spend_records_written: int
    conversion_records_written: int
    touchpoint_records_written: int
    errors: list[str] = field(default_factory=list)
    cursor_state: dict[str, Any] = field(default_factory=dict)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        # Every sync ends in exactly one result, whether it failed at login, at
        # the provider or while writing, so CampaignSourceSyncFailed sees them all.
        metrics.increment(
            "campaign_source_sync_total",
            labels={"platform": self.connector_type, "status": "success" if self.success else "error"},
        )

    @property
    def success(self) -> bool:
        return len(self.errors) == 0


@dataclass
class ConnectorHealth:
    connector_id: str
    connector_type: str
    healthy: bool
    status_message: str
    last_success_at: Optional[datetime] = None
    lag_minutes: Optional[int] = None


#: Largest date range one incremental sync fetches. A cursor held by failed
#: syncs would otherwise widen every run until provider limits time it out.
MAX_INCREMENTAL_WINDOW_DAYS = 31

_CONFIGURED_CURRENCY_KEYS = ("currency", "account_currency", "billing_currency")

UNPRICED_ROW_ERROR = "{connector}: rows skipped, provider reported no billing currency"


def has_configured_currency(config: dict[str, Any]) -> bool:
    """True when connector config names the account's billing currency."""
    return any(str(config.get(key) or "").strip() for key in _CONFIGURED_CURRENCY_KEYS)


def note_unpriced_row(errors: list[str], connector: str) -> None:
    """Record a skipped unpriced row once per sync, not once per row."""
    message = UNPRICED_ROW_ERROR.format(connector=connector)
    if message not in errors:
        errors.append(message)


class BaseConnector(ABC):
    """Abstract base for all measurement connectors.

    Connectors are responsible for:
    - Fetching spend data from ad platforms or commerce sources
    - Writing spend records to SpendRepository (idempotent via idempotency_key)
    - Writing conversion records to ConversionRepository (idempotent via dedup_key)
    - Maintaining a durable cursor in ConnectorRepository.cursor_state
    - Reporting health status

    Connectors MUST NOT:
    - Store any state in instance variables beyond the lifecycle of a single sync
    - Use in-memory structures as durable stores
    - Silently truncate data — if pagination is needed, paginate
    """

    connector_type: str = "base"

    def __init__(
        self,
        connector_id: str,
        tenant_id: str,
        config: dict[str, Any],
        cursor_state: dict[str, Any],
    ) -> None:
        self.connector_id = connector_id
        self.tenant_id = tenant_id
        self._config = config
        self._cursor_state = cursor_state

    def incremental_end(self, start: date) -> date:
        """End of an incremental window: today, capped so a run never spans more
        than ``MAX_INCREMENTAL_WINDOW_DAYS``. A successful capped run commits its
        end as the cursor, so a backlog drains in chunks."""
        return min(date.today(), start + timedelta(days=MAX_INCREMENTAL_WINDOW_DAYS - 1))

    def committed_cursor(self, errors: list[str], advanced: dict[str, Any]) -> dict[str, Any]:
        """The cursor to persist after a sync.

        A sync that reported any error did not complete its window, so the
        cursor it started from is returned unchanged and the next run retries
        the same window. Only a clean sync advances.
        """
        if errors:
            return dict(self._cursor_state or {})
        return advanced

    @abstractmethod
    async def sync_incremental(self, cursor: dict[str, Any]) -> SyncResult:
        """Fetch data since the cursor and write to canonical stores.

        Args:
            cursor: The last-known sync cursor dict from ConnectorRepository.

        Returns:
            SyncResult with updated cursor_state for persistence.
        """

    @abstractmethod
    async def backfill(self, start: datetime, end: datetime) -> SyncResult:
        """Fetch all data for a historical time range.

        Idempotency is guaranteed by spend_records.idempotency_key ON CONFLICT DO UPDATE.
        """

    @abstractmethod
    async def health_check(self) -> ConnectorHealth:
        """Verify connectivity and credential validity."""

    @abstractmethod
    async def validate_credentials(self) -> bool:
        """Return True if credentials are valid, False otherwise."""

    def _make_spend_idem_key(self, *parts: str) -> str:
        import hashlib
        return hashlib.sha256(
            ":".join([self.tenant_id, self.connector_type, *parts]).encode()
        ).hexdigest()

    def _sync_result(
        self,
        *,
        spend_records_written: int = 0,
        conversion_records_written: int = 0,
        touchpoint_records_written: int = 0,
        errors: Optional[list[str]] = None,
        cursor_state: Optional[dict[str, Any]] = None,
        started_at: Optional[datetime] = None,
        completed_at: Optional[datetime] = None,
    ) -> SyncResult:
        """Build a contract-complete result for connectors with provider APIs."""
        return SyncResult(
            connector_id=self.connector_id,
            connector_type=self.connector_type,
            spend_records_written=spend_records_written,
            conversion_records_written=conversion_records_written,
            touchpoint_records_written=touchpoint_records_written,
            errors=errors or [],
            cursor_state=self.committed_cursor(errors or [], cursor_state or {}),
            started_at=started_at,
            completed_at=completed_at,
        )

    def _health(self, healthy: bool, message: str) -> ConnectorHealth:
        """Build a truthful, connector-scoped health observation."""
        return ConnectorHealth(
            connector_id=self.connector_id,
            connector_type=self.connector_type,
            healthy=healthy,
            status_message=message,
        )

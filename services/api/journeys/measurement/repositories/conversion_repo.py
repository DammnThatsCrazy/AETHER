"""Conversion repository — durable access to canonical_conversions."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Iterable, Optional
from uuid import uuid4

from shared.logger.logger import get_logger
from repositories.repos import get_pool

logger = get_logger("aether.measurement.conversion_repo")

_IS_LOCAL = os.getenv("AETHER_ENV", "local").lower() == "local"

_local_store: dict[str, dict[str, Any]] = {}


# -- Deterministic canonical ranking ---------------------------------------
#
# The canonical row for a (tenant_id, deduplication_key) is owned by the source
# record with the greatest ``(authority_rank, occurred_at, source_event_id)``
# key. Authority decides first (commerce webhook > server > CRM > client > ad
# platform); between equal-authority records the later business event wins (an
# order update supersedes the original), and ``source_event_id`` is a final,
# total tie-break so two records with identical rank and time still converge on
# the same winner whatever order they are delivered in. ``>=`` keeps an exact
# replay idempotent (it rewrites identical values).
_SQL_EXCLUDED_WINS = (
    "EXCLUDED.authority_rank > canonical_conversions.authority_rank OR ("
    "EXCLUDED.authority_rank = canonical_conversions.authority_rank AND "
    "(EXCLUDED.occurred_at, COALESCE(EXCLUDED.source_event_id, '')) >= "
    "(canonical_conversions.occurred_at, "
    "COALESCE(canonical_conversions.source_event_id, '')))"
)

_SQL_NOT_TOMBSTONED = "canonical_conversions.conversion_status <> 'privacy_tombstoned'"
# Identity fields privacy erasure clears; a tombstoned row keeps them cleared.
_ERASED_IDENTITY_FIELDS = ("profile_id", "cluster_id", "account_id", "wallet_id", "agent_id")

# Columns owned by the winning source record (moved together, so the monetary
# values never drift apart from their currency/rate/provenance).
_WINNER_OWNED_COLUMNS = (
    "gross_value", "discount_value", "tax_value", "shipping_value", "fee_value",
    "refund_value", "chargeback_value", "contribution_value", "net_value",
    "currency", "normalized_currency", "exchange_rate", "quantity",
    "product_ids", "line_items", "occurred_at", "confirmed_at",
    "conversion_status", "conversion_source", "provenance",
    # Proof must never pair one source's provider with another source's IDs.
    "order_id", "payment_id", "external_conversion_id",
    "source_connector_id", "source_event_id",
)

_UPSERT_SQL = (
    """
    INSERT INTO canonical_conversions (
        conversion_id, tenant_id, conversion_type, conversion_name,
        goal_id, profile_id, cluster_id, account_id,
        organization_id, wallet_id, agent_id,
        order_id, payment_id, subscription_id, invoice_id,
        opportunity_id, transaction_hash, external_conversion_id,
        gross_value, discount_value, tax_value, shipping_value,
        fee_value, refund_value, chargeback_value,
        contribution_value, net_value,
        currency, normalized_currency, exchange_rate, quantity,
        product_ids, line_items,
        occurred_at, observed_at, confirmed_at, adjusted_at, reversed_at,
        conversion_status, conversion_source, authority_rank,
        deduplication_key, attribution_eligible,
        consent_snapshot_id, identity_version,
        provenance, evidence_ids,
        source_connector_id, source_event_id, schema_version
    ) VALUES (
        $1,$2,$3,$4,$5,$6,$7,$8,$9,$10,
        $11,$12,$13,$14,$15,$16,$17,$18,$19,$20,
        $21,$22,$23,$24,$25,$26,$27,$28,$29,$30,
        $31,$32,$33,$34,$35,$36,$37,$38,$39,$40,
        $41,$42,$43,$44,$45,$46,$47,$48,$49,$50
    )
    ON CONFLICT (tenant_id, deduplication_key)
    DO UPDATE SET
"""
    + "".join(
        f"        {col} = CASE WHEN {_SQL_EXCLUDED_WINS}\n"
        f"            THEN EXCLUDED.{col} ELSE canonical_conversions.{col} END,\n"
        for col in _WINNER_OWNED_COLUMNS if col != "conversion_status"
    )
    # A privacy tombstone is terminal: no later delivery, however often it is
    # replayed, can restore the status (and with it eligibility or identity).
    + f"""        conversion_status = CASE WHEN ({_SQL_EXCLUDED_WINS}) AND {_SQL_NOT_TOMBSTONED}
            THEN EXCLUDED.conversion_status ELSE canonical_conversions.conversion_status END,
"""
    # Ownership follows the winning source when it names a profile: a
    # provider-confirmed order resolves the canonical buyer, replacing the
    # SDK user an earlier client report carried.
    + f"""        profile_id = CASE WHEN ({_SQL_EXCLUDED_WINS}) AND EXCLUDED.profile_id IS NOT NULL
            AND {_SQL_NOT_TOMBSTONED}
            THEN EXCLUDED.profile_id ELSE canonical_conversions.profile_id END,
"""
    # Attribution eligibility follows the winning source too, so a purchase
    # withdrawn and later reconfirmed by its ledger is attributable again; a
    # privacy-tombstoned row never regains it.
    + f"""        attribution_eligible = CASE WHEN ({_SQL_EXCLUDED_WINS})
            AND {_SQL_NOT_TOMBSTONED}
            THEN EXCLUDED.attribution_eligible ELSE canonical_conversions.attribution_eligible END,
"""
    + f"""        adjusted_at = CASE WHEN {_SQL_EXCLUDED_WINS}
            THEN now() ELSE canonical_conversions.adjusted_at END,
        -- Evidence from every source record is kept, winner or not.
        evidence_ids = (
            SELECT COALESCE(jsonb_agg(e ORDER BY e), '[]'::jsonb)
            FROM (
                SELECT DISTINCT e FROM jsonb_array_elements(
                    canonical_conversions.evidence_ids || EXCLUDED.evidence_ids
                ) AS e
            ) AS merged
        ),
        authority_rank = GREATEST(EXCLUDED.authority_rank, canonical_conversions.authority_rank),
        updated_at = now()
"""
)


def _ranking_key(row: dict[str, Any]) -> tuple[int, datetime, str]:
    """Python mirror of ``_SQL_EXCLUDED_WINS`` for the local store."""
    occurred = _parse_ts(row.get("occurred_at")) or datetime.min.replace(tzinfo=timezone.utc)
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=timezone.utc)
    return (
        int(row.get("authority_rank") or 0),
        occurred,
        str(row.get("source_event_id") or ""),
    )


def _merge_evidence(existing: dict[str, Any], incoming: dict[str, Any]) -> list[str]:
    merged = {str(e) for e in (existing.get("evidence_ids") or [])}
    merged.update(str(e) for e in (incoming.get("evidence_ids") or []))
    return sorted(merged)


def conversion_is_unconverted(row: dict[str, Any]) -> bool:
    """True when a foreign-currency conversion has no known FX rate.

    Such a row keeps its native amount + currency; it has no value in its
    ``normalized_currency`` and must be excluded from normalized rollups
    (never counted as 1:1). Same-currency rows are always converted (parity).
    Rows written before exchange_rate became nullable carry ``1.0`` with
    ``provenance.fx_conversion.priced = false``; the provenance marker wins.
    """
    currency = str(row.get("currency") or "USD").strip().upper()
    normalized = str(row.get("normalized_currency") or "USD").strip().upper()
    if currency == normalized:
        return False
    provenance = row.get("provenance") or {}
    if isinstance(provenance, str):
        try:
            provenance = json.loads(provenance)
        except ValueError:
            provenance = {}
    fx = provenance.get("fx_conversion") if isinstance(provenance, dict) else None
    if isinstance(fx, dict) and fx.get("priced") is False:
        return True
    return _to_decimal(row.get("exchange_rate")) is None


def normalized_money(row: dict[str, Any], field: str) -> Optional[Decimal]:
    """A conversion money field expressed in the row's ``normalized_currency``.

    ``native * exchange_rate`` for a priced foreign row, the native amount for
    a same-currency row, and **None** for an unconverted row (unknown rate) or
    a missing amount -- never a 1:1 guess and never a fabricated 0. Decimal
    end-to-end (docs/reference/source-of-truth/FINANCIAL_VALUE_SEMANTICS.md).
    """
    amount = _to_decimal(row.get(field))
    if amount is None or conversion_is_unconverted(row):
        return None
    currency = str(row.get("currency") or "USD").strip().upper()
    normalized = str(row.get("normalized_currency") or "USD").strip().upper()
    if currency == normalized:
        return amount
    return amount * _to_decimal(row.get("exchange_rate"))


class ConversionRepository:
    """Canonical conversion ledger over canonical_conversions.

    Authority ranking determines which source record wins on conflict:
    commerce webhooks (90) > server-confirmed (80) > CRM (70) >
    client-observed (50) > ad-platform imported (30).

    Lower-authority records are kept as evidence but do not overwrite
    the canonical row.
    """

    async def _pool(self):
        return await get_pool()

    async def upsert(self, row: dict[str, Any]) -> dict[str, Any]:
        """Insert a conversion, or merge it into the canonical row for its dedup key.

        Ranking is deterministic and order-independent: the record with the
        greater ``(authority_rank, occurred_at, source_event_id)`` key owns the
        canonical values (see :func:`_ranking_key` and ``_SQL_EXCLUDED_WINS``),
        so the same set of source records converges on the same canonical row
        whatever order they arrive in -- never first-write-wins, and never
        last-write-wins between equal-authority sources. A losing record is
        kept as evidence (its ``evidence_ids`` are merged), never dropped.
        """
        key = row.get("deduplication_key") or _derive_dedup_key(row)
        row.setdefault("deduplication_key", key)
        row.setdefault("conversion_id", str(uuid4()))
        row.setdefault("observed_at", datetime.now(timezone.utc).isoformat())
        row.setdefault("conversion_status", "confirmed")
        row.setdefault("authority_rank", 50)
        row.setdefault("attribution_eligible", True)
        row.setdefault("quantity", 1)
        row.setdefault("schema_version", 1)
        row["currency"] = str(row.get("currency") or "USD").strip().upper()
        row["normalized_currency"] = (
            str(row.get("normalized_currency") or "USD").strip().upper()
        )

        # -- Multi-currency: real FX conversion, never silent parity ----------
        # When the source currency differs from the normalized target, resolve
        # a REAL, source-backed rate through value.value.price_sources (the
        # shared USD price registry the dated FX snapshot provider registers
        # into) and record its provenance. Same-currency rows are real 1.0
        # parity by definition. A genuinely unavailable rate leaves
        # ``exchange_rate`` NULL and marks the row unconverted
        # (``provenance.fx_conversion.priced = False``): the native amount and
        # currency are preserved, and ``normalized_money`` returns None for the
        # row, so it can never be counted as a 1:1 amount in a normalized
        # rollup. A caller-supplied rate is never trusted for a foreign row: a
        # hardcoded "1.0" is exactly how a EUR/JPY order used to be counted as
        # the same USD amount.
        src_currency = row["currency"]
        norm_currency = row["normalized_currency"]
        if src_currency != norm_currency:
            fx = _resolve_conversion_rate(src_currency, norm_currency)
            row["exchange_rate"] = None if fx["unpriced"] else fx["exchange_rate"]
            provenance = dict(row.get("provenance") or {})
            provenance["fx_conversion"] = {
                "exchange_rate": row["exchange_rate"],
                "conversion_source": fx["conversion_source"],
                "method": fx["method"],
                "base_currency": norm_currency,
                "quote_currency": src_currency,
                "priced": not fx["unpriced"],
                "as_of": fx["priced_at"],
            }
            row["provenance"] = provenance
        else:
            # Same-currency rows are real 1.0 parity by definition. A caller may
            # supply an explicit exchange_rate; a USD->USD row could then persist
            # a rate like 2.0 with no fx_conversion provenance, silently
            # distorting normalized revenue. Force exact 1.0 parity.
            row["exchange_rate"] = "1.0"

        pool = await self._pool()
        if pool is None:
            existing = next(
                (r for r in _local_store.values()
                 if r.get("tenant_id") == row.get("tenant_id")
                 and r.get("deduplication_key") == key),
                None,
            )
            if existing is None:
                _local_store[key] = row
            elif _ranking_key(row) >= _ranking_key(existing):
                # Mirror the Postgres merge: the canonical conversion_id (PK)
                # survives and the evidence of both records is kept.
                row["conversion_id"] = existing.get("conversion_id") or row["conversion_id"]
                row["evidence_ids"] = _merge_evidence(existing, row)
                if row.get("profile_id") is None:
                    row["profile_id"] = existing.get("profile_id")
                if existing.get("conversion_status") == "privacy_tombstoned":
                    # Terminal, as in the Postgres merge: status, eligibility
                    # and the erased identity fields stay as erasure left them.
                    row["conversion_status"] = "privacy_tombstoned"
                    row["attribution_eligible"] = existing.get("attribution_eligible", False)
                    for field in _ERASED_IDENTITY_FIELDS:
                        row[field] = existing.get(field)
                _local_store[key] = row
            else:
                existing["evidence_ids"] = _merge_evidence(existing, row)
            return row

        async with pool.acquire() as conn:
            await conn.execute(
                _UPSERT_SQL,
                row.get("conversion_id"), row.get("tenant_id"),
                row.get("conversion_type"), row.get("conversion_name"),
                row.get("goal_id"), row.get("profile_id"), row.get("cluster_id"),
                row.get("account_id"), row.get("organization_id"), row.get("wallet_id"),
                row.get("agent_id"), row.get("order_id"), row.get("payment_id"),
                row.get("subscription_id"), row.get("invoice_id"),
                row.get("opportunity_id"), row.get("transaction_hash"),
                row.get("external_conversion_id"),
                _to_decimal(row.get("gross_value")),
                _to_decimal(row.get("discount_value", "0")),
                _to_decimal(row.get("tax_value", "0")),
                _to_decimal(row.get("shipping_value", "0")),
                _to_decimal(row.get("fee_value", "0")),
                _to_decimal(row.get("refund_value", "0")),
                _to_decimal(row.get("chargeback_value", "0")),
                _to_decimal(row.get("contribution_value")),
                _to_decimal(row.get("net_value")),
                row["currency"],
                row["normalized_currency"],
                _to_decimal(row.get("exchange_rate")),
                row.get("quantity", 1),
                json.dumps(row.get("product_ids", []), default=str),
                json.dumps(row.get("line_items", []), default=str),
                _parse_ts(row.get("occurred_at")),
                _parse_ts(row.get("observed_at")),
                _parse_ts(row.get("confirmed_at")),
                _parse_ts(row.get("adjusted_at")),
                _parse_ts(row.get("reversed_at")),
                row.get("conversion_status", "confirmed"),
                row.get("conversion_source"),
                row.get("authority_rank", 50),
                key,
                row.get("attribution_eligible", True),
                row.get("consent_snapshot_id"),
                row.get("identity_version"),
                json.dumps(row.get("provenance", {}), default=str),
                json.dumps(row.get("evidence_ids", []), default=str),
                row.get("source_connector_id"),
                row.get("source_event_id"),
                row.get("schema_version", 1),
            )
        return row

    async def get_by_dedup_key(
        self, tenant_id: str, deduplication_key: str
    ) -> Optional[dict[str, Any]]:
        """The canonical conversion for one tenant's deduplication key."""
        if not tenant_id or not deduplication_key:
            return None
        pool = await self._pool()
        if pool is None:
            return next(
                (r for r in _local_store.values()
                 if r.get("tenant_id") == tenant_id
                 and r.get("deduplication_key") == deduplication_key),
                None,
            )
        async with pool.acquire() as conn:
            record = await conn.fetchrow(
                "SELECT * FROM canonical_conversions WHERE tenant_id = $1 AND deduplication_key = $2",
                tenant_id, deduplication_key,
            )
        return dict(record) if record else None

    async def get(self, tenant_id: str, conversion_id: str) -> Optional[dict[str, Any]]:
        pool = await self._pool()
        if pool is None:
            return next(
                (r for r in _local_store.values()
                 if r.get("tenant_id") == tenant_id and r.get("conversion_id") == conversion_id),
                None,
            )

        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM canonical_conversions WHERE tenant_id=$1 AND conversion_id=$2",
                tenant_id, conversion_id,
            )
            return dict(row) if row else None

    async def list_by_source_events(self, tenant_id: str, event_ids: Iterable[str]) -> list[dict[str, Any]]:
        """The conversions that these events reported, in one read."""
        wanted = sorted(set(event_ids))
        if not tenant_id or not wanted:
            return []
        pool = await self._pool()
        if pool is None:
            return [r for r in _local_store.values() if r.get("tenant_id") == tenant_id and r.get("source_event_id") in wanted]
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM canonical_conversions WHERE tenant_id = $1 AND source_event_id = ANY($2::text[])", tenant_id, wanted)
        return [dict(row) for row in rows]

    async def list_by_orders(self, tenant_id: str, order_ids: Iterable[str]) -> list[dict[str, Any]]:
        """The conversions that name one of these orders, in one read."""
        wanted = sorted(set(order_ids))
        if not tenant_id or not wanted:
            return []
        pool = await self._pool()
        if pool is None:
            return [r for r in _local_store.values() if r.get("tenant_id") == tenant_id and r.get("order_id") in wanted]
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM canonical_conversions WHERE tenant_id = $1 AND order_id = ANY($2::text[])", tenant_id, wanted)
        return [dict(row) for row in rows]

    async def list_by_profile(
        self,
        tenant_id: str,
        profile_id: str,
        *,
        identity_type: Optional[str] = None,
        conversion_type: Optional[str] = None,
        status: Optional[str] = None,
        after_occurred: Optional[datetime] = None,
        before_occurred: Optional[datetime] = None,
        attribution_eligible_only: bool = False,
        limit: int = 200,
        cursor: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        identity_columns = {"profile": "profile_id", "cluster": "cluster_id"}
        identity_column = identity_columns.get(identity_type or "")
        if identity_type not in (None, "profile", "cluster"):
            # Canonical conversions do not carry anonymous_id.
            return []
        pool = await self._pool()
        if pool is None:
            rows = [
                r for r in _local_store.values()
                if r.get("tenant_id") == tenant_id
                and (
                    r.get(identity_column) == profile_id
                    if identity_column
                    else (
                        r.get("profile_id") == profile_id
                        or r.get("cluster_id") == profile_id
                    )
                )
                and (conversion_type is None or r.get("conversion_type") == conversion_type)
                and (status is None or r.get("conversion_status") == status)
                and (not attribution_eligible_only or r.get("attribution_eligible"))
            ]
            rows.sort(key=lambda r: r.get("occurred_at", ""))
            return rows[:limit]

        identity_condition = (
            f"{identity_column} = $2"
            if identity_column
            else "(profile_id = $2 OR cluster_id = $2)"
        )
        conditions = ["tenant_id = $1", identity_condition]
        params: list[Any] = [tenant_id, profile_id]
        p = 3
        for col, val in (("conversion_type", conversion_type), ("conversion_status", status)):
            if val:
                conditions.append(f"{col} = ${p}")
                params.append(val)
                p += 1
        if after_occurred:
            conditions.append(f"occurred_at > ${p}")
            params.append(after_occurred)
            p += 1
        if before_occurred:
            conditions.append(f"occurred_at < ${p}")
            params.append(before_occurred)
            p += 1
        if attribution_eligible_only:
            conditions.append("attribution_eligible = TRUE")
        if cursor:
            conditions.append(f"occurred_at > ${p}")
            params.append(_decode_cursor(cursor))
            p += 1
        params.append(limit)

        sql = f"""
            SELECT * FROM canonical_conversions
            WHERE {' AND '.join(conditions)}
            ORDER BY occurred_at ASC
            LIMIT ${p}
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            return [dict(r) for r in rows]

    async def list_by_account(
        self,
        tenant_id: str,
        account_id: str,
        *,
        after_occurred: Optional[datetime] = None,
        before_occurred: Optional[datetime] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Read conversions by their explicit tenant/account reference."""
        return await self._list_by_exact_subject(
            tenant_id,
            account_id,
            column="account_id",
            after_occurred=after_occurred,
            before_occurred=before_occurred,
            limit=limit,
        )

    async def list_by_agent(
        self,
        tenant_id: str,
        agent_id: str,
        *,
        after_occurred: Optional[datetime] = None,
        before_occurred: Optional[datetime] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Read conversions by their explicit tenant/agent reference."""
        return await self._list_by_exact_subject(
            tenant_id,
            agent_id,
            column="agent_id",
            after_occurred=after_occurred,
            before_occurred=before_occurred,
            limit=limit,
        )

    async def _list_by_exact_subject(
        self,
        tenant_id: str,
        subject_id: str,
        *,
        column: str,
        after_occurred: Optional[datetime],
        before_occurred: Optional[datetime],
        limit: int,
    ) -> list[dict[str, Any]]:
        if column not in {"account_id", "agent_id"}:
            raise ValueError("unsupported conversion subject column")
        if not tenant_id or not subject_id or limit < 1:
            raise ValueError("tenant, subject and positive limit are required")
        pool = await self._pool()
        if pool is None:
            rows = []
            for row in _local_store.values():
                if row.get("tenant_id") != tenant_id or row.get(column) != subject_id:
                    continue
                occurred = _parse_ts(row.get("occurred_at"))
                if (after_occurred or before_occurred) and occurred is None:
                    continue
                if occurred is not None and (
                    (after_occurred is not None and occurred <= after_occurred)
                    or (before_occurred is not None and occurred >= before_occurred)
                ):
                    continue
                rows.append(row)
            rows.sort(
                key=lambda row: (
                    _parse_ts(row.get("occurred_at")) or datetime.min.replace(tzinfo=timezone.utc),
                    str(row.get("conversion_id", "")),
                )
            )
            return rows[:limit]

        conditions = ["tenant_id = $1", f"{column} = $2"]
        params: list[Any] = [tenant_id, subject_id]
        next_param = 3
        if after_occurred is not None:
            conditions.append(f"occurred_at > ${next_param}")
            params.append(after_occurred)
            next_param += 1
        if before_occurred is not None:
            conditions.append(f"occurred_at < ${next_param}")
            params.append(before_occurred)
            next_param += 1
        params.append(limit)
        sql = f"""
            SELECT * FROM canonical_conversions
            WHERE {" AND ".join(conditions)}
            ORDER BY occurred_at ASC, conversion_id ASC
            LIMIT ${next_param}
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            return [dict(row) for row in rows]

    async def list_by_erasure_identity(
        self,
        tenant_id: str,
        identity_id: str,
        *,
        attribution_eligible_only: bool = False,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Return conversions matching profile_id OR cluster_id OR account_id.

        This mirrors ``tombstone_for_profile``'s WHERE clause exactly — unlike
        ``list_by_profile``'s default identity match (profile_id OR
        cluster_id only), ``tombstone_for_profile`` ALSO tombstones
        conversions identified solely by ``account_id``. Any caller that needs
        to know, ahead of a tombstone, which conversions a given identity's
        erasure is about to affect (e.g. DSR re-attribution scope discovery)
        must use this method rather than ``list_by_profile`` — otherwise a
        conversion reachable only via ``account_id`` gets tombstoned without
        ever appearing in that caller's snapshot.
        """
        pool = await self._pool()
        if pool is None:
            rows = [
                r for r in _local_store.values()
                if r.get("tenant_id") == tenant_id
                and (
                    r.get("profile_id") == identity_id
                    or r.get("cluster_id") == identity_id
                    or r.get("account_id") == identity_id
                )
                and (not attribution_eligible_only or r.get("attribution_eligible"))
            ]
            rows.sort(key=lambda r: r.get("occurred_at", ""))
            return rows[:limit]

        conditions = [
            "tenant_id = $1",
            "(profile_id = $2 OR cluster_id = $2 OR account_id = $2)",
        ]
        params: list[Any] = [tenant_id, identity_id]
        p = 3
        if attribution_eligible_only:
            conditions.append("attribution_eligible = TRUE")
        params.append(limit)

        sql = f"""
            SELECT * FROM canonical_conversions
            WHERE {' AND '.join(conditions)}
            ORDER BY occurred_at ASC
            LIMIT ${p}
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            return [dict(r) for r in rows]

    async def list_by_campaign(
        self,
        tenant_id: str,
        campaign_id: str,
        *,
        cluster_id: Optional[str] = None,
        conversion_type: Optional[str] = None,
        status: Optional[str] = None,
        attribution_run_id: Optional[str] = None,
        model_type: Optional[str] = None,
        channel: Optional[str] = None,
        creative_id: Optional[str] = None,
        after_occurred: Optional[datetime] = None,
        before_occurred: Optional[datetime] = None,
        include_unattributed: bool = False,
        limit: int = 500,
        cursor: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return conversions linked to a campaign.

        By default returns only attributed conversions (via attribution_credits join).
        ``include_unattributed=True`` widens to every conversion linked to the
        campaign: actively credited ones, plus conversions whose profile or
        cluster touched it. Touchpoints carry the SDK user id while canonical
        conversions carry the canonical entity id, so touched SDK user ids are
        also mapped to their canonical entity (``canonical_profiles_for_campaign``);
        a crosswalk over its bound is not applied.
        """
        crosswalked: set[str] = set()
        if include_unattributed:
            from journeys.measurement.repositories.touchpoint_repo import TouchpointRepository

            crosswalked = (
                await TouchpointRepository().canonical_profiles_for_campaign(tenant_id, campaign_id)
                or set()
            )
        pool = await self._pool()
        if pool is None:
            # Local mode mirrors the SQL joins below over the local stores:
            # attributed conversions join active attribution credits for the
            # campaign; include_unattributed widens to conversions whose
            # profile or cluster touched the campaign (touchpoint facts).
            from journeys.measurement.repositories import attribution_run_repo, touchpoint_repo

            from shared.measurement.context import in_window

            active_runs = {
                str(run_id) for run_id, run in attribution_run_repo._local_runs.items()
                if run.get("tenant_id") == tenant_id and run.get("is_active") is True
                and (model_type is None or run.get("model_type") == model_type)
            }
            credited = {
                str(c.get("conversion_id")) for c in attribution_run_repo._local_credits
                if c.get("tenant_id") == tenant_id and c.get("campaign_id") == campaign_id
                and str(c.get("attribution_run_id")) in active_runs
                and (attribution_run_id is None or str(c.get("attribution_run_id")) == str(attribution_run_id))
                and (channel is None or c.get("channel") == channel)
                and (creative_id is None or c.get("creative_id") == creative_id)
            }
            touched_profiles: set[str] = set()
            touched_clusters: set[str] = set()
            if include_unattributed:
                for tp in touchpoint_repo._local_store.values():
                    if tp.get("tenant_id") == tenant_id and tp.get("campaign_id") == campaign_id:
                        if tp.get("profile_id"):
                            touched_profiles.add(str(tp["profile_id"]))
                        if tp.get("cluster_id"):
                            touched_clusters.add(str(tp["cluster_id"]))
                touched_profiles |= crosswalked

            def _linked(r: dict[str, Any]) -> bool:
                if str(r.get("conversion_id")) in credited or (include_unattributed and r.get("campaign_id") == campaign_id):
                    return True
                return include_unattributed and (
                    (r.get("profile_id") and str(r["profile_id"]) in touched_profiles)
                    or (r.get("cluster_id") and str(r["cluster_id"]) in touched_clusters)
                )

            rows = [
                r for r in _local_store.values()
                if r.get("tenant_id") == tenant_id
                and _linked(r)
                and (cluster_id is None or r.get("cluster_id") == cluster_id)
                and (conversion_type is None or r.get("conversion_type") == conversion_type)
                and (status is None or r.get("conversion_status") == status)
                and in_window(r.get("occurred_at"), after_occurred, before_occurred)
            ]
            rows.sort(key=lambda r: r.get("occurred_at", ""))
            return rows[:limit]

        if include_unattributed:
            # Every linked conversion, mirroring local mode: actively credited
            # to the campaign, touched by its profile or cluster (raw touchpoint
            # identity), or owned by a canonical entity whose SDK user touched it.
            conditions = [
                "cc.tenant_id = $1",
                "("
                " EXISTS (SELECT 1 FROM attribution_credits ac"
                "  JOIN attribution_runs ar ON ar.attribution_run_id = ac.attribution_run_id"
                " AND ar.tenant_id = ac.tenant_id AND ac.tenant_id = cc.tenant_id AND ar.conversion_id = cc.conversion_id"
                "  WHERE ac.conversion_id = cc.conversion_id AND ac.campaign_id = $2"
                "  AND ar.is_active = TRUE)"
                " OR EXISTS (SELECT 1 FROM silver_campaign_touchpoint_facts tp"
                "  WHERE tp.tenant_id = cc.tenant_id AND tp.campaign_id = $2"
                "  AND (tp.profile_id = cc.profile_id OR tp.cluster_id = cc.cluster_id))"
                " OR cc.profile_id = ANY($3::text[])"
                ")",
            ]
            params: list[Any] = [tenant_id, campaign_id, sorted(crosswalked)]
            p = 4
            join_clause = ""
        else:
            conditions = ["cc.tenant_id = $1", "ac.campaign_id = $2", "ar.is_active = TRUE"]
            params = [tenant_id, campaign_id]
            p = 3
            join_clause = (
                "JOIN attribution_credits ac ON ac.conversion_id = cc.conversion_id "
                "JOIN attribution_runs ar ON ar.attribution_run_id = ac.attribution_run_id"
                " AND ar.tenant_id = ac.tenant_id AND ac.tenant_id = cc.tenant_id AND ar.conversion_id = cc.conversion_id"
            )
            if model_type:
                conditions.append(f"ar.model_type = ${p}")
                params.append(model_type)
                p += 1
            if attribution_run_id:
                conditions.append(f"ac.attribution_run_id = ${p}")
                params.append(attribution_run_id)
                p += 1
            if channel:
                conditions.append(f"ac.channel = ${p}")
                params.append(channel)
                p += 1
            if creative_id:
                conditions.append(f"ac.creative_id = ${p}")
                params.append(creative_id)
                p += 1

        if cluster_id:
            conditions.append(f"cc.cluster_id = ${p}")
            params.append(cluster_id)
            p += 1
        if conversion_type:
            conditions.append(f"cc.conversion_type = ${p}")
            params.append(conversion_type)
            p += 1
        if status:
            conditions.append(f"cc.conversion_status = ${p}")
            params.append(status)
            p += 1
        if after_occurred:
            conditions.append(f"cc.occurred_at >= ${p}")
            params.append(after_occurred)
            p += 1
        if before_occurred:
            conditions.append(f"cc.occurred_at < ${p}")
            params.append(before_occurred)
            p += 1
        if cursor:
            conditions.append(f"cc.occurred_at > ${p}")
            params.append(_decode_cursor(cursor))
            p += 1
        params.append(limit)

        sql = f"""
            SELECT DISTINCT cc.*
            FROM canonical_conversions cc
            {join_clause}
            WHERE {' AND '.join(conditions)}
            ORDER BY cc.occurred_at ASC
            LIMIT ${p}
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            return [dict(r) for r in rows]

    async def campaign_population_summary(
        self, tenant_id: str, campaign_id: str, *,
        attribution_run_id: Optional[str] = None,
        model_type: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> dict[str, Any]:
        """Conversions linked through the campaign's exact immutable credits."""
        from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository

        summary = await AttributionRunRepository().campaign_credit_summary(
            tenant_id, campaign_id, attribution_run_id=attribution_run_id,
            model_type=model_type, start_date=start_date, end_date=end_date,
        )
        return campaign_conversion_totals(summary)

    async def list_by_tenant(
        self,
        tenant_id: str,
        *,
        after_occurred: Optional[datetime] = None,
        before_occurred: Optional[datetime] = None,
        attribution_eligible_only: bool = False,
        limit: int = 200,
        cursor: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return conversions for a tenant with optional time bounds — used by backfill."""
        pool = await self._pool()
        if pool is None:
            rows = [
                r for r in _local_store.values()
                if r.get("tenant_id") == tenant_id
                and (not attribution_eligible_only or r.get("attribution_eligible"))
            ]
            rows.sort(key=lambda r: r.get("occurred_at", ""))
            return rows[:limit]

        conditions = ["tenant_id = $1"]
        params: list[Any] = [tenant_id]
        p = 2
        if after_occurred:
            conditions.append(f"occurred_at > ${p}")
            params.append(after_occurred)
            p += 1
        if before_occurred:
            conditions.append(f"occurred_at < ${p}")
            params.append(before_occurred)
            p += 1
        if attribution_eligible_only:
            conditions.append("attribution_eligible = TRUE")
        if cursor:
            conditions.append(f"occurred_at > ${p}")
            params.append(_decode_cursor(cursor))
            p += 1
        params.append(limit)

        sql = f"""
            SELECT * FROM canonical_conversions
            WHERE {' AND '.join(conditions)}
            ORDER BY occurred_at ASC
            LIMIT ${p}
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            return [dict(r) for r in rows]

    async def list_without_active_run(self, *, after: datetime, before: datetime, limit: int) -> list[dict[str, Any]]:
        """Eligible conversions of every tenant, written in the window, that have no active attribution run."""
        pool = await self._pool()
        if pool is None:
            from journeys.measurement.repositories.attribution_run_repo import _local_runs

            done = {(r.get("tenant_id"), str(r.get("conversion_id"))) for r in _local_runs.values() if r.get("is_active")}
            rows = [r for r in _local_store.values()
                    if r.get("attribution_eligible", True) and (r.get("tenant_id"), str(r.get("conversion_id"))) not in done
                    and after < (_parse_ts(r.get("created_at") or r.get("observed_at")) or before) < before]
            return sorted(rows, key=lambda r: str(r.get("created_at") or r.get("observed_at")))[:limit]
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT c.* FROM canonical_conversions c
                WHERE c.attribution_eligible = TRUE AND c.created_at > $1 AND c.created_at < $2
                  AND NOT EXISTS (SELECT 1 FROM attribution_runs r
                                  WHERE r.tenant_id = c.tenant_id AND r.conversion_id = c.conversion_id AND r.is_active)
                ORDER BY c.created_at LIMIT $3
                """, after, before, limit)
            return [dict(r) for r in rows]

    async def tombstone_for_profile(self, tenant_id: str, profile_id: str) -> int:
        """Privacy erasure: mark all conversions for a profile as attribution-ineligible.

        Sets attribution_eligible=FALSE and nulls identity fields. The conversion
        record is retained for financial reconciliation but excluded from all
        attribution runs. Returns the count of affected rows.
        """
        pool = await self._pool()
        if pool is None:
            count = 0
            for row in _local_store.values():
                if row.get("tenant_id") == tenant_id and (
                    row.get("profile_id") == profile_id
                    or row.get("cluster_id") == profile_id
                    or row.get("account_id") == profile_id
                ):
                    row["attribution_eligible"] = False
                    row["profile_id"] = None
                    row["cluster_id"] = None
                    row["account_id"] = None
                    row["wallet_id"] = None
                    row["agent_id"] = None
                    row["conversion_status"] = "privacy_tombstoned"
                    count += 1
            return count

        async with pool.acquire() as conn:
            result = await conn.execute(
                """
                UPDATE canonical_conversions
                SET attribution_eligible = FALSE,
                    profile_id           = NULL,
                    cluster_id           = NULL,
                    account_id           = NULL,
                    wallet_id            = NULL,
                    agent_id             = NULL,
                    conversion_status    = 'privacy_tombstoned',
                    adjusted_at          = now()
                WHERE tenant_id = $1
                  AND (profile_id = $2 OR cluster_id = $2 OR account_id = $2)
                  AND attribution_eligible = TRUE
                """,
                tenant_id, profile_id,
            )
        try:
            return int(result.split()[-1])
        except Exception:
            return 0

    async def mark_unconfirmed(self, tenant_id: str, conversion_id: str) -> Optional[dict[str, Any]]:
        """Withdraw a conversion its authoritative evidence no longer confirms.

        Readers count only ``confirmed``/``adjusted`` rows, so ``unconfirmed``
        removes the purchase from value and conversion reads while keeping the
        row (and its evidence) for audit; a later confirming write restores it.
        """
        pool = await self._pool()
        if pool is None:
            row = next(
                (r for r in _local_store.values()
                 if r.get("tenant_id") == tenant_id and r.get("conversion_id") == conversion_id),
                None,
            )
            if row:
                row["conversion_status"] = "unconfirmed"
                row["attribution_eligible"] = False
            return row

        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE canonical_conversions
                SET conversion_status = 'unconfirmed',
                    attribution_eligible = FALSE
                WHERE tenant_id = $1 AND conversion_id = $2
                RETURNING *
                """,
                tenant_id, conversion_id,
            )
            return dict(row) if row else None

    async def mark_reversed(self, tenant_id: str, conversion_id: str) -> Optional[dict[str, Any]]:
        """Mark a conversion as reversed (e.g., full refund/chargeback)."""
        pool = await self._pool()
        if pool is None:
            row = next(
                (r for r in _local_store.values()
                 if r.get("tenant_id") == tenant_id and r.get("conversion_id") == conversion_id),
                None,
            )
            if row:
                row["conversion_status"] = "reversed"
                row["reversed_at"] = datetime.now(timezone.utc).isoformat()
                row["attribution_eligible"] = False
            return row

        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE canonical_conversions
                SET conversion_status = 'reversed',
                    reversed_at = now(),
                    attribution_eligible = FALSE
                WHERE tenant_id = $1 AND conversion_id = $2
                RETURNING *
                """,
                tenant_id, conversion_id,
            )
            return dict(row) if row else None


# ── Helpers ──────────────────────────────────────────────────────────────────

def _resolve_conversion_rate(
    source_currency: str, normalized_currency: str
) -> dict[str, Any]:
    """Resolve a REAL source→normalized FX rate via value.value.price_sources.

    Program 5 (multi-currency) M2. ``exchange_rate`` follows the platform
    convention ``normalized_value = native_value * exchange_rate`` — i.e. the
    value of ONE source-currency unit expressed in ``normalized_currency``.
    Because price_sources is a USD price registry, the rate is derived from the
    two USD legs (``source_usd / normalized_usd``); for the common
    USD-normalized case ``normalized_usd == 1`` so the source USD rate is used
    directly.

    Returns ``{exchange_rate, conversion_source, method, priced_at, unpriced}``
    (``exchange_rate`` is a text-decimal for the NUMERIC column, or None when
    unpriced). ``unpriced`` is True when a real rate is genuinely unavailable —
    the caller must then NOT fabricate a foreign 1.0 (M1 invariant) and records
    the row as unpriced / None-sourced. Same-currency callers never reach here.
    Values are Decimal end-to-end; no float ever touches a money/rate value.
    """
    # Lazy import keeps module import cheap and avoids any import-time cycle;
    # fx_provider.register() idempotently wires the M1 snapshot FX provider into
    # the shared registry so a real rate is resolvable on this write path even
    # when no separate startup hook has imported it yet.
    from value.value import fx_provider, price_sources

    fx_provider.register()

    _unpriced = {
        "exchange_rate": None,
        "conversion_source": None,
        "method": "unpriced",
        "priced_at": None,
        "unpriced": True,
    }

    source_leg = price_sources.price(Decimal(1), source_currency)
    normalized_leg = price_sources.price(Decimal(1), normalized_currency)
    if (
        source_leg is None
        or normalized_leg is None
        or source_leg.get("conversion_rate") is None
        or normalized_leg.get("conversion_rate") is None
    ):
        return _unpriced

    source_usd = Decimal(source_leg["conversion_rate"])
    normalized_usd = Decimal(normalized_leg["conversion_rate"])
    if normalized_usd == 0:
        return _unpriced

    rate = source_usd / normalized_usd
    source = source_leg.get("conversion_source")
    if normalized_currency != "USD":
        # Cross rate: provenance names both legs it was derived from.
        source = f"{source}/{normalized_leg.get('conversion_source')}"
    return {
        "exchange_rate": format(rate, "f"),
        "conversion_source": source,
        "method": source_leg.get("valuation_method") or "fx_rate",
        "priced_at": source_leg.get("priced_at"),
        "unpriced": False,
    }


def _derive_dedup_key(row: dict[str, Any]) -> str:
    parts = [
        str(row.get("tenant_id", "")),
        str(row.get("conversion_type", "")),
        str(row.get("source_event_id") or row.get("order_id") or row.get("payment_id") or uuid4()),
    ]
    return hashlib.sha256(":".join(parts).encode()).hexdigest()


def _to_decimal(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _parse_ts(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return datetime.now(timezone.utc)


def _decode_cursor(cursor: str) -> datetime:
    try:
        return datetime.fromisoformat(cursor)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)

def campaign_conversion_totals(summary: dict[str, Any]) -> dict[str, Any]:
    """Use one credit snapshot. Count conversions once even when a run splits credit."""
    credits = summary["credits"]
    ids = {str(c["conversion_id"]) for c in credits if c.get("conversion_id")}
    identified = all(c.get("conversion_id") for c in credits)
    weighted = all(c.get("credit_weight", c.get("attributed_conversion_count")) is not None for c in credits)

    def priced(field: str) -> Optional[float]:
        if any(c.get(field) is None or c.get("normalized_currency") != "USD" for c in credits):
            return None
        return float(summary["total_" + field])

    return {
        "converted_count": len(ids) if identified else None,
        "attributed_count": len({str(c["conversion_id"]) for c in credits
                                 if Decimal(str(c.get("credit_weight", c.get("attributed_conversion_count")))) > 0})
        if identified and weighted else None,
        "attributed_gross_revenue": priced("attributed_gross_revenue"),
        "attributed_net_revenue": priced("attributed_net_revenue"),
    }

"""
Aether Backend — Data Lake Repositories (Bronze / Silver / Gold)

Medallion architecture for data persistence with source-tag auditing,
replay/backfill support, and rollback capabilities.

Bronze: Immutable raw provider data with full payload preservation
Silver: Validated, deduplicated, entity-normalized records
Gold: Business metrics, ML features, intelligence highlights

All tiers use the same BaseRepository pattern (asyncpg in prod, in-memory local).

Provenance policy:
- Every Bronze record carries provenance_status, license_status, and quarantine_status.
- Records without a valid license are automatically quarantined.
- Quarantined records are blocked from Silver promotion.
- Gold records carry a lineage_id linking back to their Bronze source manifests.
"""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import uuid
from enum import Enum
from typing import Any, Optional

from repositories.repos import BaseRepository
from shared.common.common import utc_now
from shared.logger.logger import get_logger, metrics

logger = get_logger("aether.lake")
SOURCE_TAG_ROLLBACK_CAP = 10_000


async def _tenant_scoped_find(
    repo: BaseRepository,
    base_filters: dict,
    tenant_id: Optional[str],
    *,
    limit: int,
    sort_by: str = "created_at",
    sort_order: str = "desc",
) -> list[dict]:
    """Tenant-scoped lake read: a tenant's own rows PLUS global tenant-less rows,
    never another tenant's rows.

    The lake tiers are written with mixed tenancy — some records carry a real
    ``tenant_id`` (SDK ingestion, card-linked, explicit Gold materialization)
    while others are global/tenant-less (feature ETL, on-chain observations).
    A tenant-facing read must therefore see its own rows and the global rows,
    but not another tenant's. Primary (``tenant_id = X``) and legacy
    (``tenant_id IS NULL OR ''``) result sets are disjoint by construction, so
    they are simply concatenated (tenant first) and capped.

    ``tenant_id=None`` is an explicit, auditable cross-tenant read reserved for
    ETL / global-materialization jobs that have no single owning tenant. An
    empty-string ``tenant_id`` means "no owning tenant" and returns ONLY the
    global/legacy rows — never every tenant's rows (that would be the leak this
    scoping exists to prevent).
    """
    if tenant_id is None:
        return await repo.find_many(
            filters=base_filters, limit=limit, sort_by=sort_by, sort_order=sort_order
        )
    if tenant_id == "":
        # No owning tenant → global/legacy rows only (tenant IS NULL or '').
        return await repo.find_many(
            filters={**base_filters, "tenant_id": ""},
            limit=limit, sort_by=sort_by, sort_order=sort_order,
        )
    primary = await repo.find_many(
        filters={**base_filters, "tenant_id": tenant_id},
        limit=limit, sort_by=sort_by, sort_order=sort_order,
    )
    legacy = await repo.find_many(
        filters={**base_filters, "tenant_id": ""},
        limit=limit, sort_by=sort_by, sort_order=sort_order,
    )
    return (primary + legacy)[:limit]


# ═══════════════════════════════════════════════════════════════════════════
# PROVENANCE ENUMS
# ═══════════════════════════════════════════════════════════════════════════

class ProvenanceStatus(str, Enum):
    VALID = "valid"
    MISSING_LICENSE = "missing_license"
    MISSING_TERMS_REVIEW = "missing_terms_review"
    MISSING_COMMERCIAL_USE_REVIEW = "missing_commercial_use_review"
    MISSING_MODEL_TRAINING_REVIEW = "missing_model_training_review"
    MISSING_SOURCE_ID = "missing_source_id"
    UNVERIFIED = "unverified"
    QUARANTINED = "quarantined"
    REVOKED = "revoked"
    DISABLED = "disabled"


def _compute_provenance_status(
    license_status: str,
    terms_status: str,
    provider_record_id: str,
) -> ProvenanceStatus:
    """Derive provenance status. Fail-conservative — any gap → quarantine."""
    if not provider_record_id:
        return ProvenanceStatus.MISSING_SOURCE_ID
    if license_status in ("unknown", "missing", "pending_review"):
        return ProvenanceStatus.MISSING_LICENSE
    if terms_status in ("unknown", "missing", "pending_review"):
        return ProvenanceStatus.MISSING_TERMS_REVIEW
    _CLEAR_LICENSE_STATUSES = {"valid", "public_api", "open_license", "enterprise_contract"}
    _CLEAR_TERMS_STATUSES = {"approved", "public_api", "open_license", "enterprise_contract", "valid"}
    if license_status in _CLEAR_LICENSE_STATUSES and terms_status in _CLEAR_TERMS_STATUSES:
        return ProvenanceStatus.VALID
    return ProvenanceStatus.UNVERIFIED


def _compute_quarantine_status(provenance_status: ProvenanceStatus, license_status: str) -> str:
    """Quarantine if provenance is not VALID or license is missing/unknown."""
    if provenance_status != ProvenanceStatus.VALID:
        return "quarantined"
    if license_status in ("unknown", "missing", "pending_review"):
        return "quarantined"
    return "not_quarantined"


# ═══════════════════════════════════════════════════════════════════════════
# CANONICAL RAW RECORD SCHEMA
# ═══════════════════════════════════════════════════════════════════════════

def make_raw_record(
    source: str,
    source_tag: str,
    provider_record_id: str,
    payload: dict,
    schema_version: str = "1.0",
    entity_id: Optional[str] = None,
    entity_type: Optional[str] = None,
    tenant_id: str = "",
    # Provenance fields
    provenance_status: str = ProvenanceStatus.UNVERIFIED.value,
    license_status: str = "unknown",
    terms_status: str = "unknown",
    commercial_use_status: str = "unknown",
    model_training_status: str = "unknown",
    olympus_owned_source: bool = False,
    source_manifest_id: Optional[str] = None,
    sensitivity_classification: str = "unclassified",
    rights_decision_refs: Optional[dict[str, str]] = None,
) -> dict:
    """Create a canonical raw record with required audit fields and provenance envelope."""
    now = utc_now().isoformat()
    # tenant_id is included so two tenants with the same provider_record_id
    # are never considered duplicates.
    idempotency_key = hashlib.sha256(
        f"{tenant_id}:{source}:{provider_record_id}:{schema_version}".encode()
    ).hexdigest()[:32]

    raw_payload_hash = hashlib.sha256(
        str(payload).encode()
    ).hexdigest()

    # Derive provenance from provided statuses
    prov_status = ProvenanceStatus(provenance_status) if provenance_status in ProvenanceStatus._value2member_map_ else ProvenanceStatus.UNVERIFIED
    if prov_status == ProvenanceStatus.UNVERIFIED:
        prov_status = _compute_provenance_status(license_status, terms_status, provider_record_id)

    quarantine_status = _compute_quarantine_status(prov_status, license_status)

    record = {
        "id": str(uuid.uuid4()),
        "source": source,
        "source_tag": source_tag,
        "provider_record_id": provider_record_id,
        "schema_version": schema_version,
        "idempotency_key": idempotency_key,
        "entity_id": entity_id or "",
        "entity_type": entity_type or "",
        "tenant_id": tenant_id,
        "payload": payload,
        "ingested_at": now,
        "created_at": now,
        "updated_at": now,
        # Provenance envelope
        "provenance_status": prov_status.value,
        "license_status": license_status,
        "terms_status": terms_status,
        "commercial_use_status": commercial_use_status,
        "model_training_status": model_training_status,
        "olympus_owned_source": olympus_owned_source,
        "source_manifest_id": source_manifest_id or "",
        "raw_payload_hash": raw_payload_hash,
        "sensitivity_classification": sensitivity_classification,
        "quarantine_status": quarantine_status,
    }
    # Rights Authority lineage is additive metadata. Omit it for legacy callers
    # that do not supply a decision envelope so existing Bronze record shapes
    # remain stable.
    if rights_decision_refs:
        record["rights_decision_refs"] = dict(rights_decision_refs)
    return record


# ═══════════════════════════════════════════════════════════════════════════
# BRONZE — Immutable Raw Persistence
# ═══════════════════════════════════════════════════════════════════════════

class BronzeRepository(BaseRepository):
    """
    Bronze tier: immutable raw data from all providers.
    Every record has source, source_tag, provider_record_id, and full payload.
    Supports replay via idempotency keys and rollback via source_tag.
    """

    def __init__(self, domain: str = "default") -> None:
        super().__init__(f"bronze_{domain}")
        self._domain = domain

    async def find_feed_page(self, tenant_id: str, *, before: Optional[tuple[str, str]] = None, limit: int = 100,
                             parties: Optional[list[str]] = None, corrects: Optional[list[str]] = None) -> list[dict]:
        """One tenant's financial reports, newest import first.

        With ``parties``, only reports that name one of them, so other actors' activity never uses up
        the page. A row whose payload moved to object storage is kept: its parties cannot be read here.
        With ``corrects``, only reports that correct one of these record IDs, whoever they name.
        """
        from shared.privacy.named_people import feed_names_sql, named_in_feed

        condition = None
        if parties:
            wanted, properties = set(parties), "data->'payload'->'properties'"
            condition = (f"({properties} IS NULL OR {feed_names_sql(properties, '{param}::text[]')})", list(parties),
                         lambda row: "properties" not in (row.get("payload") or {})
                         or not wanted.isdisjoint(named_in_feed(row["payload"]["properties"])))
        elif corrects:
            targets = set(corrects)
            condition = ("data->'payload'->'properties'->'mcpFeed'->>'supersedes_record_id' = ANY({param}::text[])",
                         list(corrects), lambda row: (((row.get("payload") or {}).get("properties") or {}).get("mcpFeed")
                                                      or {}).get("supersedes_record_id") in targets)
        return await self.find_page_desc(
            before=before, limit=limit, condition=condition,
            filters={"tenant_id": tenant_id, "source": "agentic_observability", "source_tag": "mcp"})

    async def find_connection_raw(self, tenant_id: str, connection_id: str, *, limit: int) -> tuple[list[dict], int]:
        """The newest raw records one provider connection delivered, and how many it delivered in all."""
        if not tenant_id or not connection_id:
            return [], 0
        pool = await self._ensure_pool()
        if pool is None:
            rows = [deepcopy(row) for row in self._store.values() if row.get("tenant_id") == tenant_id
                    and (row.get("payload") or {}).get("connection_id") == connection_id]
            rows.sort(key=lambda row: (str(row.get("created_at") or ""), str(row.get("id") or "")), reverse=True)
            return rows[:limit], len(rows)
        await self._ensure_table()
        scope = f"FROM {self.table_name} WHERE tenant_id = $1 AND data->'payload'->>'connection_id' = $2"
        rows = await pool.fetch(
            f"SELECT data {scope} ORDER BY created_at DESC, id DESC LIMIT $3", tenant_id, connection_id, limit)
        total = await pool.fetchval(f"SELECT count(*) {scope}", tenant_id, connection_id)
        return [json.loads(row["data"]) if isinstance(row["data"], str) else row["data"] for row in rows], total

    async def find_provider_raw(self, tenant_id: str, record_id: str) -> Optional[dict]:
        """The stored raw record a canonical provider event names as its source.

        ``record_id`` is the raw envelope's own id, which lives in the payload.
        """
        if not tenant_id or not record_id:
            return None
        pool = await self._ensure_pool()
        if pool is None:
            for row in self._store.values():
                payload = row.get("payload")
                if (row.get("tenant_id") == tenant_id and isinstance(payload, dict)
                        and payload.get("record_id") == record_id):
                    return deepcopy(row)
            return None
        await self._ensure_table()
        data = await pool.fetchval(
            f"SELECT data FROM {self.table_name} "
            "WHERE tenant_id = $1 AND data->'payload'->>'record_id' = $2 LIMIT 1",
            tenant_id, record_id,
        )
        return json.loads(data) if isinstance(data, str) else data

    async def update(self, record_id: str, data: dict) -> dict:
        """Keep provider raw records immutable except for confirmation stamps.

        ``provider_records`` stores raw provider evidence and provenance. Its
        only supported mutation is an append to
        ``payload.metadata.confirmed_signal_ids`` used by commerce confirmation
        replay detection. Other Bronze domains retain the base repository's
        existing update behavior.
        """
        if self._domain != "provider_records":
            return await super().update(record_id, data)

        if not isinstance(data, dict):
            raise ValueError("provider raw Bronze updates must be mappings")

        pool = await self._ensure_pool()
        existing = await self.find_by_id_or_fail(record_id)
        additions = self._confirmation_id_additions(existing, data)

        if pool is None:
            # No await occurs between reading/validating this row and replacing
            # it, so local callers cannot interleave a stale full-row update.
            updated = deepcopy(existing)
            payload = updated["payload"]
            metadata = payload["metadata"]
            metadata["confirmed_signal_ids"] = sorted(
                set(metadata.get("confirmed_signal_ids", [])) | set(additions)
            )
            updated["updated_at"] = utc_now().isoformat()
            self._store[record_id] = updated
            return updated

        if not self._jsonb_mode:
            raise ValueError("provider raw Bronze updates require the JSONB schema")

        # Merge additions against the row as it exists at UPDATE time. This
        # preserves stamps appended concurrently by another confirmation worker
        # while touching no other raw or provenance fields.
        await self._ensure_table()
        updated_at = utc_now().isoformat()
        await pool.execute(
            f"""UPDATE {self.table_name}
                SET data = jsonb_set(
                    jsonb_set(
                        data,
                        '{{payload,metadata,confirmed_signal_ids}}',
                        (
                            SELECT COALESCE(jsonb_agg(value ORDER BY value), '[]'::jsonb)
                            FROM (
                                SELECT DISTINCT value
                                FROM jsonb_array_elements_text(
                                    COALESCE(
                                        data #> '{{payload,metadata,confirmed_signal_ids}}',
                                        '[]'::jsonb
                                    ) || $2::jsonb
                                ) AS ids(value)
                            ) AS merged_ids
                        ),
                        true
                    ),
                    '{{updated_at}}', to_jsonb($3::text), true
                ), updated_at = NOW()
                WHERE id = $1""",
            record_id,
            json.dumps(additions),
            updated_at,
        )
        return await self.find_by_id_or_fail(record_id)

    @staticmethod
    def _confirmation_id_additions(existing: dict, data: dict) -> list[str]:
        """Validate one provider-record update and return only newly added IDs."""
        if not isinstance(existing, dict):
            raise ValueError("provider raw Bronze record is invalid")

        proposed = deepcopy(existing)
        proposed.update(deepcopy(data))
        old_payload = existing.get("payload")
        new_payload = proposed.get("payload")
        old_metadata = old_payload.get("metadata") if isinstance(old_payload, dict) else None
        new_metadata = new_payload.get("metadata") if isinstance(new_payload, dict) else None
        if not isinstance(old_metadata, dict) or not isinstance(new_metadata, dict):
            raise ValueError("provider raw Bronze confirmation metadata is invalid")

        old_ids = old_metadata.get("confirmed_signal_ids", [])
        new_ids = new_metadata.get("confirmed_signal_ids", [])
        if (
            not isinstance(old_ids, list)
            or not isinstance(new_ids, list)
            or any(not isinstance(value, str) or not value.strip() for value in old_ids + new_ids)
            or len(old_ids) != len(set(old_ids))
            or len(new_ids) != len(set(new_ids))
        ):
            raise ValueError("provider raw Bronze confirmation IDs are invalid")

        old_set = set(old_ids)
        new_set = set(new_ids)
        additions = new_set - old_set

        # Ignore the single allowed field while comparing the complete proposed
        # row to the stored row. This rejects changes to the provider payload,
        # provenance, rights/admission metadata, identity and idempotency fields,
        # as well as unexpected top-level fields.
        old_comparable = deepcopy(existing)
        new_comparable = deepcopy(proposed)
        old_comparable["payload"]["metadata"].pop("confirmed_signal_ids", None)
        new_comparable["payload"]["metadata"].pop("confirmed_signal_ids", None)
        if old_comparable != new_comparable:
            raise ValueError(
                "provider raw Bronze records are immutable except for confirmation IDs"
            )
        if not old_set.issubset(new_set) or not additions:
            raise ValueError("provider raw Bronze confirmation IDs must only be appended")
        return sorted(additions)

    async def ingest(
        self,
        source: str,
        source_tag: str,
        provider_record_id: str,
        payload: dict,
        schema_version: str = "1.0",
        entity_id: Optional[str] = None,
        entity_type: Optional[str] = None,
        tenant_id: str = "",
        # Provenance fields
        provenance_status: str = ProvenanceStatus.UNVERIFIED.value,
        license_status: str = "unknown",
        terms_status: str = "unknown",
        commercial_use_status: str = "unknown",
        model_training_status: str = "unknown",
        olympus_owned_source: bool = False,
        source_manifest_id: Optional[str] = None,
        sensitivity_classification: str = "unclassified",
        rights_decision_refs: Optional[dict[str, str]] = None,
    ) -> tuple[dict, bool]:
        """Ingest a raw record. Idempotent — skips duplicates.

        Provenance is computed from license_status and terms_status.
        Records with missing license are automatically quarantined and
        blocked from Silver promotion.

        Returns (record, is_new) where is_new is True for fresh inserts and
        False when the record already existed (duplicate).
        """
        record = make_raw_record(
            source=source,
            source_tag=source_tag,
            provider_record_id=provider_record_id,
            payload=payload,
            schema_version=schema_version,
            entity_id=entity_id,
            entity_type=entity_type,
            tenant_id=tenant_id,
            provenance_status=provenance_status,
            license_status=license_status,
            terms_status=terms_status,
            commercial_use_status=commercial_use_status,
            model_training_status=model_training_status,
            olympus_owned_source=olympus_owned_source,
            source_manifest_id=source_manifest_id,
            sensitivity_classification=sensitivity_classification,
            rights_decision_refs=rights_decision_refs,
        )

        if record.get("quarantine_status") == "quarantined":
            metrics.increment("lake_bronze_quarantined", labels={"source": source})
            logger.warning(
                f"Bronze record quarantined: source={source} "
                f"provenance={record.get('provenance_status')} "
                f"license={license_status}"
            )

        # Idempotency check — always scoped by tenant_id to prevent cross-tenant collision
        existing = await self.find_many(
            filters={"idempotency_key": record["idempotency_key"], "tenant_id": tenant_id}, limit=1
        )
        if existing:
            metrics.increment("lake_bronze_dedup", labels={"source": source})
            return existing[0], False

        result = await self.insert(record["id"], record)
        metrics.increment("lake_bronze_ingested", labels={"source": source})
        logger.info(f"Bronze ingested: source={source} tag={source_tag} id={provider_record_id}")
        return result, True

    async def ingest_batch(
        self,
        records: list[dict],
        source: str,
        source_tag: str,
        tenant_id: str = "",
    ) -> int:
        """Batch ingest. Returns count of new records (excludes duplicates)."""
        count = 0
        for rec in records:
            _, is_new = await self.ingest(
                source=source,
                source_tag=source_tag,
                provider_record_id=rec.get("id", str(uuid.uuid4())),
                payload=rec,
                entity_id=rec.get("entity_id", ""),
                entity_type=rec.get("entity_type", ""),
                tenant_id=tenant_id,
            )
            if is_new:
                count += 1
        return count

    async def query_by_source_tag(
        self, source_tag: str, *, tenant_id: str, limit: int = 100
    ) -> list[dict]:
        """Query source-tag records owned by one tenant, never global rows."""
        if not tenant_id:
            raise ValueError("tenant_id is required for source-tag queries")
        return await self.find_many(
            filters={"source_tag": source_tag, "tenant_id": tenant_id}, limit=limit
        )

    async def preflight_source_tag_rollback(
        self, source_tag: str, *, tenant_id: str
    ) -> list[dict]:
        """Fetch and validate the complete deletion set before external mutations."""
        if not tenant_id:
            raise ValueError("tenant_id is required for source-tag rollback")
        records = await self.query_by_source_tag(
            source_tag, tenant_id=tenant_id, limit=SOURCE_TAG_ROLLBACK_CAP + 1
        )
        if len(records) > SOURCE_TAG_ROLLBACK_CAP:
            raise ValueError(
                f"source-tag rollback exceeds safety cap of {SOURCE_TAG_ROLLBACK_CAP} rows"
            )
        return records

    async def rollback_by_source_tag(self, source_tag: str, *, tenant_id: str) -> int:
        """Delete this tenant's records for a source tag; fail closed above cap."""
        records = await self.preflight_source_tag_rollback(source_tag, tenant_id=tenant_id)
        count = 0
        for rec in records:
            if await self.delete(rec["id"]):
                count += 1
        if count > 0:
            logger.warning(f"Bronze rollback: source_tag={source_tag} deleted={count}")
            metrics.increment("lake_bronze_rollback", labels={"source_tag": source_tag})
        return count


# ═══════════════════════════════════════════════════════════════════════════
# SILVER — Validated, Deduplicated, Normalized
# ═══════════════════════════════════════════════════════════════════════════

class SilverRepository(BaseRepository):
    """
    Silver tier: validated, typed, deduplicated, entity-normalized records.
    Produced deterministically from Bronze inputs.
    """

    def __init__(self, domain: str = "default") -> None:
        super().__init__(f"silver_{domain}")
        self._domain = domain

    @staticmethod
    def check_promotion_eligibility(bronze_record: dict) -> tuple[bool, str]:
        """Check if a Bronze record is eligible for Silver promotion.

        Blocks promotion if:
        - quarantine_status == "quarantined"
        - provenance_status not in {valid}

        Returns (eligible, reason).
        """
        quarantine = bronze_record.get("quarantine_status", "quarantined")
        if quarantine == "quarantined":
            prov = bronze_record.get("provenance_status", "unverified")
            return False, f"quarantined_bronze_blocked_silver_promotion provenance={prov}"

        prov_status = bronze_record.get("provenance_status", "unverified")
        if prov_status != ProvenanceStatus.VALID.value:
            return False, f"provenance_not_valid provenance={prov_status}"

        return True, "eligible"

    async def upsert_record(
        self,
        entity_id: str,
        entity_type: str,
        source: str,
        source_tag: str,
        normalized: dict,
        bronze_id: str = "",
        tenant_id: str = "",
        bronze_record: Optional[dict] = None,
    ) -> dict:
        """Upsert a normalized record. Merges with existing entity data.

        Silver promotion is blocked if the originating Bronze record is quarantined
        or has invalid provenance. Pass bronze_record to enforce this gate.
        """
        if bronze_record is not None:
            eligible, reason = self.check_promotion_eligibility(bronze_record)
            if not eligible:
                metrics.increment("lake_silver_promotion_blocked", labels={"source": source})
                raise ValueError(f"Silver promotion blocked: {reason}")

        record_id = hashlib.sha256(f"{tenant_id}:{entity_type}:{entity_id}:{source}".encode()).hexdigest()[:24]

        existing = await self.find_by_id(record_id)
        if existing:
            # Merge: new data overwrites but preserves existing fields
            merged = {**existing, **normalized}
            merged["updated_at"] = utc_now().isoformat()
            merged["source_tag"] = source_tag
            merged["bronze_id"] = bronze_id
            result = await self.update(record_id, merged)
            metrics.increment("lake_silver_updated", labels={"entity_type": entity_type})
        else:
            data = {
                "entity_id": entity_id,
                "entity_type": entity_type,
                "source": source,
                "source_tag": source_tag,
                "bronze_id": bronze_id,
                "tenant_id": tenant_id,
                **normalized,
            }
            result = await self.insert(record_id, data)
            metrics.increment("lake_silver_created", labels={"entity_type": entity_type})

        return result

    async def get_entity(
        self, entity_id: str, entity_type: str, *, tenant_id: Optional[str]
    ) -> list[dict]:
        """Get Silver records for an entity, scoped to a tenant.

        Pass the caller's ``tenant_id`` to return that tenant's rows plus global
        tenant-less rows (never another tenant's). Pass ``tenant_id=None`` ONLY
        for cross-tenant ETL/graph jobs — an explicit, auditable opt-out. The
        keyword is required (no default) so a caller can never silently omit it.
        """
        return await _tenant_scoped_find(
            self, {"entity_id": entity_id, "entity_type": entity_type},
            tenant_id, limit=100,
        )

    async def rollback_by_source_tag(self, source_tag: str, *, tenant_id: str) -> int:
        """Delete this tenant's Silver records for a source tag."""
        records = await self.preflight_source_tag_rollback(source_tag, tenant_id=tenant_id)
        count = 0
        for rec in records:
            if await self.delete(rec["id"]):
                count += 1
        if count > 0:
            logger.warning(f"Silver rollback: source_tag={source_tag} deleted={count}")
        return count

    async def preflight_source_tag_rollback(
        self, source_tag: str, *, tenant_id: str
    ) -> list[dict]:
        """Fetch and validate this tenant's complete Silver deletion set."""
        if not tenant_id:
            raise ValueError("tenant_id is required for source-tag rollback")
        records = await self.find_many(
            filters={"source_tag": source_tag, "tenant_id": tenant_id},
            limit=SOURCE_TAG_ROLLBACK_CAP + 1,
        )
        if len(records) > SOURCE_TAG_ROLLBACK_CAP:
            raise ValueError(
                f"source-tag rollback exceeds safety cap of {SOURCE_TAG_ROLLBACK_CAP} rows"
            )
        return records


# ═══════════════════════════════════════════════════════════════════════════
# GOLD — Business Metrics, Features, Highlights
# ═══════════════════════════════════════════════════════════════════════════

class GoldRepository(BaseRepository):
    """
    Gold tier: business metrics, ML-ready features, intelligence highlights.
    Consumed by ML training, graph mutations, and intelligence APIs.
    """

    def __init__(self, domain: str = "default") -> None:
        super().__init__(f"gold_{domain}")
        self._domain = domain

    async def materialize(
        self,
        metric_name: str,
        entity_id: str,
        entity_type: str,
        value: Any,
        dimensions: Optional[dict] = None,
        source_tag: str = "",
        tenant_id: str = "",
        lineage_id: Optional[str] = None,
        source_manifest_ids: Optional[list] = None,
        model_training_eligible: bool = False,
    ) -> dict:
        """Materialize a metric/feature/highlight into Gold.

        lineage_id links this Gold record back to its Bronze source manifests
        and data rights grants for audit, revocation, and compliance.
        """
        # tenant_id is part of the identity: without it, two tenants
        # materializing the same metric for the same entity collide on one
        # record_id and silently overwrite each other's Gold value. Mirrors the
        # Silver record_id, which already includes tenant_id. (See
        # compute_record_id() below for a pure, reusable version of this exact
        # formula — e.g. scripts/gold_tenant_backfill.py rekeys rows written
        # under the pre-fix tenant-less formula by calling it directly instead
        # of forking the hash.)
        record_id = hashlib.sha256(
            f"{tenant_id}:{metric_name}:{entity_id}:{entity_type}".encode()
        ).hexdigest()[:24]

        data = {
            "metric_name": metric_name,
            "entity_id": entity_id,
            "entity_type": entity_type,
            "value": value,
            "dimensions": dimensions or {},
            "source_tag": source_tag,
            "tenant_id": tenant_id,
            "materialized_at": utc_now().isoformat(),
            "lineage_id": lineage_id or "",
            "source_manifest_ids": source_manifest_ids or [],
            "model_training_eligible": model_training_eligible,
        }

        existing = await self.find_by_id(record_id)
        if existing:
            result = await self.update(record_id, data)
            metrics.increment("lake_gold_updated", labels={"metric": metric_name})
        else:
            result = await self.insert(record_id, data)
            metrics.increment("lake_gold_created", labels={"metric": metric_name})

        return result

    async def increment_counted_event(
        self,
        *,
        metric_name: str,
        entity_id: str,
        entity_type: str,
        tenant_id: str,
        event_id: str,
        value: dict,
        dimensions: dict,
        source_tag: str = "",
        count_field: str = "activity_count",
        event_memory: int = 200,
    ) -> Optional[dict]:
        """Count ``event_id`` once in a tenant's Gold counter row, atomically.

        One statement adds 1 to ``value[count_field]`` and appends the event to
        ``dimensions.source_event_ids`` (kept to the last ``event_memory``),
        unless that event is already remembered. Concurrent writers for the same
        row never overwrite each other's count or evidence. ``value`` and
        ``dimensions`` describe the row when it is first created; their counter
        and event list are set by this method. Returns the stored row after the
        write, or None when the event was already counted or another tenant
        owns the row.
        """
        if not tenant_id or not event_id or event_memory < 1:
            raise ValueError("counted Gold events need a tenant, an event and a memory")
        record_id = self.compute_record_id(tenant_id, metric_name, entity_id, entity_type)
        now = utc_now().isoformat()
        initial = {
            "metric_name": metric_name,
            "entity_id": entity_id,
            "entity_type": entity_type,
            "value": {**value, count_field: 1},
            "dimensions": {**dimensions, "source_event_ids": [event_id]},
            "source_tag": source_tag,
            "tenant_id": tenant_id,
            "materialized_at": now,
            "lineage_id": "",
            "source_manifest_ids": [],
            "model_training_eligible": False,
        }
        pool = await self._ensure_pool()
        if pool is None:
            # In-memory store: no await between the read and the write, so the
            # event loop cannot interleave another increment.
            existing = self._store.get(record_id)
            if existing is None:
                self._store[record_id] = {**initial, "id": record_id, "created_at": now, "updated_at": now}
                return dict(self._store[record_id])
            if existing.get("tenant_id") != tenant_id:
                return None
            dims = existing.get("dimensions") if isinstance(existing.get("dimensions"), dict) else {}
            events = [e for e in dims.get("source_event_ids") or [] if isinstance(e, str)]
            if event_id in events:
                return None
            prior = existing.get("value") if isinstance(existing.get("value"), dict) else {}
            count = prior.get(count_field)
            count = count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 0
            existing["value"] = {**prior, count_field: count + 1}
            existing["dimensions"] = {**dims, "source_event_ids": (events + [event_id])[-event_memory:]}
            existing["materialized_at"] = now
            existing["updated_at"] = now
            metrics.increment("lake_gold_updated", labels={"metric": metric_name})
            return dict(existing)

        await self._ensure_table()
        table = self.table_name
        events_path = "'{dimensions,source_event_ids}'"
        count_path = f"ARRAY['value', $6::text]"
        row = await pool.fetchrow(
            f"""INSERT INTO {table} (id, data, tenant_id, created_at, updated_at)
                VALUES ($1, $2::jsonb, $3, NOW(), NOW())
                ON CONFLICT (id) DO UPDATE SET
                    data = jsonb_set(
                        jsonb_set(
                            jsonb_set({table}.data, {count_path}, to_jsonb(
                                GREATEST(COALESCE(
                                    CASE WHEN jsonb_typeof({table}.data #> {count_path}) = 'number'
                                         THEN ({table}.data #>> {count_path})::bigint END, 0), 0) + 1)),
                            {events_path},
                            (SELECT COALESCE(jsonb_agg(e ORDER BY o), '[]'::jsonb)
                               FROM jsonb_array_elements(
                                    CASE WHEN jsonb_typeof({table}.data #> {events_path}) = 'array'
                                         THEN {table}.data #> {events_path} ELSE '[]'::jsonb END
                                    || to_jsonb($4::text)) WITH ORDINALITY AS t(e, o)
                              WHERE o > (CASE WHEN jsonb_typeof({table}.data #> {events_path}) = 'array'
                                              THEN jsonb_array_length({table}.data #> {events_path})
                                              ELSE 0 END) + 1 - $5::int)),
                        '{{materialized_at}}', to_jsonb($7::text)),
                    updated_at = NOW()
                WHERE {table}.tenant_id = EXCLUDED.tenant_id
                  AND NOT (CASE WHEN jsonb_typeof({table}.data #> {events_path}) = 'array'
                                THEN {table}.data #> {events_path} ELSE '[]'::jsonb END) @> jsonb_build_array($4::text)
                RETURNING data""",
            record_id, json.dumps({**initial, "id": record_id}), tenant_id, event_id,
            int(event_memory), count_field, now,
        )
        if row is None:
            return None
        data = row["data"]
        metrics.increment("lake_gold_updated", labels={"metric": metric_name})
        return json.loads(data) if isinstance(data, str) else dict(data)

    @staticmethod
    def compute_record_id(tenant_id: str, metric_name: str, entity_id: str, entity_type: str) -> str:
        """Compute the tenant-inclusive Gold ``record_id`` — the exact formula
        ``materialize()`` hashes inline above, exposed as a pure, side-effect-free
        function.

        This does not change ``materialize()``'s behavior; it is purely additive.
        It exists so a caller that needs to know a row's canonical key WITHOUT
        writing (e.g. ``scripts/gold_tenant_backfill.py``, deciding whether an
        existing row is already correctly keyed before touching it) can reuse the
        real hash instead of reimplementing/forking it.
        """
        return hashlib.sha256(
            f"{tenant_id}:{metric_name}:{entity_id}:{entity_type}".encode()
        ).hexdigest()[:24]

    async def get_metrics(
        self,
        entity_id: str,
        entity_type: str = "",
        metric_name: str = "",
        *,
        tenant_id: Optional[str],
    ) -> list[dict]:
        """Query Gold metrics for an entity, scoped to a tenant.

        Returns the tenant's rows plus global tenant-less rows (never another
        tenant's). ``tenant_id=None`` is an explicit cross-tenant read for ETL.
        The keyword is required so a caller can never silently omit tenant scope.
        """
        filters: dict = {"entity_id": entity_id}
        if entity_type:
            filters["entity_type"] = entity_type
        if metric_name:
            filters["metric_name"] = metric_name
        return await _tenant_scoped_find(self, filters, tenant_id, limit=200)

    async def get_highlights(
        self, metric_name: str, limit: int = 50, *, tenant_id: Optional[str]
    ) -> list[dict]:
        """Get top highlights for a metric (e.g., top wallet risk scores).

        Scoped to a tenant's rows plus global tenant-less rows.
        ``tenant_id=None`` is an explicit cross-tenant read for ETL.
        """
        return await _tenant_scoped_find(
            self, {"metric_name": metric_name}, tenant_id,
            limit=limit, sort_by="updated_at", sort_order="desc",
        )


# ═══════════════════════════════════════════════════════════════════════════
# QUALITY CHECKS
# ═══════════════════════════════════════════════════════════════════════════

async def run_quality_checks(repo: BaseRepository, domain: str = "") -> dict:
    """Run data quality checks on a repository tier."""
    total = await repo.count()
    nulls = await repo.count(filters={"entity_id": ""})
    return {
        "domain": domain or repo.table_name,
        "total_records": total,
        "null_entity_count": nulls,
        "null_rate": round(nulls / max(total, 1), 4),
        "status": "healthy" if nulls / max(total, 1) < 0.05 else "degraded",
        "checked_at": utc_now().isoformat(),
    }


# ═══════════════════════════════════════════════════════════════════════════
# CONVENIENCE: Domain-specific lake instances
# ═══════════════════════════════════════════════════════════════════════════

# Market data
bronze_market = BronzeRepository("market")
silver_market = SilverRepository("market")
gold_market = GoldRepository("market")

# On-chain data
bronze_onchain = BronzeRepository("onchain")
silver_onchain = SilverRepository("onchain")
gold_onchain = GoldRepository("onchain")

# Social data
bronze_social = BronzeRepository("social")
silver_social = SilverRepository("social")
gold_social = GoldRepository("social")

# Identity / enrichment
bronze_identity = BronzeRepository("identity")
silver_identity = SilverRepository("identity")
gold_identity = GoldRepository("identity")

# Governance
bronze_governance = BronzeRepository("governance")
silver_governance = SilverRepository("governance")
gold_governance = GoldRepository("governance")

# TradFi
bronze_tradfi = BronzeRepository("tradfi")
silver_tradfi = SilverRepository("tradfi")
gold_tradfi = GoldRepository("tradfi")

# Intelligence surface repos — consumed by Profile 360 intelligence extension endpoints.
# These are populated by external ETL pipelines (Moralis, CoinGecko, DeFiLlama, Snapshot,
# Plaid, etc.) via GoldRepository.materialize().  The BaseRepository pattern means they
# operate in-memory during local/test runs and against asyncpg in production.
gold_entity_tiers = GoldRepository("entity_tiers")
gold_asset_composition = GoldRepository("asset_composition")
gold_entity_pnl = GoldRepository("entity_pnl")
gold_trading_profile = GoldRepository("trading_profile")
gold_location_history = GoldRepository("location_history")
gold_temporal_heatmap = GoldRepository("temporal_heatmap")
gold_social_intelligence = GoldRepository("social_intelligence")
gold_journey_economics = GoldRepository("journey_economics")
gold_ad_spend = GoldRepository("ad_spend")
gold_credit_signals = GoldRepository("credit_signals")
gold_tradfi_portfolio = GoldRepository("tradfi_portfolio")
gold_web3_daily_metrics = GoldRepository("web3_daily_metrics")

# Connector events — Bronze-only; connector sync events land here before flowing
# to the intelligence workers (no Silver/Gold tier; same consumer path as sdk_events).
bronze_connectors = BronzeRepository("connector_events")

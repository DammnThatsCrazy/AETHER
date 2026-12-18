"""AgenC read connector (WO-17, ADR-014): marketplace tasks as work evidence.

AgenC is a Solana agent marketplace. Aether only reads it: tasks, their
settlements and receipts. It never posts, claims, approves or pays a task.

Each task keeps its ``source_ref``, freshness and source label, and four
distinct roles: the task creator, the worker agent, the signing wallet and the
payout wallet. An amount is normalized only when the mint is recognized for the
task's chain (USDC on Solana); otherwise the raw atomic amount stays and the
asset is unknown. A settlement with no transaction signature is ``degraded``.

A receipt is ``claimed`` until the transfer is checked on-chain (by its
reported transfer authority and destination token account; a settlement
that does not report both stays ``claimed``, ``transfer_accounts_unreported``) through the
tenant's or operator's RPC (x402 ``VerificationEngine.check_transfer`` and
``resolve_rpc``), and only when chain checks are enabled. A definitive failure
is ``failed``; an unreachable RPC or unfinalized transfer leaves it ``claimed``
with the verdict noted, so a later sync re-checks it.

Sources: recorded fixtures (CI and the demo) and, for demo tenants only, the
operator-configured indexer at ``AGENC_API_BASE`` returning the same shape.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable, Mapping, Optional

from intelligence.work_evidence.contracts import sha256_digest
from shared.temporal.instant import coerce_utc_lenient

SOURCE = "agenc"
FIXTURE_PATH = Path(__file__).with_name("fixtures") / "agenc_demo.json"
ROLES = ("task_creator", "worker_agent", "signing_wallet", "payout_wallet")
CHAINS = {"mainnet": "solana:mainnet", "devnet": "solana:devnet"}
# Mints Aether can normalize, per chain (scale 6). Anything else stays raw.
KNOWN_MINTS: dict[tuple[str, str], tuple[str, int]] = {
    ("solana:mainnet", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"): ("USDC", 6),
}
TERMINAL_FAILURES = frozenset({"payer_mismatch", "amount_below_required", "reverted", "no_matching_transfer",
                               "malformed"})

Verifier = Callable[[str, Mapping[str, Any]], Awaitable[tuple[str, Optional[str]]]]


class AgencError(ValueError):
    """A task record that cannot be read as AgenC evidence."""


def _ref(kind: str, value: Any) -> Optional[str]:
    return f"solana:{kind}:{value}" if value else None


def _parse_time(value: Any) -> Optional[datetime]:
    return coerce_utc_lenient(value) if value else None


def normalize_task(raw: Mapping[str, Any], *, fetched_at: str, label: str, fixture: bool) -> dict[str, Any]:
    """One AgenC task as a marketplace task record (no verification yet)."""
    task_id = str(raw.get("task_id") or "").strip()
    if not task_id:
        raise AgencError("task_id is required")
    chain = CHAINS.get(str(raw.get("cluster") or "mainnet"))
    if chain is None:
        raise AgencError(f"unknown cluster {raw.get('cluster')!r}")
    roles = {
        "task_creator": _ref("wallet", raw.get("creator")),
        "worker_agent": _ref("agent", raw.get("worker_agent")),
        "signing_wallet": _ref("wallet", raw.get("signer")),
        "payout_wallet": _ref("wallet", raw.get("payout_wallet")),
    }
    reward = raw.get("reward") or {}
    settlement_raw = raw.get("settlement")
    settlement: Optional[dict[str, Any]] = None
    if settlement_raw:
        mint = str(settlement_raw.get("mint") or reward.get("mint") or "")
        atomic = settlement_raw.get("amount_atomic", reward.get("amount_atomic"))
        known = KNOWN_MINTS.get((chain, mint))
        if atomic is not None:
            try:
                parsed = Decimal(str(atomic))
            except InvalidOperation:
                raise AgencError("amount_atomic is not a number") from None
            if not parsed.is_finite() or parsed < 0 or parsed != parsed.to_integral_value():
                raise AgencError("amount_atomic must be a non-negative integer")
        amount = None
        if known is not None and atomic is not None:
            amount = format((Decimal(str(atomic)) / (Decimal(10) ** known[1])).normalize(), "f")
        signature = settlement_raw.get("signature") or None
        settlement = {
            "signature": signature,
            "mint": mint or None,
            "asset": known[0] if known else None,
            "amount_atomic": str(atomic) if atomic is not None else None,
            "amount": amount,
            # The SPL transfer's own accounts, as the source reports them: the transfer
            # authority (an escrow PDA for escrow payouts, not the task creator) and the
            # destination token account (not the payout wallet). Never inferred.
            "payer": _ref("wallet", settlement_raw.get("payer")),
            "destination_token_account": _ref("token_account", settlement_raw.get("destination_token_account")),
            "slot": settlement_raw.get("slot"),
            "degraded": signature is None,
        }
    fetched = _parse_time(fetched_at)
    updated = _parse_time(raw.get("updated_at"))
    # Task ids are unique per cluster only, so the cluster is part of the identity.
    source_ref = f"{SOURCE}:{chain.split(':')[-1]}:task:{task_id}"
    record = {
        "task_ref": source_ref,
        "source": SOURCE,
        "source_ref": source_ref,
        "task_id": task_id,
        "label": label,
        "fixture": fixture,
        "chain": chain,
        "status": str(raw.get("status") or "unknown"),
        "fetched_at": fetched_at,
        "source_updated_at": raw.get("updated_at"),
        "freshness_seconds": (int((fetched - updated).total_seconds()) if fetched and updated else None),
        **roles,
        "settlement": settlement,
        "commerce_order_ref": raw.get("commerce_order_ref") or None,
        "outcome": "linked" if raw.get("commerce_order_ref") else "unknown",
    }
    record["receipt"] = _unchecked_receipt(settlement)
    # Durable dedup key: the same task in the same state with the same settlement is one event.
    # Every settlement field the chain check reads is in it (mint, payer, destination account,
    # amount, signature), so an indexer's correction to any of them is re-checked, never dropped.
    record["event_key"] = sha256_digest([source_ref, record["status"], settlement, raw.get("updated_at")])
    return record


def _unchecked_receipt(settlement: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    if settlement is None:
        return {"grade": "missing", "verification": None, "verdict": None, "reason": "no_settlement"}
    if settlement.get("degraded"):
        return {"grade": "declared", "verification": "claimed", "verdict": None, "reason": "no_signature"}
    return {"grade": "provider_reported", "verification": "claimed", "verdict": None, "reason": "not_checked"}


async def corroborate(tenant_id: str, record: dict[str, Any], *, chain_checks: bool,
                      verify: Optional[Verifier]) -> dict[str, Any]:
    """Grade the record's receipt against the chain when checks are on and the asset is checkable."""
    settlement = record.get("settlement")
    receipt = _unchecked_receipt(settlement)
    if settlement is None or settlement.get("degraded"):
        return {**record, "receipt": receipt}
    if not chain_checks or verify is None:
        return {**record, "receipt": {**receipt, "reason": "chain_checks_off"}}
    if settlement.get("asset") is None or settlement.get("amount") is None:
        return {**record, "receipt": {**receipt, "reason": "unverifiable_asset"}}
    if not settlement.get("payer") or not settlement.get("destination_token_account"):
        # The chain check matches the transfer authority and destination token account;
        # comparing the creator or payout wallet instead would fail a genuine payout.
        return {**record, "receipt": {**receipt, "reason": "transfer_accounts_unreported"}}
    verdict, error = await verify(tenant_id, {
        "chain": record["chain"], "tx_hash": settlement["signature"], "asset_symbol": settlement["asset"],
        "amount": settlement["amount"], "payer": _address(settlement.get("payer")),
        "recipient": _address(settlement.get("destination_token_account")), "reference": record["task_ref"],
    })
    if verdict == "verified":
        # The transfer is proven; that the token account belongs to the payout wallet is as reported.
        graded = {"grade": "verified", "verification": "verified", "verdict": verdict, "reason": None,
                  "recipient_binding": "token_account_as_reported"}
    elif verdict in TERMINAL_FAILURES:
        graded = {"grade": "provider_reported", "verification": "failed", "verdict": verdict, "reason": error}
    else:  # unreachable RPC, not finalized, unverifiable: re-checked on the next sync
        graded = {**receipt, "verdict": verdict, "reason": error or verdict}
    return {**record, "receipt": {**graded, "checked_at": datetime.now(timezone.utc).isoformat()}}


def _address(ref: Optional[str]) -> str:
    return ref.rsplit(":", 1)[-1] if ref else ""


async def check_solana_transfer(tenant_id: str, transfer: Mapping[str, Any]) -> tuple[str, Optional[str]]:
    """The default verifier: x402 ``VerificationEngine.check_transfer`` through the tenant's RPC."""
    from value.x402.commerce_models import PaymentAuthorization
    from value.x402.verification import get_verification_engine

    environment = "live" if transfer["chain"] == "solana:mainnet" else "sandbox"
    authorization = PaymentAuthorization(
        tenant_id=tenant_id, challenge_id=f"work-evidence:{transfer['reference']}",
        approval_id="observed", payment_identifier=transfer["reference"],
        amount_usd=float(Decimal(str(transfer["amount"]))), asset_symbol=transfer["asset_symbol"],
        chain=transfer["chain"], environment=environment, recipient=transfer["recipient"],
        payer=transfer["payer"], facilitator_id="none")
    return await get_verification_engine().check_transfer(authorization, transfer["tx_hash"])


# ------------------------------------------------------------------ sources

@dataclass(frozen=True)
class SourceBatch:
    tasks: list[dict[str, Any]]
    label: str
    fixture: bool
    fetched_at: str


def fixture_source(path: Path = FIXTURE_PATH) -> SourceBatch:
    data = json.loads(path.read_text(encoding="utf-8"))
    return SourceBatch(tasks=list(data["tasks"]), label="operator", fixture=True,
                       fetched_at=str(data.get("recorded_at") or datetime.now(timezone.utc).isoformat()))


def demo_tenants() -> frozenset[str]:
    return frozenset(t.strip() for t in os.getenv("WORK_EVIDENCE_AGENC_DEMO_TENANTS", "").split(",") if t.strip())


async def live_source(base_url: Optional[str] = None) -> SourceBatch:
    """Read tasks from the operator-configured AgenC indexer (``AGENC_API_BASE``); read-only GET."""
    from shared.security.ssrf import send_public_request

    base = (base_url or os.getenv("AGENC_API_BASE", "")).rstrip("/")
    if not base:
        raise AgencError("agenc_not_configured")
    response = await send_public_request("GET", f"{base}/tasks", timeout=15.0, max_redirects=0)
    if response.status_code != 200:
        raise AgencError(f"agenc_unavailable: HTTP {response.status_code}")
    body = response.json()
    tasks = body.get("tasks") if isinstance(body, dict) else None
    if not isinstance(tasks, list):
        raise AgencError("agenc_unavailable: no task list")
    return SourceBatch(tasks=tasks, label="operator", fixture=False,
                       fetched_at=datetime.now(timezone.utc).isoformat())


def owned(tasks: list[Mapping[str, Any]], wallets: Iterable[str]) -> tuple[list[Mapping[str, Any]], int]:
    """Only tasks the tenant created (by its registered creator wallets); the rest are counted, not kept."""
    mine = {str(w).strip() for w in wallets if str(w).strip()}
    kept = [t for t in tasks if str(t.get("creator") or "") in mine]
    return kept, len(tasks) - len(kept)


__all__ = ["AgencError", "KNOWN_MINTS", "ROLES", "SourceBatch", "Verifier", "check_solana_transfer", "corroborate",
           "demo_tenants", "fixture_source", "live_source", "normalize_task", "owned"]

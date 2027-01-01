"""PR2 derivatives connector and accounting foundation tests."""
from __future__ import annotations

import importlib
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = ROOT / "services" / "api"


@pytest.fixture()
def deriv():
    original = list(sys.path)
    for name in list(sys.modules):
        if name == "value" or name.startswith("value."):
            sys.modules.pop(name, None)
    sys.path.insert(0, str(BACKEND_ROOT))
    try:
        yield SimpleNamespace(
            models=importlib.import_module("value.derivatives.models"),
            hyperliquid=importlib.import_module("value.derivatives.connectors.hyperliquid"),
            position=importlib.import_module("value.derivatives.position_engine"),
        )
    finally:
        sys.path[:] = original
        for name in list(sys.modules):
            if name == "value" or name.startswith("value."):
                sys.modules.pop(name, None)


def test_read_only_credentials_reject_mutating_scopes(deriv):
    with pytest.raises(deriv.models.ReadOnlyCredentialError):
        deriv.models.validate_read_only_scopes(["read", "orders:write", "withdraw"])
    deriv.models.validate_read_only_scopes(["read", "account:read", "fills:read"])


def test_hyperliquid_normalizes_fill_with_decimal_and_idempotency(deriv):
    connector = deriv.hyperliquid.HyperliquidConnector(tenant_id="tenant-a")
    obs = deriv.models.BronzeObservation(
        tenant_id="tenant-a",
        provider="hyperliquid",
        deployment="mainnet",
        record_type="raw_fill",
        source_record_id="hl-fill-1",
        raw_payload={"hash": "h1", "account": "0xabc", "coin": "BTC", "side": "B", "px": "100.5", "sz": "0.25", "fee": "0.01", "liquidity": "taker", "time": "2026-01-01T00:00:00Z"},
        observed_at="2026-01-01T00:00:01Z",
        idempotency_key="tenant-a:hyperliquid:mainnet:0xabc:hl-fill-1",
    )
    fill = connector.normalize(obs)[0]
    assert fill.price == Decimal("100.5")
    assert fill.quantity == Decimal("0.25")
    assert fill.idempotency_key == "tenant-a:hyperliquid:mainnet:acct_0xabc:hyperliquid:hl-fill-1"
    assert fill.execution_by_aether is False


def test_position_engine_reconstructs_epochs_and_net_pnl(deriv):
    F = deriv.models.NormalizedFillFact
    SourceRef = deriv.models.SourceRef
    OrderSide = deriv.models.OrderSide
    fills = [
        F("tenant-a", "import", "file", "acct", "BTC-PERP", "f1", OrderSide.BUY, Decimal("100"), Decimal("2"), "t1", fee_amount=Decimal("1"), source_ref=SourceRef("import", "f1", "t1")),
        F("tenant-a", "import", "file", "acct", "BTC-PERP", "f2", OrderSide.SELL, Decimal("110"), Decimal("1"), "t2", fee_amount=Decimal("1"), source_ref=SourceRef("import", "f2", "t2")),
        F("tenant-a", "import", "file", "acct", "BTC-PERP", "f3", OrderSide.SELL, Decimal("90"), Decimal("1"), "t3", fee_amount=Decimal("1"), source_ref=SourceRef("import", "f3", "t3")),
    ]
    state = None
    for fill in fills:
        state = deriv.position.apply_fill(state, fill)[-1]
    assert state.status == deriv.models.PositionStatus.CLOSED
    assert state.realized_pnl == Decimal("0")
    assert state.net_realized_pnl == Decimal("-3")
    assert state.closed_at == "t3"

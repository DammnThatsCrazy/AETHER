"""Read-only adapter fixtures, no network or credentials required."""
import pytest

from aether_agentic import build_crypto_observation, read_perpetual_fills, read_wallet_transfers

_SCOPE = dict(tenant_id="tenant", agent_id="agent", integration_id="source")


@pytest.mark.parametrize(("provider", "record"), [
    ("hyperliquid", dict(coin="ETH", px="13.40", sz="2.1", side="B")),
    ("okx", dict(instId="ETH-USDT-SWAP", fillPx="13.40", fillSz="2.1", side="buy")),
    ("bybit", dict(symbol="ETHUSDT", execPrice="13.40", execQty="2.1", side="Buy")),
    ("dydx", dict(market="ETH-USD", price="13.40", size="2.1", side="BUY")),
    ("binance", dict(symbol="ETHUSDT", price="13.40", qty="2.1", side="BUY")),
    ("deribit", dict(instrument_name="ETH-PERPETUAL", price="13.40", amount="2.1", direction="buy")),
])
def test_native_perpetual_fills(provider, record):
    def read(symbol, since, limit):
        assert (symbol, since, limit) == ("ETH/USDT:USDT", 10, 100)
        return [dict(symbol=symbol, datetime="2026-10-01T00:00:00Z", id="1", price=13.4,
                     info={**record, "private_key": "omitted"})]

    fill, = read_perpetual_fills(**_SCOPE, provider=provider, fetch_my_trades=read,
                                 symbol="ETH/USDT:USDT", since_ms=10)
    assert fill.source["provider_event_id"] == "ETH/USDT:USDT:1"
    assert fill.economics["price"] == "13.40"
    assert fill.economics["side"] == "buy" and fill.economics["quantity"] == "2.1"
    assert "omitted" not in str(fill.to_dict())


@pytest.mark.parametrize(("provider", "record", "rail"), [
    ("privy", dict(asset="USDC", destination_amount="0", chain="base"), "wallet"),
    ("bridge", dict(amount="0", source=dict(payment_rail="ach", currency="usd")), "ach"),
    ("circle", dict(amount=dict(amount="0", currency="USD")), "stablecoin"),
])
def test_funding_observations(provider, record, rail):
    observed = build_crypto_observation(**_SCOPE, provider=provider, provider_event_id="evt",
                                        kind="funding", record=record)
    assert observed.economics["rail"] == rail
    assert observed.economics["amount"] == "0"
    assert observed.economics["is_execution_by_aether"] is False


@pytest.mark.parametrize("field", ["maxAmountRequired", "amount"])
def test_x402_atomic_units_are_not_amounts_or_terminal_claims(field):
    option = dict(asset="USDC", network="eip155:8453", signature="private")
    option[field] = "10000000000000000001"
    observation = build_crypto_observation(**_SCOPE, provider="coinbase_x402", provider_event_id="evt",
                                           kind="x402_requirement", record=option)
    assert observation.economics["amount_atomic"] == option[field]
    assert "amount" not in observation.economics
    assert observation.event_name == "agent_activity_observed"
    assert "signature" not in str(observation.to_dict())


def test_spl_checked_transfer():
    observed = build_crypto_observation(
        **_SCOPE, provider="helius", provider_event_id="sig:1", kind="spl_transfer",
        record=dict(type="transferChecked", info=dict(mint="mint", tokenAmount=dict(amount="101", uiAmount=0.101))),
    )
    assert observed.economics["network"] == "solana"
    assert observed.economics["amount_atomic"] == "101"


def test_read_evm_receipt_filters_wallet_removed_and_nonfungible_logs():
    wallet, tx = "0x" + "ab" * 20, "0x" + "ab" * 32
    transfer = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
    a, b = "0x" + "0" * 24 + wallet[2:], "0x" + "0" * 64
    log = dict(address="0x" + "cc" * 20, data="0x" + "f" * 64, topics=[transfer, a, b], logIndex="0x1")
    receipt = dict(transactionHash=tx, status="0x1", logs=[
        log, dict(log, topics=[transfer, b, a], logIndex="0x2"), dict(log, removed=True),
        dict(log, topics=[transfer, b, b]), dict(log, topics=[transfer, a, b, b]),
    ])

    def rpc(method, params):
        if method == "eth_chainId":
            return "0x2105"
        assert method == "eth_getTransactionReceipt" and params == [tx]
        return receipt

    args = dict(**_SCOPE, provider="alchemy", wallet=wallet, transaction_hash=tx, rpc=rpc)
    first, second = read_wallet_transfers(**args)
    assert first.economics["network"] == "eip155:8453"
    assert first.economics["amount_atomic"] == str(2**256 - 1)
    assert first.economics["direction"] == "outbound" and second.economics["direction"] == "inbound"
    assert first.source != second.source
    receipt["status"] = "0x0"
    assert read_wallet_transfers(**args) == []
    receipt["transactionHash"] = "different"
    with pytest.raises(ValueError):
        read_wallet_transfers(**args)


@pytest.mark.parametrize("price", [0.1, None, "Infinity", "NaN", True, "-1"])
def test_invalid_money_rejected(price):
    with pytest.raises(ValueError):
        build_crypto_observation(**_SCOPE, provider="hyperliquid", provider_event_id="1",
                                 kind="perpetual_fill", record=dict(coin="ETH", px=price, sz="2", side="B"))

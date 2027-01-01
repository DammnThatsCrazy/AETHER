import asyncio
import base64
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from aether_agentic import http_reads
from aether_agentic.account_reads import ACCOUNTS, account_plan
from aether_agentic.feed_workflows import read_source
from aether_agentic.key_checks import key_access
from aether_agentic.position_reads import position_plan
from aether_agentic.settings import scoped, settings, use_settings
from aether_agentic.signing import coinbase_headers, signed_token
from aether_agentic.transfer_reads import transfer_plan

END = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
START = END - timedelta(hours=6)
WINDOW = START, END
AT = END - timedelta(hours=1)
MS, SECONDS, ISO = int(AT.timestamp() * 1000), int(AT.timestamp()), AT.isoformat().replace("+00:00", "Z")
ACCOUNT = "0x" + "a" * 40
BTC_POOL = "0x47c031236e19d024b42f8AE6780E44A573170703"


def answer(monkeypatch, *pages):
    """Serve each prepared answer once and keep the requests."""
    calls, left = [], list(pages)

    async def send(client, request, *, stream=False):
        assert not client.follow_redirects and not client.trust_env and request.url.scheme == "https"
        calls.append(request)
        page = left.pop(0)
        status, data = page if isinstance(page, tuple) else (200, page)
        return httpx.Response(status, request=request, json=data)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return calls


def read(plan, values, window=WINDOW):
    case, = plan.values()

    async def run():
        with use_settings(values):
            return [row async for row in read_source(case, tenant_id="t", window=window)]

    return asyncio.run(run())


def pem(kind):
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    key = (ec.generate_private_key(ec.SECP256R1()) if kind == "ec" else
           rsa.generate_private_key(public_exponent=65537, key_size=2048))
    return key, key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()


def test_a_scoped_read_never_falls_back_to_the_process(monkeypatch):
    monkeypatch.setenv("HYPERLIQUID_USER", ACCOUNT)
    assert settings["HYPERLIQUID_USER"] == ACCOUNT and not scoped()
    with use_settings({"OTHER": "x"}):
        assert scoped() and settings.get("HYPERLIQUID_USER") is None and list(settings) == ["OTHER"]
        with pytest.raises(KeyError):
            settings["HYPERLIQUID_USER"]
    assert not scoped() and "x" not in repr(settings)
    with pytest.raises(ValueError):
        with use_settings({"A": 1}):
            pass


def test_a_token_kept_by_the_process_does_not_serve_a_scoped_read(monkeypatch):
    monkeypatch.setitem(http_reads._ACCESS, ("P", "client"), ("kept", float("inf")))
    assert http_reads._usable("P", "client") == "kept"
    with use_settings({}):
        assert http_reads._usable("P", "client") is None


def lighter(**change):
    return dict(dict(trade_id_str="7", market_id=1, market_kind="perps", size="0.5", price="60000", ask_account_id=12,
                     bid_account_id=99, timestamp=MS), **change)


def test_lighter_reports_the_side_of_the_account_and_stops_at_the_window(monkeypatch):
    old = lighter(trade_id_str="1", timestamp=int(START.timestamp() * 1000) - 5)
    calls = answer(monkeypatch, dict(code=200, trades=[lighter()] * 1 + [old] * 99, next_cursor="more"))
    # The repeated old rows are malformed on purpose: one page must not hold a trade twice.
    with pytest.raises(ValueError, match="repeated"):
        read(account_plan(None, "lighter", "BTC"), {"LIGHTER_ACCOUNT": "12"})
    assert len(calls) == 1
    answer(monkeypatch, dict(code=200, trades=[lighter(), lighter(trade_id_str="6", ask_account_id=99, bid_account_id=12), old]))
    sold, bought = read(account_plan(None, "lighter", "BTC"), {"LIGHTER_ACCOUNT": "12"})
    assert (sold["metrics"]["side_sign"], bought["metrics"]["side_sign"]) == ("-1", "1")
    assert sold["dimensions"]["instrument"] == "BTC-PERP" and "trading_commission" not in sold["metrics"]
    answer(monkeypatch, dict(code=200, trades=[lighter(bid_account_id=12)]))
    with pytest.raises(ValueError, match="unexpected trade"):
        read(account_plan(None, "lighter", "BTC"), {"LIGHTER_ACCOUNT": "12"})


def test_lighter_positions(monkeypatch):
    position = dict(symbol="BTC", sign=-1, position="0.2", avg_entry_price="60000", position_value="12100",
                    unrealized_pnl="-100", liquidation_price="0")
    answer(monkeypatch, dict(code=200, accounts=[dict(positions=[position], total_asset_value="500",
                                                      cross_maintenance_margin_requirement="20")]))
    held, account = read(position_plan("lighter", "positions"), {"LIGHTER_ACCOUNT": "12"}, None)
    assert held["metrics"]["quantity"] == "-0.2" and "liquidation_price" not in held["metrics"]
    assert account["metrics"]["account_value"] == "500"


def gmx(**change):
    return dict(dict(id="0x1:4", account=ACCOUNT, marketAddress=BTC_POOL, orderType=2, isLong=True,
                     sizeDeltaUsd="1", sizeDeltaInTokens="150000000", executionPrice="600000" + "0" * 21,
                     pnlUsd="-5" + "0" * 29, positionFeeAmount="1500000",
                     initialCollateralTokenAddress="0xAF88d065e77c8cC2239327C5EDb3A432268e5831", timestamp=SECONDS), **change)


def test_gmx_scales_exactly_and_names_a_result_only_when_a_position_shrinks(monkeypatch):
    rows = [gmx(), gmx(id="0x2:4", orderType=7), gmx(id="0x3:4", orderType=4, isLong=False,
                                                     initialCollateralTokenAddress="0x" + "9" * 40)]
    calls = answer(monkeypatch, {"data": {"TradeAction": rows}})
    opened, liquidated, covered = read(account_plan(None, "gmx", "BTC"), {"GMX_ACCOUNT": ACCOUNT.upper().replace("X", "x")})
    assert opened["metrics"] == {"quantity": "1.5", "price": "60000", "side_sign": "1", "trading_commission": "1.5"}
    assert liquidated["metrics"]["side_sign"] == "-1" and liquidated["metrics"]["realized_pnl"] == "-0.5"
    assert covered["metrics"]["side_sign"] == "1" and "trading_commission" not in covered["metrics"]
    variables = json.loads(calls[0].content)["variables"]
    assert variables["from"] == START.timestamp() and variables["to"] == END.timestamp() and BTC_POOL in variables["markets"]


def test_gmx_refuses_errors_and_another_account(monkeypatch):
    for page in ({"errors": [{"message": "no"}]}, {"data": {"TradeAction": [gmx(account="0x" + "b" * 40)]}},
                 {"data": {"TradeAction": [gmx(sizeDeltaInTokens=None)]}}):
        answer(monkeypatch, page)
        with pytest.raises(ValueError):
            read(account_plan(None, "gmx", "BTC"), {"GMX_ACCOUNT": ACCOUNT})


PRIVY = {"PRIVY_APP_ID": "app", "PRIVY_APP_SECRET": "hidden", "PRIVY_WALLET_ID": "w1"}


def privy(key, at=MS, kind="transfer_sent", **change):
    detail = dict(type=kind, chain="base", asset="usdc", raw_value="2500000", raw_value_decimals=6)
    return dict(dict(privy_transaction_id=key, transaction_hash="0x1", wallet_id="w1", status="confirmed",
                     created_at=at, details=detail), **change)


def test_privy_signs_direction_skips_other_actions_and_stops_early(monkeypatch):
    before = int(START.timestamp() * 1000) - 1
    calls = answer(monkeypatch, dict(transactions=[
        privy("a"), privy("b", kind="transfer_received", status="finalized"), privy("c", details=None), privy("d", before)],
        next_cursor="older"))
    sent, received = read(transfer_plan("privy", "base", "usdc"), PRIVY)
    assert (sent["metrics"]["net_flow"], received["metrics"]["net_flow"]) == ("-2.5", "2.5")
    assert (sent["stage"], received["stage"]) == ("confirmed", "settled") and sent["dimensions"] == {"network": "base"}
    assert len(calls) == 1 and calls[0].headers["privy-app-id"] == "app"
    assert base64.b64decode(calls[0].headers["authorization"][6:]) == b"app:hidden"
    answer(monkeypatch, dict(transactions=[privy("a", MS - 5), privy("b")], next_cursor=None))
    with pytest.raises(ValueError, match="unexpected wallet history"):
        read(transfer_plan("privy", "base", "usdc"), PRIVY)


def bridge(key="t1", **change):
    return dict(dict(id=key, state="payment_processed", amount="100", created_at=ISO, updated_at=ISO,
                     source={"currency": "usdc"}, destination={"currency": "eurc"},
                     receipt=dict(initial_amount="100", final_amount="91.5", final_amount_currency="eurc",
                                  exchange_fee="0.5", exchange_fee_currency="usdc")), **change)


def test_bridge_keeps_both_sides_of_a_conversion(monkeypatch):
    calls = answer(monkeypatch, dict(count=3, data=[
        bridge(), bridge("t2", state="awaiting_funds", receipt=None), bridge("t3", source={"currency": "doge2"})]))
    done, waiting, unlisted = read(transfer_plan("bridge"), {"BRIDGE_API_KEY": "hidden"})
    assert done["stage"] == "settled" and done["metrics"] == {"amount": "100", "received": "91.5", "fee": "0.5"}
    assert done["metric_units"] == {"amount": "USDC", "received": "EURC", "fee": "USDC"}
    assert waiting["stage"] == "requested" and waiting["metrics"] == {"amount": "100"}
    assert unlisted["metrics"]["unlisted_asset"] == "1" and "amount" not in unlisted["metrics"]
    assert calls[0].headers["api-key"] == "hidden" and "hidden" not in str(calls[0].url)
    answer(monkeypatch, dict(count=1, data=[bridge(state="new_state")]))
    with pytest.raises(ValueError, match="unmapped stage"):
        read(transfer_plan("bridge"), {"BRIDGE_API_KEY": "hidden"})


def circle(key, token, **change):
    return dict(dict(id=key, state="COMPLETE", transactionType="OUTBOUND", tokenId=token, blockchain="BASE",
                     amounts=["7"], networkFee="0.001", updateDate=ISO, createDate=ISO), **change)


def test_circle_trusts_a_contract_and_never_a_symbol(monkeypatch):
    real, fake = "0" * 8 + "-0000-0000-0000-" + "0" * 12, "1" * 8 + "-0000-0000-0000-" + "0" * 12
    token = dict(blockchain="BASE", isNative=False, symbol="USDC")
    calls = answer(
        monkeypatch, {"data": {"transactions": [circle("a", real), circle("b", fake), circle("c", real, transactionType="INBOUND")]}},
        {"data": {"token": {**token, "tokenAddress": "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"}}},
        {"data": {"token": {**token, "tokenAddress": "0x" + "9" * 40}}})
    paid, fake_row, got = read(transfer_plan("circle"), {"CIRCLE_API_KEY": "hidden"})
    assert paid["metrics"] == {"amount": "7", "net_flow": "-7", "fee": "0.001"} and paid["metric_units"]["fee"] == "ETH"
    assert "amount" not in fake_row["metrics"] and got["metrics"]["net_flow"] == "7"
    assert len(calls) == 3  # one token is looked up once


def test_fireblocks_signs_each_path_and_ignores_other_operations(monkeypatch):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    key, text = pem("rsa")
    row = dict(id="a", status="COMPLETED", operation="TRANSFER", assetId="BTC", createdAt=MS, lastUpdated=MS,
               amountInfo=dict(amount="1.5", netAmount="1.4"), feeInfo=dict(networkFee="0.0001"), feeCurrency="BTC")
    calls = answer(monkeypatch, [row, {**row, "id": "b", "operation": "CONTRACT_CALL"}, {**row, "id": "c", "assetId": "USDC_X"},
                                 {**row, "id": "d", "lastUpdated": MS - 10**9}])
    moved, unlisted = read(transfer_plan("fireblocks"), {"FIREBLOCKS_API_KEY": "user", "FIREBLOCKS_PRIVATE_KEY": text})
    assert moved["metrics"] == {"amount": "1.5", "received": "1.4", "fee": "0.0001"}
    assert "amount" not in unlisted["metrics"]
    head, claims, signature = calls[0].headers["authorization"][7:].split(".")
    padded = json.loads(base64.urlsafe_b64decode(claims + "=="))
    assert padded["uri"] == calls[0].url.raw_path.decode() and padded["exp"] - padded["iat"] < 55
    key.public_key().verify(base64.urlsafe_b64decode(signature + "=="), f"{head}.{claims}".encode(),
                            padding.PKCS1v15(), hashes.SHA256())


def test_transfer_reader_accepts_only_its_reviewed_mapping():
    plan = transfer_plan("bridge")
    plan["bridge_transfers"]["feed"]["provider_note"] = "x"
    with pytest.raises((ValueError, TypeError)):
        read(plan, {"BRIDGE_API_KEY": "hidden"})
    for arguments in (("privy",), ("privy", "base", "usdt"), ("bridge", "base"), ("rail",)):
        with pytest.raises(ValueError):
            transfer_plan(*arguments)


def test_a_checkpoint_belongs_to_one_privy_wallet(tmp_path):
    from datetime import timedelta

    from aether_agentic.feed_sync import sync_windows

    start = datetime.fromtimestamp(MS // 1000, timezone.utc)
    read_by = []

    def run(wallet):
        async def collect(*_):
            read_by.append(wallet)
            return True

        with use_settings({**PRIVY, "PRIVY_WALLET_ID": wallet}):
            return asyncio.run(sync_windows(tmp_path / "progress", transfer_plan("privy", "base", "usdc"), collect,
                                            tenant="t", destination="https://x.test", base=tmp_path, start=start,
                                            stop=start + timedelta(hours=1), hours=1))

    run("w1")
    run("w1")
    with pytest.raises(ValueError, match="does not match"):
        run("w2")
    assert read_by == ["w1"]


def test_coinbase_key_signs_each_request(monkeypatch):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    key, text = pem("ec")
    # An environment line often holds the PEM with its line breaks written as \n.
    with use_settings({"COINBASE_KEY_NAME": "name", "COINBASE_PRIVATE_KEY": text.replace("\n", "\\n")}):
        token = coinbase_headers("GET", "/path")["Authorization"][7:]
    head, claims, signature = token.split(".")
    raw = base64.urlsafe_b64decode(signature + "==")
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    key.public_key().verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    # A single-line form field drops them, or puts spaces in their place.
    for kind in ("ec", "rsa"):
        for gap in ("", " "):
            assert signed_token(pem(kind)[1].replace("\n", gap), {"a": 1}).count(".") == 2
    assert json.loads(base64.urlsafe_b64decode(claims + "=="))["uri"] == "GET api.coinbase.com/path"
    edwards = ed25519.Ed25519PrivateKey.generate()
    seed = edwards.private_bytes_raw() + edwards.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    head, claims, signature = signed_token(base64.b64encode(seed).decode(), {}).split(".")
    edwards.public_key().verify(base64.urlsafe_b64decode(signature + "=="), f"{head}.{claims}".encode())
    with use_settings({"COINBASE_VIEW_JWT": "made"}):
        assert coinbase_headers("GET", "/path") == {"Authorization": "Bearer made"}


def test_packaged_mappings_match_the_examples():
    accounts = json.loads((Path(__file__).parents[1] / "examples/mcp/accounts.json").read_text())
    for provider in ACCOUNTS:
        symbol = next(iter(ACCOUNTS[provider]["feed"]["instruments"]))
        assert account_plan(None, provider, symbol) == account_plan(accounts, provider, symbol)


SECRET = base64.b64encode(b"local-test-secret").decode()
KEYS = {name + suffix: SECRET for name in ("KRAKEN", "BINANCE", "BYBIT", "OKX", "KUCOIN", "GEMINI", "BRIDGE")
        for suffix in ("_API_KEY", "_API_SECRET", "_PASSPHRASE")} | {
    "DERIBIT_CLIENT_ID": "id", "DERIBIT_CLIENT_SECRET": "hidden", "COINBASE_VIEW_JWT": "made", **PRIVY}
BINANCE = dict(ipRestrict=False, enableReading=True, enableWithdrawals=False, enableFixReadOnly=True)


@pytest.mark.parametrize("provider,data,expected", [
    ("coinbase", dict(can_view=True, can_trade=False, can_transfer=False), "read_only"),
    ("coinbase", dict(can_view=True, can_trade=False, can_transfer=True), "can_act"),
    ("kraken", dict(error=[], result=dict(permissions=["query-funds", "query-closed-trades"])), "read_only"),
    ("kraken", dict(error=[], result=dict(permissions=["query-closed-trades", "something-new"])), "can_act"),
    ("binance", BINANCE, "read_only"),
    ("binance", BINANCE | dict(enableAnythingLater=True), "can_act"),
    ("bybit", dict(retCode=0, result=dict(readOnly=1)), "read_only"),
    ("bybit", dict(retCode=0, result=dict(readOnly=0)), "can_act"),
    ("okx", dict(code="0", data=[dict(perm="read_only")]), "read_only"),
    ("okx", dict(code="0", data=[dict(perm="read_only,trade")]), "can_act"),
    ("kucoin", dict(code="200000", data=dict(permission="General")), "read_only"),
    ("kucoin", dict(code="200000", data=dict(permission="General,Spot")), "can_act"),
    ("gemini", dict(isAuditor=True, isTrader=False, isFundManager=False), "read_only"),
    ("gemini", dict(isAuditor=False, isTrader=True, isFundManager=False), "can_act"),
    ("deribit", dict(result=dict(scope="session:a account:read trade:read wallet:none")), "read_only"),
    ("deribit", dict(result=dict(scope="account:read trade:read wallet:read_write")), "can_act"),
    ("bridge", dict(scopes=["transfer:read"]), "read_only"),
    ("bridge", dict(scopes=["bridge:api_unrestricted"]), "can_act"),
    ("privy", (403, dict(code="insufficient_app_secret_permissions")), "read_only"),
    ("privy", (403, dict(error="address not allowed")), "unknown"),
    ("privy", dict(data=[]), "can_act"),
])
def test_key_access(monkeypatch, provider, data, expected):
    calls = answer(monkeypatch, data)
    with use_settings(KEYS):
        assert asyncio.run(key_access(provider)) == expected
    assert len(calls) == 1 and "hidden" not in str(calls[0].url) and SECRET not in str(calls[0].url)


def test_key_access_without_a_question(monkeypatch):
    answer(monkeypatch)
    with use_settings({"STRIPE_READ_KEY": "sk_x"}):
        assert asyncio.run(key_access("stripe")) == "can_act"
    with use_settings({"STRIPE_READ_KEY": "rk_x"}):
        assert asyncio.run(key_access("stripe")) == "unknown"
    assert asyncio.run(key_access("gmx")) == "no_key" and asyncio.run(key_access("alpaca")) == "unknown"


def test_a_key_that_cannot_read_is_refused(monkeypatch):
    answer(monkeypatch, dict(can_view=False, can_trade=False, can_transfer=False))
    with use_settings(KEYS), pytest.raises(ValueError, match="cannot read"):
        asyncio.run(key_access("coinbase"))

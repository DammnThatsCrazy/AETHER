"""USDC on every listed network: one table feeds the verifier, the RPC credentials and the rail matrix."""
from __future__ import annotations

import json
import re

import httpx
import pytest

from value.commerce.rail_matrix import RailSupport, classify_rail
from value.x402 import verification
from value.x402.commerce_models import PaymentAuthorization
from value.x402.credential_slots import RPC_PROVIDERS, rpc_provider_for_chain
from value.x402.interceptor import X402Interceptor
from value.x402.usdc_chains import BY_CHAIN, USDC_CHAINS

PAYER, SELLER = "0x" + "22" * 20, "0x" + "11" * 20
BRIDGED = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"  # USDC.e on Polygon, which Circle does not issue


def test_every_network_is_listed_once_and_reaches_every_part() -> None:
    for field in ("chain", "slug", "provider", "name"):
        assert len({getattr(c, field) for c in USDC_CHAINS}) == len(USDC_CHAINS)
    assert len(RPC_PROVIDERS) == len(USDC_CHAINS)
    for c in USDC_CHAINS:
        assert verification.is_verifiable("USDC", c.chain) and rpc_provider_for_chain(c.chain) == c.provider
        assert re.fullmatch(r"0x[0-9a-fA-F]{40}" if c.vm == "evm" else r"[1-9A-HJ-NP-Za-km-z]{43,44}", c.contract)
        assert (classify_rail(c.chain) is RailSupport.SUPPORTED_SANDBOX) is c.testnet
    assert not verification.is_verifiable("USDC", "eip155:5042")  # Arc: left out on purpose
    assert not verification.is_verifiable("USDT", "eip155:1")


@pytest.mark.asyncio
@pytest.mark.parametrize(("chain", "contract", "deep", "want"), [
    ("eip155:42161", None, 2, None),
    ("eip155:42161", None, 1, "not_finalized"),
    ("eip155:1", None, 11, "not_finalized"),
    ("eip155:1", None, 12, None),
    ("eip155:137", None, 31, "not_finalized"),
    ("eip155:137", None, 32, None),
    ("eip155:137", BRIDGED, 32, "no_matching_transfer"),
    ("eip155:42161", BY_CHAIN["eip155:1"].contract, 2, "no_matching_transfer"),
])
async def test_a_payment_counts_only_in_that_networks_own_usdc_once_final(monkeypatch, chain, contract, deep, want) -> None:
    def topic(address: str) -> str:
        return "0x" + address[2:].rjust(64, "0")

    async def call(rpc, payload, timeout):
        if payload["method"] == "eth_blockNumber":
            return {"result": hex(100 + deep - 1)}
        return {"result": {"status": "0x1", "blockNumber": hex(100), "logs": [{
            "address": contract or BY_CHAIN[chain].contract.lower(), "data": hex(1_000_000), "topics": [
                "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef", topic(PAYER), topic(SELLER)]}]}}

    async def rpc(self, authorization):
        return httpx.URL("https://rpc.example.com")

    monkeypatch.setattr(verification, "_rpc_call", call)
    monkeypatch.setattr(verification.VerificationEngine, "_resolve_rpc", rpc)
    ok, error = await verification.get_verification_engine()._verify_evm(PaymentAuthorization(
        tenant_id="t", challenge_id="c", approval_id="a", payment_identifier="p", amount_usd=1.0, asset_symbol="USDC",
        chain=chain, environment="sandbox", recipient=SELLER, payer=PAYER, facilitator_id="f"), "0x" + "e" * 64)
    assert ok is (want is None) and (error is None if want is None else error.startswith(want))


@pytest.mark.parametrize(("sent", "want"), [
    ({"chain": "eip155:42161"}, "eip155:42161"), ({"network": "base"}, "eip155:8453"), ({"network": "Polygon"}, "eip155:137"),
    ({"network": "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"}, "solana:mainnet"), ({"network": "solana-devnet"}, "solana:devnet"),
    ({"chain": "eip155:424242"}, "eip155:424242"), ({}, "unknown"),
])
def test_a_report_that_names_no_network_is_not_taken_for_ethereum(sent, want) -> None:
    read = X402Interceptor(event_producer=object())
    header = json.dumps({"amount": 1.0, "recipient": SELLER, "tx_hash": "0x1", "payer": PAYER, **sent})
    assert read.parse_payment_required(header).chain == read.parse_payment_proof(header).chain == want
    assert verification.is_verifiable("USDC", want) is (want not in ("unknown", "eip155:424242"))

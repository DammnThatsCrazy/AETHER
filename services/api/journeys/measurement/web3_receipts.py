"""Read-only EVM receipt evidence for one configured ERC-20 route.

Called from the measurement job, never from the SDK or the dashboard. A
recheck replaces the whole result, including when a previously final leg
disappears. No client amount, destination, fee or confirmation is trusted.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from graph.interop.providers.debridge import DebridgeAdapter, TOPIC_CLAIMED, TOPIC_SENT
from graph.onchain.rpc_gateway import RPCGateway
from graph.web3.registries import Web3ObservationRepository
from repositories.interop_repos import InteropMessageRepo
from value.valuation.service import DEFAULT_REPORTING_ASSET_ID, ValuationService

TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ADDRESS = r"^0x[0-9a-f]{40}$"
HASH = r"^0x[0-9a-f]{64}$"


class Network(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    chain: int = Field(gt=0)
    token: str = Field(pattern=ADDRESS)
    gateway: str = Field(pattern=ADDRESS)
    confirmations: int = Field(ge=1)


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: Network
    destination: Network
    asset_id: str = Field(min_length=1)
    decimals: int = Field(ge=0, le=36)
    fee_units: int = Field(ge=0)
    # Allowlisted direct transfers may be qualifying actions without being goals.
    recipients: dict[str, bool] = Field(default_factory=dict)
    bridge_goal: bool = False

    @model_validator(mode="after")
    def check_route(self):
        if self.source.chain == self.destination.chain:
            raise ValueError("two distinct chains required")
        if self.source.gateway in self.recipients or any(
            not re.fullmatch(ADDRESS, a) for a in self.recipients
        ):
            raise ValueError("invalid direct recipients")
        return self


def evidence_id(tenant: str, chain: str, tx: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"aether:campaign-erc20:{tenant}:{chain}:{tx.lower()}"))


class Incomplete(Exception):
    """An observation cannot contribute to finalized volume yet."""


def require(ok: bool, reason: str = "disputed") -> None:
    if not ok:
        raise Incomplete(reason)


def quantity(raw: str) -> int:
    require(isinstance(raw, str) and bool(re.fullmatch(r"0x[0-9a-fA-F]{1,64}", raw)))
    return int(raw, 16)


async def receipt(rpc, network: Network, tx: str) -> dict:
    async def read(method, *args):
        response = await rpc.execute(str(network.chain), method, list(args))
        if not isinstance(response, dict) or "result" not in response or response.get("error"):
            raise RuntimeError("RPC evidence unavailable")
        return response["result"]

    require(bool(re.fullmatch(HASH, tx)))
    require(quantity(await read("eth_chainId")) == network.chain)
    row = await read("eth_getTransactionReceipt", tx)
    require(row is not None, "pending")
    require(row["transactionHash"].lower() == tx)
    block = await read("eth_getBlockByNumber", row["blockNumber"], False)
    require(block is not None and block["hash"] == row["blockHash"], "reorged")
    require(quantity(block["number"]) == quantity(row["blockNumber"]))
    require(quantity(row["status"]) == 1, "failed")
    confirmations = quantity(await read("eth_blockNumber")) - quantity(block["number"]) + 1
    require(confirmations >= network.confirmations, "pending")
    sender = row["from"].lower()
    require(bool(re.fullmatch(ADDRESS, sender)))
    for log in row["logs"]:
        require(
            not log.get("removed")
            and log["transactionHash"].lower() == tx
            and log["blockHash"] == block["hash"],
            "reorged",
        )
    return {
        "tx": tx,
        "sender": sender,
        "logs": row["logs"],
        "block_hash": block["hash"],
        "time": datetime.fromtimestamp(quantity(block["timestamp"]), timezone.utc).isoformat(),
        "confirmations": confirmations,
    }


def transfer(leg: dict, network: Network, sender: str) -> tuple[str, int, int]:
    candidates = []
    for log in leg["logs"]:
        topics = log.get("topics") or []
        if (
            log["address"].lower() != network.token
            or len(topics) != 3
            or topics[0].lower() != TRANSFER
            or topics[1].lower() != "0x" + "0" * 24 + sender[2:]
        ):
            continue
        require(bool(re.fullmatch(r"0x0{24}[0-9a-f]{40}", topics[2].lower())))
        require(bool(re.fullmatch(HASH, log["data"].lower())))
        candidates.append(
            ("0x" + topics[2][-40:].lower(), quantity(log["data"]), quantity(log["logIndex"]))
        )
    require(len(candidates) == 1, "ambiguous_transfer" if candidates else "unsupported")
    require(candidates[0][1] > 0, "unsupported")
    return candidates[0]


def bridge_id(leg: dict, network: Network, topic: str, peer: int, units: int) -> tuple[str, str]:
    logs = [
        log
        for log in leg["logs"]
        if log["address"].lower() == network.gateway
        and log.get("topics")
        and log["topics"][0].lower() == topic
    ]
    require(len(logs) == 1)
    log = logs[0]
    require(len(log["topics"]) == 3 and quantity(log["topics"][2]) == peer)
    # Both Gate events index the asset and peer chain. Only Sent carries a nonce.
    payload = {TOPIC_SENT: r"0x[0-9a-fA-F]{192}", TOPIC_CLAIMED: r"0x[0-9a-fA-F]{128}"}
    require(bool(re.fullmatch(payload[topic], log["data"])))
    decoded = DebridgeAdapter().decode_log(log)
    require(decoded is not None and int(decoded["provider_extension"]["amount"]) == units)
    # Both Gate events index the same deBridge asset identifier.
    asset = log["topics"][1].lower()
    require(bool(re.fullmatch(HASH, asset)))
    return decoded["correlation_key"], asset


class ReceiptWorker:
    def __init__(
        self,
        tenant: str,
        route: Route,
        *,
        gateway=RPCGateway.for_tenant,
        messages=None,
        valuations=None,
        observations=None,
    ):
        self.tenant = tenant
        self.route = route
        self.gateway = gateway
        self.messages = messages or InteropMessageRepo()
        self.valuations = valuations or ValuationService()
        self.observations = observations or Web3ObservationRepository()

    async def _leg(self, network, tx):
        rpc = await self.gateway(self.tenant, str(network.chain))
        try:
            return await receipt(rpc, network, tx)
        finally:
            await rpc.close()

    async def _reconcile(self, leg: dict, units: int, evidence: dict) -> None:
        src, dst = self.route.source, self.route.destination
        key, bridge_asset = bridge_id(leg, src, TOPIC_SENT, dst.chain, units)
        evidence.update(message=key, destination_chain=str(dst.chain))
        message = await self.messages.find_one(
            {
                "tenant_id": self.tenant,
                "provider_kind": "debridge",
                "correlation_key": key,
            }
        )
        require(message is not None, "unmatched")
        require(message["tenant_id"] == self.tenant and message["correlation_key"] == key)
        require(message["status"] not in {"failed", "reorged", "disputed"}, "disputed")
        require(message["status"] in {"delivered", "executed", "settled"}, "pending")
        require((message.get("source") or {}).get("transaction_hash", "").lower() == leg["tx"])
        dest_tx = (message.get("destination") or {}).get("transaction_hash")
        require(bool(dest_tx), "unmatched")
        dest = await self._leg(dst, dest_tx.lower())
        recipient, received, index = transfer(dest, dst, dst.gateway)
        require(recipient == leg["sender"] and received + self.route.fee_units == units)
        require(bridge_id(dest, dst, TOPIC_CLAIMED, src.chain, received) == (key, bridge_asset))
        evidence.update(
            bridge_asset=bridge_asset,
            destination_tx=dest["tx"],
            destination_index=index,
            destination_block=dest["block_hash"],
            received_units=str(received),
            fee_units=str(self.route.fee_units),
            goal=self.route.bridge_goal,
        )

    async def refresh(self, tx: str) -> dict:
        tx = tx.lower()
        src = self.route.source
        key = evidence_id(self.tenant, str(src.chain), tx)
        proof = {"tx": tx, "chain": str(src.chain), "asset": self.route.asset_id}
        try:
            leg = await self._leg(src, tx)
            recipient, units, index = transfer(leg, src, leg["sender"])
            amount = Decimal(f"{units}e-{self.route.decimals}")
            proof.update(
                sender=leg["sender"],
                index=index,
                amount=str(amount),
                time=leg["time"],
                block_hash=leg["block_hash"],
                token=src.token,
                confirmations=leg["confirmations"],
            )
            if recipient == src.gateway:
                await self._reconcile(leg, units, proof)
            else:
                require(recipient in self.route.recipients, "unsupported")
                proof["goal"] = self.route.recipients[recipient]
            proof["status"] = "finalized"
        except Incomplete as exc:
            proof["status"] = str(exc)
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            proof["status"] = "malformed"
        except Exception:
            # An RPC outage must not leave an old success in the current report.
            proof["status"] = "unavailable"
        if proof["status"] == "finalized":
            await self._price(proof)
        await self.observations.for_tenant(self.tenant).upsert(
            key,
            {
                "observation_id": key,
                "observation_type": "campaign_erc20_receipt",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "observation": proof,
            },
            self.tenant,
        )
        return proof

    async def _price(self, proof):
        try:
            with localcontext() as ctx:
                ctx.prec = 110
                result = await self.valuations.value_and_persist(
                    tenant_id=self.tenant,
                    reporting_asset_id=DEFAULT_REPORTING_ASSET_ID,
                    native={
                        "amount": proof["amount"],
                        "currency": proof["asset"],
                        "canonical_asset_id": proof["asset"],
                    },
                    effective_at=proof["time"],
                    valuation_basis="transaction_time",
                )
                snapshot = result["snapshot"]
                proof.update(
                    price_status=snapshot["price_status"], valuation_id=result["valuation_id"]
                )
                if (
                    snapshot["price_status"] == "normal"
                    and snapshot["canonical_asset_id"] == proof["asset"]
                    and snapshot["reporting_asset_id"] == DEFAULT_REPORTING_ASSET_ID
                ):
                    amount = Decimal(str(snapshot["reporting_amount"]))
                    if amount.is_finite() and amount > 0:
                        proof["usd"] = str(amount)
        except Exception:
            proof["price_status"] = "unavailable"

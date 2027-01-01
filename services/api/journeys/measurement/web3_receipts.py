"""Read-only chain evidence for the campaign actions a tenant approved.

Called from the measurement job, never from the SDK or the dashboard. A
recheck replaces the whole result, including when a previously final leg
disappears. No client amount, destination, fee or confirmation is trusted.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from graph.interop.providers.debridge import DebridgeAdapter, TOPIC_CLAIMED, TOPIC_SENT
from graph.onchain.rpc_gateway import RPCGateway
from graph.web3.registries import Web3ObservationRepository
from journeys.measurement.web3_actions import (
    ADDRESS, HASH, SOLANA, TRANSFER, Incomplete, Rule, check, quantity, require, solana_leg, tx_key,
)
from repositories.interop_repos import InteropMessageRepo
from value.valuation.service import DEFAULT_REPORTING_ASSET_ID, ValuationService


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


class Policy(BaseModel):
    """Everything one tenant counts as a campaign action. Reviewed by an administrator.

    A transaction counts once: bridge and direct transfer routes are tried first,
    then the rules in the order written.
    """

    model_config = ConfigDict(extra="forbid")
    routes: list[Route] = Field(default_factory=list, max_length=20)
    actions: list[Rule] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def distinct(self):
        if not self.routes and not self.actions:
            raise ValueError("add a route or an action")
        sources = [(r.source.chain, r.source.token) for r in self.routes]
        keys = [rule.key for rule in self.actions]
        if len(set(sources)) != len(sources) or len(set(keys)) != len(keys):
            raise ValueError("two entries would count the same action")
        gateways = {(str(r.source.chain), r.source.gateway) for r in self.routes}
        if any(rule.kind == "transfer" and (rule.chain, rule.contract) in gateways for rule in self.actions):
            raise ValueError("a bridge gateway cannot be a transfer recipient")
        return self

    @property
    def chains(self) -> list[str]:
        return sorted({str(r.source.chain) for r in self.routes} | {rule.chain for rule in self.actions})

    def confirmations(self, chain: str) -> int:
        """The strictest setting for a network applies to every action on it."""
        return max([r.source.confirmations for r in self.routes if str(r.source.chain) == chain]
                   + [rule.confirmations for rule in self.actions if rule.chain == chain])


def evidence_id(tenant: str, chain: str, tx: str) -> str:
    tx = tx if chain == SOLANA else tx.lower()
    return str(uuid5(NAMESPACE_URL, f"aether:campaign-erc20:{tenant}:{chain}:{tx}"))


async def receipt(rpc, chain: int, confirmed: int, tx: str, with_value: bool = False) -> dict:
    async def read(method, *args):
        response = await rpc.execute(str(chain), method, list(args))
        if not isinstance(response, dict) or "result" not in response or response.get("error"):
            raise RuntimeError("RPC evidence unavailable")
        return response["result"]

    require(bool(re.fullmatch(HASH, tx)))
    require(quantity(await read("eth_chainId")) == chain)
    row = await read("eth_getTransactionReceipt", tx)
    require(row is not None, "pending")
    require(row["transactionHash"].lower() == tx)
    block = await read("eth_getBlockByNumber", row["blockNumber"], False)
    require(block is not None and block["hash"] == row["blockHash"], "reorged")
    require(quantity(block["number"]) == quantity(row["blockNumber"]))
    require(quantity(row["status"]) == 1, "failed")
    confirmations = quantity(await read("eth_blockNumber")) - quantity(block["number"]) + 1
    require(confirmations >= confirmed, "pending")
    sender = row["from"].lower()
    require(bool(re.fullmatch(ADDRESS, sender)))
    for log in row["logs"]:
        require(
            not log.get("removed")
            and log["transactionHash"].lower() == tx
            and log["blockHash"] == block["hash"],
            "reorged",
        )
    to, value = str(row.get("to") or "").lower(), 0
    if with_value:
        # A receipt leaves out the network coin that was sent.
        sent = await read("eth_getTransactionByHash", tx)
        require(sent is not None and sent["blockHash"] == block["hash"], "reorged")
        require(sent["hash"].lower() == tx and sent["from"].lower() == sender)
        value = quantity(sent["value"])
    return {
        "tx": tx,
        "sender": sender,
        "to": to,
        "value": value,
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


#: Reasons that only rule out one entry of the policy, not the transaction.
_NEXT = frozenset({"unsupported", "ambiguous_transfer"})


_SETTLED = timedelta(hours=1)


def _amount(units: int, decimals: int) -> str:
    return str(Decimal(f"{units}e-{decimals}")) if units else "0"


class ReceiptWorker:
    def __init__(
        self,
        tenant: str,
        policy: Policy | Route,
        *,
        gateway=RPCGateway.for_tenant,
        messages=None,
        valuations=None,
        observations=None,
    ):
        self.tenant = tenant
        self.policy = Policy(routes=[policy]) if isinstance(policy, Route) else policy
        # Evidence belongs to these exact rules, also when a policy is deleted and made again.
        rules = json.dumps(self.policy.model_dump(mode="json"), sort_keys=True)
        self.rules = hashlib.sha256(rules.encode()).hexdigest()
        self.gateway = gateway
        self.messages = messages or InteropMessageRepo()
        self.valuations = valuations or ValuationService()
        self.observations = observations or Web3ObservationRepository()

    async def _leg(self, chain: str, confirmed: int, tx: str, with_value: bool = False, mints: bool = False) -> dict:
        rpc = await self.gateway(self.tenant, chain)
        try:
            if chain == SOLANA:
                return await solana_leg(rpc, tx, mints)
            return await receipt(rpc, int(chain), confirmed, tx, with_value)
        finally:
            await rpc.close()

    async def _match(self, chain: str, leg: dict, evidence: dict) -> None:
        """Fill in the first approved action this transaction shows."""
        reason = "unsupported"
        for route in self.policy.routes:
            src = route.source
            if str(src.chain) != chain:
                continue
            try:
                recipient, units, index = transfer(leg, src, leg["sender"])
                require(recipient == src.gateway or recipient in route.recipients, "unsupported")
            except Incomplete as exc:
                if str(exc) not in _NEXT:
                    raise
                reason = str(exc) if str(exc) != "unsupported" else reason
                continue
            evidence.update(kind="transfer", asset=route.asset_id, token=src.token, index=index,
                            contract=recipient, amount=_amount(units, route.decimals))
            if recipient == src.gateway:
                evidence["kind"] = "bridge"
                await self._reconcile(route, leg, units, evidence)
            else:
                evidence["goal"] = route.recipients[recipient]
            return
        for rule in self.policy.actions:
            if rule.chain != chain:
                continue
            try:
                found = check(rule, leg)
            except Incomplete as exc:
                if str(exc) not in _NEXT:
                    raise
                reason = str(exc) if str(exc) != "unsupported" else reason
                continue
            evidence.update(found, kind=rule.kind, asset=rule.asset.asset_id, token=rule.asset.token or "native",
                            contract=rule.contract, goal=rule.goal,
                            amount=_amount(found["units"], rule.asset.decimals), units=str(found["units"]))
            return
        raise Incomplete(reason)

    async def _reconcile(self, route: Route, leg: dict, units: int, evidence: dict) -> None:
        src, dst = route.source, route.destination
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
        dest = await self._leg(str(dst.chain), dst.confirmations, dest_tx.lower())
        recipient, received, index = transfer(dest, dst, dst.gateway)
        require(recipient == leg["sender"] and received + route.fee_units == units)
        require(bridge_id(dest, dst, TOPIC_CLAIMED, src.chain, received) == (key, bridge_asset))
        evidence.update(
            bridge_asset=bridge_asset,
            destination_tx=dest["tx"],
            destination_index=index,
            destination_block=dest["block_hash"],
            received_units=str(received),
            fee_units=str(route.fee_units),
            goal=route.bridge_goal,
        )

    async def settled(self, found: dict[tuple[str, str], datetime]
                      ) -> tuple[set[tuple[str, str]], dict[tuple[str, str], str]]:
        """Transactions this policy already decided at least an hour after they were reported, and when each was read.

        A fork that late is not expected. One without a price is read again in case a quote arrives.
        """
        ids = {evidence_id(self.tenant, chain, tx): (chain, tx) for chain, tx in found}
        done, read = set(), {}
        for row in await self.observations.for_tenant(self.tenant).find_by_ids(ids):
            proof, chain_tx = row.get("observation") or {}, ids.get(row.get("observation_id"))
            if chain_tx:
                read[chain_tx] = row["observed_at"]
            if (chain_tx and proof.get("policy") == self.rules
                    and (proof["status"] in {"failed", "unsupported"} or "usd" in proof)
                    and datetime.fromisoformat(row["observed_at"]) - found[chain_tx] >= _SETTLED):
                done.add(chain_tx)
        return done, read

    async def retire(self, left: set[tuple[str, str]]) -> int:
        """Stop counting actions on networks the policy no longer names. Returns how many."""
        repository, count = self.observations.for_tenant(self.tenant), 0
        for row in await repository.find_by_ids([evidence_id(self.tenant, chain, tx) for chain, tx in left]):
            proof = row.get("observation") or {}
            if proof.get("status") == "finalized":
                kept = {name: proof[name] for name in ("tx", "chain", "sender", "time") if name in proof}
                await repository.upsert(row["observation_id"], {
                    **row, "observed_at": datetime.now(timezone.utc).isoformat(),
                    "observation": {**kept, "policy": self.rules, "status": "unsupported"}}, self.tenant)
                count += 1
        return count

    async def refresh(self, tx: str, chain: str | None = None) -> dict:
        chain = chain or self.policy.chains[0]
        tx = tx_key(tx, chain) or tx
        key = evidence_id(self.tenant, chain, tx)
        proof = {"tx": tx, "chain": chain, "policy": self.rules}
        try:
            native = any(rule.chain == chain and rule.asset.token is None for rule in self.policy.actions)
            mints = any(rule.chain == chain and rule.kind == "mint" for rule in self.policy.actions)
            leg = await self._leg(chain, self.policy.confirmations(chain), tx, native, mints)
            proof.update(sender=leg["sender"], time=leg["time"], block_hash=leg["block_hash"],
                         confirmations=leg["confirmations"])
            await self._match(chain, leg, proof)
            proof["status"] = "finalized"
        except Incomplete as exc:
            proof["status"] = str(exc)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError):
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
        if not Decimal(proof["amount"]):
            # A free mint costs nothing, so it needs no quote.
            proof.update(usd="0", price_status="not_applicable")
            return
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

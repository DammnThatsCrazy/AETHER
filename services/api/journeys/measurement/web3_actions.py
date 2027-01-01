"""Verify one on-chain campaign action against a reviewed rule: a transfer, swap, mint or stake.

Every number comes from the chain. The rule says which contract counts, what the
wallet pays with and whether the action is a conversion. A transaction that does
not clearly match stays ``unsupported``; nothing is estimated from the client.
"""

from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SOLANA = "solana:mainnet"
_GENESIS = "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d"
_SOLANA_NAMES = frozenset({"solana", "solana-mainnet", "mainnet-beta", "solana:mainnet", "solana:mainnet-beta",
                           "solana:" + _GENESIS[:32].lower()})
ADDRESS = r"^0x[0-9a-f]{40}$"
HASH = r"^0x[0-9a-f]{64}$"
BASE58 = r"^[1-9A-HJ-NP-Za-km-z]{32,44}$"
SIGNATURE = r"^[1-9A-HJ-NP-Za-km-z]{64,88}$"

TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
_SINGLE = "0xc3d58168c5ae7397731d063d5bbf3d657854427343f4c083240f7aacaa2d0f62"  # ERC-1155 TransferSingle
_BATCH = "0x4a39dc06d4c0dbc64b70af90fd698a233a518aa5d07e595d983b8c0526c8f7fb"  # ERC-1155 TransferBatch
_UNWRAPPED = "0x7fcf532c15f0a6db0bd6d0e038bea71d30d808c7d98cb3bf7268a95bf5081b65"  # Withdrawal(address,uint256)
_ZERO = "0x" + "0" * 40
NATIVE_DECIMALS = {SOLANA: 9}


class Incomplete(Exception):
    """An observation cannot contribute to finalized volume yet."""


def require(ok: bool, reason: str = "disputed") -> None:
    if not ok:
        raise Incomplete(reason)


def quantity(raw: str) -> int:
    require(isinstance(raw, str) and bool(re.fullmatch(r"0x[0-9a-fA-F]{1,64}", raw)))
    return int(raw, 16)


def is_solana(chain: Any) -> bool:
    return str(chain or "").strip().lower() in _SOLANA_NAMES


def wallet_key(value: Any) -> str:
    """One spelling per wallet, or nothing. Solana addresses are case-sensitive and EVM ones are not."""
    text = str(value or "").strip()
    if re.fullmatch(ADDRESS, text.lower()):
        return text.lower()
    return text if re.fullmatch(BASE58, text) else ""


def tx_key(value: Any, chain: str | None) -> str:
    text = str(value or "").strip()
    text = text if chain == SOLANA else text.lower()
    return text if re.fullmatch(SIGNATURE if chain == SOLANA else HASH, text) else ""


class Asset(BaseModel):
    """What the wallet pays with. Leave ``token`` out for the network's own coin."""

    model_config = ConfigDict(extra="forbid", strict=True)
    token: str | None = None
    asset_id: str = Field(min_length=1, max_length=128)
    decimals: int = Field(ge=0, le=36)


class Rule(BaseModel):
    """One approved kind of action.

    ``contract`` is the recipient of a transfer, the router or program of a swap,
    the collection of a mint, or the staking contract. On Solana a mint or stake
    may name any account its instructions use, such as a collection or validator.
    """

    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["transfer", "swap", "mint", "stake"]
    chain: str = Field(pattern=r"^([1-9][0-9]{0,18}|solana:mainnet)$")
    contract: str
    asset: Asset
    goal: bool = False
    confirmations: int = Field(12, ge=1, le=10_000)

    @model_validator(mode="after")
    def addresses(self):
        pattern = BASE58 if self.chain == SOLANA else ADDRESS
        if not re.fullmatch(pattern, self.contract) or (
                self.asset.token is not None and not re.fullmatch(pattern, self.asset.token)):
            raise ValueError("use this network's address format, lowercase for EVM")
        if self.asset.token is None and self.asset.decimals != NATIVE_DECIMALS.get(self.chain, 18):
            raise ValueError("a network coin has fixed decimals")
        return self

    @property
    def key(self) -> tuple:
        return self.kind, self.chain, self.contract, self.asset.token


# ── EVM ──────────────────────────────────────────────────────────────────────

def _topic(address: str) -> str:
    return "0x" + "0" * 24 + address[2:]


def _moves(leg: dict, sender: str) -> dict[str, list[tuple[int, int, str]]]:
    """Fungible movements of the sender by token: (signed units, log index, other party)."""
    moves: dict[str, list[tuple[int, int, str]]] = {}
    me = _topic(sender)
    for log in leg["logs"]:
        topics = [t.lower() for t in log.get("topics") or []]
        if len(topics) != 3 or topics[0] != TRANSFER or me not in topics[1:]:
            continue
        require(bool(re.fullmatch(HASH, log["data"].lower())))
        units = quantity(log["data"])
        signed = units * ((topics[2] == me) - (topics[1] == me))
        other = topics[2] if topics[1] == me else topics[1]
        moves.setdefault(log["address"].lower(), []).append(
            (signed, quantity(log["logIndex"]), "0x" + other[-40:]))
    return moves


def _paid(rule: Rule, leg: dict, moves: dict) -> tuple[int, int | None]:
    """Units of the rule's asset that left the wallet, net of any refund, and the first log that shows it."""
    if rule.asset.token is None:
        return leg["value"], None
    own = moves.get(rule.asset.token, [])
    spent = -sum(units for units, _, _ in own)
    return max(0, spent), min((index for units, index, _ in own if units < 0), default=None)


def _minted(leg: dict, collection: str, sender: str) -> int:
    """How many tokens of the collection were created for the sender."""
    count, zero, me = 0, _topic(_ZERO), _topic(sender)
    for log in leg["logs"]:
        topics = [t.lower() for t in log.get("topics") or []]
        if log["address"].lower() != collection or len(topics) != 4:
            continue
        if topics[0] == TRANSFER and topics[1] == zero and topics[2] == me:
            count += 1
        elif topics[0] in (_SINGLE, _BATCH) and topics[2] == zero and topics[3] == me:
            data = log["data"][2:]
            words = [int(data[i:i + 64], 16) for i in range(0, len(data), 64)]
            if topics[0] == _SINGLE:
                require(len(words) == 2)
                count += words[1]
            else:
                # Two dynamic arrays: IDs, then values. Each starts with its length.
                require(len(words) > 2 and words[1] % 32 == 0)
                at = words[1] // 32
                require(at < len(words) and len(words) >= at + 1 + words[at])
                count += sum(words[at + 1:at + 1 + words[at]])
    return count


def check_evm(rule: Rule, leg: dict) -> dict:
    sender, moves = leg["sender"], _moves(leg, leg["sender"])
    if rule.kind == "transfer":
        if rule.asset.token is None:
            require(leg["to"] == rule.contract and leg["value"] > 0, "unsupported")
            return {"units": leg["value"], "index": None}
        sent = [(-units, index) for units, index, other in moves.get(rule.asset.token, [])
                if units < 0 and other == rule.contract]
        require(bool(sent), "unsupported")
        require(len(sent) == 1, "ambiguous_transfer")
        return {"units": sent[0][0], "index": sent[0][1]}
    units, index = _paid(rule, leg, moves)
    if rule.kind == "mint":
        count = _minted(leg, rule.contract, sender)
        require(count > 0, "unsupported")
        return {"units": units, "index": index, "quantity": str(count)}  # A free mint pays nothing.
    require(leg["to"] == rule.contract and units > 0, "unsupported")
    found: dict[str, Any] = {"units": units, "index": index}
    received = {token: total for token, rows in moves.items()
                if token != rule.asset.token and (total := sum(u for u, _, _ in rows)) > 0}
    if rule.kind == "swap":
        # A router that pays out the network's own coin unwraps it first. No transfer log names the wallet then.
        unwrapped = [quantity(log["data"]) for log in leg["logs"]
                     if (log.get("topics") or [""])[0].lower() == _UNWRAPPED
                     and log["topics"][1:] and log["topics"][1].lower() == _topic(rule.contract)]
        if not received and rule.asset.token is not None and len(unwrapped) == 1:
            received = {"native": unwrapped[0]}
        require(bool(received), "unsupported")
        require(len(received) == 1, "ambiguous_transfer")
    if len(received) == 1:
        [(token, total)] = received.items()
        found.update(received_token=token, received_units=str(total))
    return found


# ── Solana ───────────────────────────────────────────────────────────────────

_METADATA = "metaqbxxUerdq28cj1RbAWkYQm3ybzjb6a8bt518x1s"  # Metaplex Token Metadata
_DIGITS = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _key_bytes(address: str) -> bytes:
    number = 0
    for character in address:
        number = number * 58 + _DIGITS.index(character)
    return number.to_bytes(32, "big")


def _metadata_account(mint: str, keys: list[str]) -> str | None:
    """The account of this transaction that holds the token's metadata. Its address is derived from the mint."""
    known, program = {_key_bytes(key): key for key in keys}, _key_bytes(_METADATA)
    for bump in range(255, -1, -1):
        seeds = b"metadata" + program + _key_bytes(mint) + bytes([bump]) + program + b"ProgramDerivedAddress"
        if found := known.get(hashlib.sha256(seeds).digest()):
            return found
    return None


def verified_collection(account: dict | None, mint: str) -> bytes | None:
    """The collection that a token's metadata proves. Anybody can claim one, so only a verified one counts."""
    if not account or account["owner"] != _METADATA:
        return None
    data = base64.b64decode(account["data"][0])
    require(data[0] == 4 and data[33:65] == _key_bytes(mint))  # MetadataV1 of this token
    at = 65
    for _ in range(3):  # name, symbol and address of the description
        at += 4 + int.from_bytes(data[at:at + 4], "little")
    at += 2  # seller fee
    at += 1 + (4 + 34 * int.from_bytes(data[at + 1:at + 5], "little") if data[at:at + 1] == b"\1" else 0)  # creators
    at += 2  # primary sale, mutable
    for _ in range(2):  # edition nonce, token standard
        at += 1 + (data[at:at + 1] == b"\1")
    # Older tokens end here, cut short or padded with zeros.
    return data[at + 2:at + 34] if data[at:at + 2] == b"\1\1" else None


async def solana_leg(rpc, signature: str, mints: bool = False) -> dict:
    """One finalized transaction. The fee payer is the wallet that acted."""
    async def read(method, *args):
        response = await rpc.execute(SOLANA, method, list(args), vm_type="solana")
        if not isinstance(response, dict) or "result" not in response or response.get("error"):
            raise RuntimeError("RPC evidence unavailable")
        return response["result"]

    require(bool(re.fullmatch(SIGNATURE, signature)))
    require(await read("sol_getGenesisHash") == _GENESIS)
    tx = await read("sol_getTransaction", signature, {
        "encoding": "jsonParsed", "commitment": "finalized", "maxSupportedTransactionVersion": 0})
    require(tx is not None, "pending")
    meta, message = tx["meta"], tx["transaction"]["message"]
    require(tx["transaction"]["signatures"][0] == signature)
    require(meta["err"] is None, "failed")
    keys = [a["pubkey"] for a in message["accountKeys"]]
    require(bool(message["accountKeys"][0]["signer"]) and type(tx["blockTime"]) is int)

    inner = [i for group in meta.get("innerInstructions") or [] for i in group["instructions"]]
    steps = [*message["instructions"], *inner]
    programs: dict[str, set[str]] = {}
    for step in message["instructions"]:
        programs.setdefault(step["programId"], set()).update(step.get("accounts") or ())
    stakes = [(info["stakeAccount"], info["voteAccount"], info["stakeAuthority"]) for step in steps
              if step.get("program") == "stake" and isinstance(step.get("parsed"), dict)
              and step["parsed"].get("type") == "delegate" and (info := step["parsed"]["info"])]
    # Who holds each token account of this transaction.
    accounts = {keys[row["accountIndex"]]: (row.get("owner"), row["mint"])
                for side in ("preTokenBalances", "postTokenBalances") for row in meta.get(side) or []
                if "accountIndex" in row}
    # Payer, payee, token, units and, for a payment outside any program, the account it went to.
    transfers: list[tuple[str | None, str | None, str | None, int, str | None]] = []
    for at, step in enumerate(steps):
        parsed = step.get("parsed")
        if not isinstance(parsed, dict) or not str(parsed.get("type")).startswith("transfer"):
            continue
        info = parsed.get("info") or {}
        if "source" not in info or "destination" not in info:
            continue
        target = info["destination"] if at < len(message["instructions"]) else None
        if step.get("program") == "system":
            transfers.append((info["source"], info["destination"], None, int(info["lamports"]), target))
        elif step.get("program") in {"spl-token", "spl-token-2022"}:
            payer, mint = accounts.get(info["source"], (None, None))
            payee, paid = accounts.get(info["destination"], (None, None))
            if mint is not None and mint == paid:
                units = info["amount"] if "amount" in info else info["tokenAmount"]["amount"]
                transfers.append((payer, payee, mint, int(units), target))

    def holdings(side) -> dict[tuple[str, str], int]:
        totals: dict[tuple[str, str], int] = {}
        for row in meta.get(side) or []:
            key = (row.get("owner") or "", row["mint"])
            totals[key] = totals.get(key, 0) + int(row["uiTokenAmount"]["amount"])
        return totals

    before, after = holdings("preTokenBalances"), holdings("postTokenBalances")
    lamports = {key: post - pre for key, pre, post in zip(keys, meta["preBalances"], meta["postBalances"])}
    lamports[keys[0]] += meta["fee"]  # The network fee is not part of the action.
    # Tokens that cannot be split and that nobody held before this transaction.
    created = {row["mint"] for row in meta.get("postTokenBalances") or []
               if row["uiTokenAmount"]["decimals"] == 0} - {mint for _, mint in before}
    collections = {}
    for mint in sorted(created) if mints else ():
        if after.get((keys[0], mint), 0) > 0 and (described := _metadata_account(mint, keys)):
            account = (await read("sol_getAccountInfo", described, {
                "encoding": "base64", "commitment": "finalized"}))["value"]
            if found := verified_collection(account, mint):
                collections[mint] = found
    return {
        "tx": signature, "sender": keys[0], "lamports": lamports,
        "transfers": transfers,
        # What each program was given when the transaction called it.
        "programs": programs, "stakes": stakes,
        "tokens": {key: after.get(key, 0) - before.get(key, 0) for key in before.keys() | after.keys()},
        "decimals": {row["mint"]: row["uiTokenAmount"]["decimals"]
                     for side in ("preTokenBalances", "postTokenBalances") for row in meta.get(side) or []},
        "collections": collections,
        "block_hash": str(tx["slot"]), "confirmations": 1,
        "time": datetime.fromtimestamp(tx["blockTime"], timezone.utc).isoformat(),
    }


def check_solana(rule: Rule, leg: dict) -> dict:
    sender, token = leg["sender"], rule.asset.token
    if token is not None and token in leg["decimals"]:
        require(leg["decimals"][token] == rule.asset.decimals)
    spent = -(leg["lamports"][sender] if token is None else leg["tokens"].get((sender, token), 0))
    if rule.kind == "transfer":
        got = leg["lamports"].get(rule.contract, 0) if token is None else leg["tokens"].get((rule.contract, token), 0)
        # Others can pay in the same transaction, so the wallet's own transfer has to be there.
        sent = [units for payer, payee, moved, units, _ in leg["transfers"]
                if (payer, payee, moved) == (sender, rule.contract, token) and units > 0]
        require(bool(sent) and got > 0, "unsupported")
        require(len(sent) == 1, "ambiguous_transfer")
        # A token can keep part of a transfer as its fee, so the recipient may gain less.
        return {"units": min(sent[0], got), "index": None}
    received = {mint: units for (owner, mint), units in leg["tokens"].items()
                if owner == sender and mint != token and units > 0}
    if rule.kind == "mint":
        count = sum(units for mint, units in received.items() if leg["collections"].get(mint) == _key_bytes(rule.contract))
        require(count > 0, "unsupported")
        return {"units": max(0, spent), "index": None, "quantity": str(count)}
    if rule.kind == "stake" and token is None and rule.contract not in leg["programs"]:
        # A validator. What counts is what reached the stake accounts that the wallet delegated to it.
        staked = sum(leg["lamports"][account] for account in {
            account for account, validator, owner in leg["stakes"] if (validator, owner) == (rule.contract, sender)})
        require(staked > 0 and spent > 0, "unsupported")
        return {"units": min(staked, spent), "index": None}
    require(rule.contract in leg["programs"], "unsupported")
    # A payment beside the program, such as a tip or a gift, is not part of the action.
    spent -= sum(units for payer, payee, moved, units, target in leg["transfers"]
                 if target and payer == sender != payee and moved == token
                 and target not in leg["programs"][rule.contract])
    require(spent > 0, "unsupported")
    found: dict[str, Any] = {"units": spent, "index": None}
    if rule.kind == "swap":
        gained = leg["lamports"][sender]
        if not received and token is not None and gained > 0:
            received = {"native": gained}
        require(bool(received), "unsupported")
        require(len(received) == 1, "ambiguous_transfer")
    if len(received) == 1:
        [(mint, units)] = received.items()
        found.update(received_token=mint, received_units=str(units))
    return found


def check(rule: Rule, leg: dict) -> dict:
    return check_solana(rule, leg) if rule.chain == SOLANA else check_evm(rule, leg)

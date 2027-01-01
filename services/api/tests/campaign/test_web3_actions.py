"""Swaps, mints, stakes, native transfers and Solana. Provider responses are in-process fixtures."""

import base64
import copy
import hashlib
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from graph.onchain.rpc_gateway import RPCGateway
from journeys.measurement.refresh_web3 import refresh_window
from journeys.measurement.repositories import activity_repo, touchpoint_repo
from journeys.measurement import web3_actions
from journeys.measurement.web3_actions import SOLANA, TRANSFER, _GENESIS, _SINGLE, _UNWRAPPED
from journeys.measurement.web3_campaign import campaign_wallets, wallet_history
from journeys.measurement.web3_receipts import Policy, ReceiptWorker

from .test_web3_campaign import BLOCK, END, NOW, OTHER, ROUTE, START, TARGET, TOKEN, TX, WALLET, click, event, word
from .test_web3_campaign import stores  # noqa: F401 - autouse isolation

ZERO = "0x" + "0" * 40
ROUTER = "0x" + "9" * 40
SOL_WALLET = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"
SOL_PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
SOL_USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SOL_OTHER = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
SOL_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
TOKEN_ACCOUNTS = [SOL_WALLET, SOL_OTHER]
SIGNATURE = "5VERv8NMvzbJMEkV8xnrLkEaWRtSz9CosKDYjCJjBRnbJLgp8uirBgmQpjKhoR4tjF3ZpRzrFmBV6UjKdiSZkQUW"


def rule(kind="swap", chain="1", contract=ROUTER, token=TOKEN, decimals=6, **extra):
    asset = {"asset_id": "asset", "decimals": decimals, **({"token": token} if token else {})}
    return {"kind": kind, "chain": chain, "contract": contract, "asset": asset, **extra}


def move(source, target, units, token=TOKEN, index=1):
    return {"address": token, "topics": [TRANSFER, word(source), word(target)], "data": word(hex(units)),
            "logIndex": hex(index), "transactionHash": TX, "blockHash": BLOCK}


class EVM:
    def __init__(self, logs=(), to=ROUTER, value=0):
        self.logs, self.to, self.value, self.calls = list(logs), to, value, []

    async def execute(self, chain, method, params, vm_type="evm"):
        self.calls.append(method)
        return {"result": {
            "eth_chainId": "0x1",
            "eth_getTransactionReceipt": {
                "transactionHash": TX, "blockNumber": "0x10", "blockHash": BLOCK, "from": WALLET, "to": self.to,
                "status": "0x1", "logs": self.logs},
            "eth_getTransactionByHash": {
                "hash": TX, "blockHash": BLOCK, "from": WALLET, "value": hex(self.value)},
            "eth_blockNumber": "0x40",
            "eth_getBlockByNumber": {"hash": BLOCK, "number": "0x10", "timestamp": hex(int(NOW.timestamp()))},
        }[method]}

    async def close(self):
        pass


def b58(value):
    number, text = int.from_bytes(value, "big"), ""
    while number:
        number, digit = divmod(number, 58)
        text = web3_actions._DIGITS[digit] + text
    return text


def account(owner):
    """The token account of an owner."""
    return b58(hashlib.sha256(owner.encode()).digest())


def sends(source, target, units, token=True):
    """One parsed transfer, as the node describes it."""
    info = ({"source": account(source), "destination": account(target), "amount": str(units)} if token
            else {"source": source, "destination": target, "lamports": units})
    return {"program": "spl-token" if token else "system", "programId": SOL_PROGRAM,
            "parsed": {"type": "transfer", "info": info}}


class Solana:
    """USDC for another token through an approved program."""

    def __init__(self, before=None, after=None, lamports=(10_000_000, 9_995_000), error=None, **message):
        def side(rows):
            return [{"accountIndex": TOKEN_ACCOUNTS.index(owner) + 2, "owner": owner, "mint": mint,
                     "uiTokenAmount": {"amount": str(units), "decimals": decimals}}
                    for owner, mint, units, decimals in rows]
        self.tx = {
            "slot": 7, "blockTime": int(NOW.timestamp()),
            "meta": {"err": error, "fee": 5_000, "preBalances": [lamports[0], 0, 0, 0], "postBalances": [lamports[1], 0, 0, 0],
                     "preTokenBalances": side(before or []), "postTokenBalances": side(after or []),
                     "innerInstructions": []},
            "transaction": {"signatures": [SIGNATURE], "message": {
                "accountKeys": [{"pubkey": SOL_WALLET, "signer": True}, {"pubkey": SOL_PROGRAM, "signer": False},
                                *({"pubkey": account(owner), "signer": False} for owner in TOKEN_ACCOUNTS)],
                "instructions": [{"programId": SOL_PROGRAM, "accounts": [SOL_WALLET], "data": ""}], **message}},
        }
        self.genesis, self.metadata = _GENESIS, {}

    def describe(self, mint, collection, verified=1, owner=web3_actions._METADATA):
        """Give a token the metadata account that names its collection."""
        raw, program = web3_actions._key_bytes, web3_actions._key_bytes(web3_actions._METADATA)
        address = b58(hashlib.sha256(b"metadata" + program + raw(mint) + b"\xfe" + program
                                     + b"ProgramDerivedAddress").digest())
        text = b"".join(len(t).to_bytes(4, "little") + t for t in (b"Name", b"N", b"https://x.test/1"))
        creators = b"\1" + (1).to_bytes(4, "little") + raw(SOL_WALLET) + b"\1\x64"
        data = (b"\4" + raw(SOL_OTHER) + raw(mint) + text + b"\0\0" + creators + b"\0\1" + b"\1\xff" + b"\1\0"
                + (b"\1" + bytes([verified]) + raw(collection) if collection else b""))
        self.metadata[address] = {"owner": owner, "data": [base64.b64encode(data).decode(), "base64"]}
        self.tx["transaction"]["message"]["accountKeys"].append({"pubkey": address, "signer": False})
        for side in ("preBalances", "postBalances"):
            self.tx["meta"][side].append(0)
        return self

    async def execute(self, chain, method, params, vm_type="evm"):
        assert chain == SOLANA and vm_type == "solana"
        if method == "sol_getAccountInfo":
            return {"result": {"value": self.metadata[params[0]]}}
        return {"result": self.genesis if method == "sol_getGenesisHash" else self.tx}

    async def close(self):
        pass


class Unpriced:
    async def value_and_persist(self, **_):
        raise RuntimeError("no quote")


def worker(client, *rules, routes=()):
    async def gateway(_tenant, _chain):
        return client
    return ReceiptWorker("tenant", Policy(routes=list(routes), actions=list(rules)), gateway=gateway,
                         valuations=Unpriced())


async def outcome(client, *rules, chain="1", tx=TX, routes=()):
    return await worker(client, *rules, routes=routes).refresh(tx, chain)


SOLD, BOUGHT = move(WALLET, TARGET, 5_000_000), move(TARGET, WALLET, 7, OTHER, 2)


@pytest.mark.asyncio
async def test_swap_counts_what_the_wallet_paid_and_needs_something_back():
    done = await outcome(EVM([SOLD, BOUGHT]), rule(goal=True))
    assert (done["status"], done["kind"], done["amount"], done["goal"]) == ("finalized", "swap", "5.000000", True)
    assert (done["received_token"], done["received_units"]) == (OTHER, "7")
    # A refund of the same token lowers what was paid.
    refund = await outcome(EVM([SOLD, BOUGHT, move(TARGET, WALLET, 1_000_000, index=3)]), rule())
    assert refund["amount"] == "4.000000"
    assert (await outcome(EVM([SOLD]), rule()))["status"] == "unsupported"
    assert (await outcome(EVM([SOLD, BOUGHT], to=GATEWAY), rule()))["status"] == "unsupported"
    third = move(TARGET, WALLET, 9, "0x" + "8" * 40, 4)
    assert (await outcome(EVM([SOLD, BOUGHT, third]), rule()))["status"] == "ambiguous_transfer"


GATEWAY = "0x" + "7" * 40


@pytest.mark.asyncio
async def test_swaps_into_and_out_of_the_network_coin():
    bought = await outcome(EVM([BOUGHT], value=10**18), rule(token=None, decimals=18))
    assert (bought["amount"], bought["token"], bought["received_token"]) == ("1.000000000000000000", "native", OTHER)
    unwrapped = {**SOLD, "topics": [_UNWRAPPED, word(ROUTER)], "data": word(hex(10**17)), "address": "0x" + "6" * 40}
    sold = await outcome(EVM([SOLD, unwrapped]), rule())
    assert (sold["amount"], sold["received_token"], sold["received_units"]) == ("5.000000", "native", str(10**17))
    # Another contract unwrapping its own coin says nothing about this wallet.
    unwrapped = {**unwrapped, "topics": [_UNWRAPPED, word(TARGET)]}
    assert (await outcome(EVM([SOLD, unwrapped]), rule()))["status"] == "unsupported"


@pytest.mark.asyncio
async def test_native_transfer_needs_the_approved_recipient_and_the_transaction_value():
    native = rule("transfer", contract=OTHER, token=None, decimals=18)
    paid = await outcome(EVM(to=OTHER, value=5 * 10**17), native)
    assert (paid["status"], paid["kind"], paid["amount"]) == ("finalized", "transfer", "0.500000000000000000")
    assert (await outcome(EVM(to=OTHER), native))["status"] == "unsupported"
    assert (await outcome(EVM(to=TARGET, value=1), native))["status"] == "unsupported"
    # Token-only policies never ask for the extra read.
    client = EVM([SOLD, BOUGHT])
    await outcome(client, rule())
    assert "eth_getTransactionByHash" not in client.calls


@pytest.mark.asyncio
async def test_mints_count_new_tokens_and_a_free_one_costs_nothing():
    def nft(source, target=WALLET, index=1):
        return {**move(source, target, 0, ROUTER, index),
                "topics": [TRANSFER, word(source), word(target), word("0x05")], "data": "0x"}
    mint = rule("mint", token=None, decimals=18, goal=True)
    free = await outcome(EVM([nft(ZERO), nft(ZERO, index=2)]), mint)
    assert (free["status"], free["quantity"], free["amount"], free["usd"]) == ("finalized", "2", "0", "0")
    # Buying one from its owner is not a mint, and neither is a mint for somebody else.
    assert (await outcome(EVM([nft(TARGET)]), mint))["status"] == "unsupported"
    assert (await outcome(EVM([nft(ZERO, TARGET)]), mint))["status"] == "unsupported"
    batch = {**nft(ZERO), "topics": [_SINGLE, word(ROUTER), word(ZERO), word(WALLET)],
             "data": "0x" + f"{5:064x}{3:064x}"}
    several = await outcome(EVM([batch], value=10**16), mint)
    assert (several["quantity"], several["amount"]) == ("3", "0.010000000000000000")


@pytest.mark.asyncio
async def test_stake_and_the_order_of_the_policy():
    staked = await outcome(EVM([move(WALLET, ROUTER, 2_000_000), move(ZERO, WALLET, 2, OTHER, 2)]), rule("stake"))
    assert (staked["kind"], staked["amount"], staked["received_token"]) == ("stake", "2.000000", OTHER)
    assert (await outcome(EVM([]), rule("stake")))["status"] == "unsupported"
    # A swap that splits one token over two pools cannot be a direct transfer, but stays a swap.
    split = [SOLD, move(WALLET, OTHER, 1_000_000, index=3), BOUGHT]
    assert (await outcome(EVM(split), rule(), routes=[ROUTE]))["kind"] == "swap"
    assert (await outcome(EVM(split), routes=[ROUTE]))["status"] == "ambiguous_transfer"


def test_policy_refuses_entries_that_overlap_or_use_the_wrong_address_format():
    for actions, routes in (
        ([], []), ([rule(), rule(goal=True)], []), ([], [ROUTE, ROUTE]),
        ([rule("transfer", contract=ROUTE.source.gateway)], [ROUTE]),
        ([rule(chain=SOLANA)], []), ([rule(contract=ROUTER.replace("9", "A"))], []),
        ([rule(token=None, decimals=6)], []), ([rule(chain="solana")], []), ([{**rule(), "calldata": "0x"}], []),
    ):
        with pytest.raises(ValidationError):
            Policy(actions=actions, routes=routes)
    policy = Policy(routes=[ROUTE], actions=[rule(confirmations=40), rule("mint", chain="10")])
    assert policy.chains == ["1", "10"] and policy.confirmations("1") == 40
    assert Policy.model_validate_json(policy.model_dump_json()) == policy


SOLANA_SWAP = rule(chain=SOLANA, contract=SOL_PROGRAM, token=SOL_USDC)
HELD = [(SOL_WALLET, SOL_USDC, 9_000_000, 6)]
SWAPPED = [(SOL_WALLET, SOL_USDC, 4_000_000, 6), (SOL_WALLET, SOL_MINT, 11, 5)]


@pytest.mark.asyncio
async def test_solana_swap_mint_stake_and_transfer():
    async def read(client, chosen):
        return await outcome(client, chosen, chain=SOLANA, tx=SIGNATURE)

    swap = await read(Solana(HELD, SWAPPED), SOLANA_SWAP)
    assert (swap["status"], swap["amount"], swap["received_token"]) == ("finalized", "5.000000", SOL_MINT)
    assert swap["tx"] == SIGNATURE and swap["sender"] == SOL_WALLET
    # The network fee is not part of the payment.
    coin = rule(chain=SOLANA, contract=SOL_PROGRAM, token=None, decimals=9)
    bought = await read(Solana([], [(SOL_WALLET, SOL_MINT, 11, 5)], (2_000_005_000, 1_000_000_000)), coin)
    assert bought["amount"] == "1.000000000"
    stake = await read(Solana([], [], (2_000_005_000, 1_000_000_000)), {**coin, "kind": "stake"})
    assert (stake["kind"], stake["amount"]) == ("stake", "1.000000000")
    minted = {**coin, "kind": "mint"}
    def made(*described, before=()):
        return Solana(list(before), [(SOL_WALLET, SOL_MINT, 1, 0)]).describe(SOL_MINT, *described)

    assert (await read(made(SOL_PROGRAM), minted))["quantity"] == "1"
    # Naming the collection somewhere in the transaction proves nothing about the token.
    assert (await read(Solana([], [(SOL_WALLET, SOL_MINT, 1, 0)]), minted))["status"] == "unsupported"
    for described in ((SOL_OTHER,), (None,), (SOL_PROGRAM, 0), (SOL_PROGRAM, 1, SOL_OTHER)):
        assert (await read(made(*described), minted))["status"] == "unsupported"
    resale = made(SOL_PROGRAM, before=[(SOL_OTHER, SOL_MINT, 1, 0)])
    assert (await read(resale, minted))["status"] == "unsupported"
    paid = Solana(HELD, [(SOL_WALLET, SOL_USDC, 7_000_000, 6), (SOL_OTHER, SOL_USDC, 2_000_000, 6)],
                  instructions=[sends(SOL_WALLET, SOL_OTHER, 2_000_000)])
    direct = rule("transfer", chain=SOLANA, contract=SOL_OTHER, token=SOL_USDC)
    assert (await read(paid, direct))["amount"] == "2.000000"
    # A token that keeps a fee: the recipient's gain counts.
    paid.tx["transaction"]["message"]["instructions"] = [sends(SOL_WALLET, SOL_OTHER, 2_100_000)]
    assert (await read(paid, direct))["amount"] == "2.000000"


@pytest.mark.asyncio
async def test_solana_stake_to_a_validator_counts_what_the_stake_account_received():
    chosen = rule("stake", chain=SOLANA, contract=SOL_OTHER, token=None, decimals=9)

    async def read(validator=SOL_OTHER, authority=SOL_WALLET):
        # Three coins leave the wallet and two of them are staked.
        client = Solana([], [], (4_000_005_000, 1_000_000_000))
        client.tx["transaction"]["message"]["accountKeys"][1]["pubkey"] = "stake-account"
        client.tx["meta"]["postBalances"][1] = 2_000_000_000
        client.tx["transaction"]["message"]["instructions"] = [
            sends(SOL_WALLET, SOL_OTHER, 1, token=False),
            {"program": "stake", "programId": SOL_PROGRAM, "parsed": {"type": "delegate", "info": {
                "stakeAccount": "stake-account", "voteAccount": validator, "stakeAuthority": authority}}}]
        return await outcome(client, chosen, chain=SOLANA, tx=SIGNATURE)

    assert (await read())["amount"] == "2.000000000"
    # Paying the validator a little is not staking with it.
    assert (await read(validator=SOL_MINT))["status"] == "unsupported"
    assert (await read(authority="second"))["status"] == "unsupported"


@pytest.mark.asyncio
async def test_solana_payments_beside_the_program_are_not_part_of_the_action():
    client = Solana([], [(SOL_WALLET, SOL_MINT, 11, 5)], (3_000_005_000, 0))
    client.tx["transaction"]["message"]["instructions"] = [
        sends(SOL_WALLET, "wrapped", 1_000_000_000, token=False), sends(SOL_WALLET, "friend", 2_000_000_000, token=False),
        {"programId": SOL_PROGRAM, "accounts": [SOL_WALLET, "wrapped"], "data": ""}]
    coin = rule(chain=SOLANA, contract=SOL_PROGRAM, token=None, decimals=9)
    assert (await outcome(client, coin, chain=SOLANA, tx=SIGNATURE))["amount"] == "1.000000000"


@pytest.mark.asyncio
@pytest.mark.parametrize("inner", [False, True])
async def test_solana_transfer_of_another_signer_is_not_credited_to_the_fee_payer(inner):
    """The wallet pays somebody else while a second signer pays the approved recipient."""
    coin = rule("transfer", chain=SOLANA, contract=SOL_PROGRAM, token=None, decimals=9)

    async def read(*legs):
        client = Solana([], [], (3_000_005_000, 1_000_000_000))
        client.tx["meta"]["postBalances"][1] = 1_000_000_000
        if inner:
            client.tx["meta"]["innerInstructions"] = [{"index": 0, "instructions": list(legs)}]
        else:
            client.tx["transaction"]["message"]["instructions"] = list(legs)
        return await outcome(client, coin, chain=SOLANA, tx=SIGNATURE)

    elsewhere = sends(SOL_WALLET, SOL_OTHER, 2_000_000_000, token=False)
    assert (await read(elsewhere, sends("second", SOL_PROGRAM, 1_000_000_000, token=False)))["status"] == "unsupported"
    mine = sends(SOL_WALLET, SOL_PROGRAM, 1_000_000_000, token=False)
    assert (await read(elsewhere, mine))["amount"] == "1.000000000"
    assert (await read(mine, mine))["status"] == "ambiguous_transfer"


@pytest.mark.asyncio
@pytest.mark.parametrize("fault,status", [
    ("failed", "failed"), ("network", "disputed"), ("program", "unsupported"), ("decimals", "disputed"),
    ("signature", "disputed"), ("missing", "pending"), ("shape", "malformed"),
])
async def test_solana_evidence_that_does_not_match_never_counts(fault, status):
    client, chosen = Solana(HELD, SWAPPED), copy.deepcopy(SOLANA_SWAP)
    message = client.tx["transaction"]["message"]
    if fault == "failed":
        client.tx["meta"]["err"] = {"InstructionError": [0, "Custom"]}
    if fault == "network":
        client.genesis = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG"
    if fault == "program":
        # Naming the program as an account is not running it.
        message["instructions"] = [{"programId": SOL_OTHER, "accounts": [SOL_PROGRAM]}]
    if fault == "decimals":
        chosen["asset"]["decimals"] = 9
    if fault == "signature":
        client.tx["transaction"]["signatures"] = [SIGNATURE[::-1]]
    if fault == "missing":
        client.tx = None
    if fault == "shape":
        del client.tx["meta"]["preBalances"]
    assert (await outcome(client, chosen, chain=SOLANA, tx=SIGNATURE))["status"] == status


@pytest.mark.asyncio
async def test_solana_activity_reaches_the_campaign_report_and_profile():
    activity, touches = activity_repo.ActivityRepository(), touchpoint_repo.TouchpointRepository()
    for name in ("wallet", "transaction"):
        await activity.upsert(event(name, network="mainnet-beta", wallet_address=SOL_WALLET,
                                    **({"tx_hash": SIGNATURE} if name == "transaction" else {})))
    await touches.upsert(click(touchpoint_id="tp", idempotency_key="click"))
    job = worker(Solana(HELD, SWAPPED), {**SOLANA_SWAP, "goal": True})
    assert await refresh_window(job, START, END) == {"finalized": 1, "unpriced": 1}
    report = await campaign_wallets("tenant", "campaign", START, END, None, None, "last_touch", None)
    assert report["connected_wallets"] == report["active_wallets"] == report["converting_wallets"] == 1
    assert Decimal(report["unpriced_native"]["asset"]) == 5
    assert [(k["kind"], k["actions"]) for k in report["kinds"]] == [("swap", 1)]
    assert report["breakdown"][0]["chain"] == SOLANA
    items = [{"address": SOL_WALLET, "chain": "solana", "metadata": {"tenant_id": "tenant"}}]
    await wallet_history("tenant", "person", items, True)
    assert items[0]["recent_transactions"][0]["transaction_type"] == "swap"
    assert items[0]["connection_history"][0]["chain"] == SOLANA


@pytest.mark.asyncio
async def test_solana_method_names_reach_the_node_without_the_internal_prefix(monkeypatch):
    import httpx

    sent = []

    def answer(request):
        sent.append(json.loads(request.content)["method"])
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": 1})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    gateway = RPCGateway(endpoint="https://rpc.example.test")
    await gateway.execute(SOLANA, "sol_getTransaction", [SIGNATURE], vm_type="solana")
    await gateway.execute("1", "eth_chainId", [])
    assert sent == ["getTransaction", "eth_chainId"]


async def prepared(monkeypatch, **given):
    from journeys.measurement.web3_policy import PolicyInput, Web3PolicyRepository

    await activity_repo.ActivityRepository().upsert(event("wallet"))
    await activity_repo.ActivityRepository().upsert(event())
    client = EVM([SOLD, BOUGHT])

    async def gateway(tenant, chain):
        assert (tenant, chain) == ("tenant", "1")
        return client

    def build(tenant, policy):
        return ReceiptWorker(tenant, policy, gateway=gateway, valuations=Unpriced())

    repository = Web3PolicyRepository()
    saved = await repository.save("tenant", PolicyInput(policy=Policy(actions=[rule()]), **given), "admin")
    assert saved["revision"] == 1
    return client, repository, build


@pytest.mark.asyncio
async def test_schedule_checks_a_due_tenant_once_and_keeps_what_it_found(monkeypatch):
    from datetime import timedelta

    from journeys.measurement.web3_policy import PolicyInput, check_once

    client, repository, build = await prepared(monkeypatch)
    now = NOW + timedelta(hours=2)
    assert await check_once(now, worker=build) == 1
    row = await repository.read("tenant")
    assert row["last_check"]["state"] == "complete" and row["last_check"]["counts"] == {"finalized": 1, "unpriced": 1}
    assert await check_once(now + timedelta(minutes=59), worker=build) == 0
    assert await check_once(now + timedelta(minutes=60), worker=build) == 1
    # Saving a policy makes it due at once.
    await repository.save("tenant", PolicyInput(policy=Policy(actions=[rule("stake")])), "admin")
    assert await check_once(now + timedelta(minutes=61), worker=build) == 1
    assert (await repository.read("tenant"))["revision"] == 2
    await repository.save("tenant", PolicyInput(policy=Policy(actions=[rule()]), enabled=False), "admin")
    assert await check_once(now + timedelta(days=1), worker=build) == 0
    assert await repository.read("another") is None
    assert await repository.forget("tenant") and not await repository.forget("tenant")


@pytest.mark.asyncio
async def test_schedule_stops_rereading_decided_transactions_until_the_policy_changes(monkeypatch):
    from datetime import timedelta

    from journeys.measurement.web3_policy import PolicyInput, check_tenant

    client, repository, build = await prepared(monkeypatch)
    client.to = GATEWAY  # not the approved router
    now = NOW + timedelta(hours=2)
    assert (await check_tenant("tenant", now, worker=build))["counts"] == {"unsupported": 1}
    client.calls.clear()
    assert (await check_tenant("tenant", now + timedelta(hours=1), worker=build))["counts"] == {"settled": 1}
    assert not client.calls
    await repository.save("tenant", PolicyInput(policy=Policy(actions=[rule(contract=GATEWAY)])), "admin")
    assert (await check_tenant("tenant", now + timedelta(hours=2), worker=build))["counts"]["finalized"] == 1


@pytest.mark.asyncio
async def test_a_policy_made_again_does_not_reuse_what_the_deleted_one_decided(monkeypatch):
    from datetime import timedelta

    from journeys.measurement.web3_policy import PolicyInput, check_tenant

    client, repository, build = await prepared(monkeypatch)
    client.to = GATEWAY  # not the approved router
    now = NOW + timedelta(hours=2)
    assert (await check_tenant("tenant", now, worker=build))["counts"] == {"unsupported": 1}
    await repository.forget("tenant")
    made = await repository.save("tenant", PolicyInput(policy=Policy(actions=[rule(contract=GATEWAY)])), "admin")
    assert made["revision"] == 1
    assert (await check_tenant("tenant", now + timedelta(hours=1), worker=build))["counts"]["finalized"] == 1


@pytest.mark.asyncio
async def test_a_network_removed_from_the_policy_stops_counting(monkeypatch):
    from datetime import timedelta

    from graph.web3.registries import Web3ObservationRepository
    from journeys.measurement.web3_policy import PolicyInput, check_tenant
    from journeys.measurement.web3_receipts import evidence_id

    client, repository, build = await prepared(monkeypatch)
    now = NOW + timedelta(hours=2)
    assert (await check_tenant("tenant", now, worker=build))["counts"]["finalized"] == 1
    await repository.save("tenant", PolicyInput(policy=Policy(actions=[rule(chain="10")])), "admin")
    client.calls.clear()
    assert (await check_tenant("tenant", now + timedelta(hours=1), worker=build))["counts"] == {"unsupported": 1}
    stored = await Web3ObservationRepository().for_tenant("tenant").find_by_id(evidence_id("tenant", "1", TX))
    assert stored["observation"]["status"] == "unsupported" and "amount" not in stored["observation"]
    assert not client.calls
    # Approving the network again reads the chain again.
    await repository.save("tenant", PolicyInput(policy=Policy(actions=[rule()])), "admin")
    assert (await check_tenant("tenant", now + timedelta(hours=2), worker=build))["counts"]["finalized"] == 1


@pytest.mark.asyncio
async def test_unpriced_actions_never_starve_the_transactions_after_them(monkeypatch):
    from datetime import timedelta

    from journeys.measurement.web3_policy import check_tenant

    _, _, build = await prepared(monkeypatch)
    for number in "123":
        await activity_repo.ActivityRepository().upsert(event(tx_hash="0x" + number * 64, idempotency_key=number))
    asked = []

    def slow(tenant, policy):
        job, left = build(tenant, policy), [2]

        async def refresh(tx, chain):
            if not left[0]:
                raise TimeoutError
            left[0] -= 1
            asked.append(tx)
            return await ReceiptWorker.refresh(job, tx, chain)

        job.refresh = refresh
        return job

    now = NOW + timedelta(hours=2)
    for hour in (0, 1):
        assert (await check_tenant("tenant", now + timedelta(hours=hour), worker=slow))["state"] == "continues"
    assert len(set(asked)) == 4


@pytest.mark.asyncio
async def test_a_receipt_pending_at_a_daily_check_is_read_again_the_next_day(monkeypatch):
    from datetime import timedelta

    from journeys.measurement.web3_policy import check_tenant

    client, _, build = await prepared(monkeypatch, interval_minutes=1440)
    final, now = client.execute, NOW + timedelta(minutes=1)

    async def young(chain, method, params, vm_type="evm"):
        return {"result": "0x10"} if method == "eth_blockNumber" else await final(chain, method, params, vm_type)

    client.execute = young
    assert (await check_tenant("tenant", now, worker=build))["counts"] == {"pending": 1}
    client.execute = final
    assert (await check_tenant("tenant", now + timedelta(days=1), worker=build))["counts"]["finalized"] == 1


@pytest.mark.asyncio
async def test_a_suspended_workspace_is_not_checked(monkeypatch):
    from datetime import timedelta

    from journeys.measurement.web3_policy import check_once
    from repositories.repos import AdminRepository

    client, _, build = await prepared(monkeypatch)
    await AdminRepository().insert("tenant", {"status": "suspended"})
    assert await check_once(NOW + timedelta(hours=2), worker=build) == 0 and not client.calls
    await AdminRepository().update("tenant", {"status": "active"})
    assert await check_once(NOW + timedelta(hours=2), worker=build) == 1


@pytest.mark.asyncio
async def test_two_workers_cannot_both_take_the_first_check(monkeypatch):
    from datetime import timedelta

    from journeys.measurement.web3_policy import check_tenant

    _, repository, build = await prepared(monkeypatch)
    now, early = NOW + timedelta(hours=2), await repository.read("tenant")
    assert await check_tenant("tenant", now, worker=build)

    class ReadBefore(type(repository)):
        async def read(self, tenant):
            return dict(early)

    assert await check_tenant("tenant", now + timedelta(seconds=1), repository=ReadBefore(), worker=build) is None


@pytest.mark.asyncio
async def test_a_save_during_a_pass_is_not_overwritten(monkeypatch):
    from datetime import timedelta

    from journeys.measurement.web3_policy import PolicyInput, check_tenant

    client, repository, build = await prepared(monkeypatch)
    answer = client.execute

    async def meanwhile(*args, **kwargs):
        client.execute = answer
        await repository.save("tenant", PolicyInput(policy=Policy(actions=[rule("stake")])), "other")
        return await answer(*args, **kwargs)

    client.execute = meanwhile
    await check_tenant("tenant", NOW + timedelta(hours=2), worker=build)
    row = await repository.read("tenant")
    assert row["revision"] == 2 and row["checked_at"] is None and "last_check" not in row


@pytest.mark.asyncio
async def test_policy_routes_need_the_right_permission(monkeypatch):
    from types import SimpleNamespace

    from journeys.campaign import routes
    from journeys.measurement.web3_policy import PolicyInput
    from shared.common.common import ForbiddenError, NotFoundError

    def request(*granted):
        def require(permission):
            if permission not in granted:
                raise ForbiddenError(permission)
        return SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(
            tenant_id="tenant", user_id="admin", require_permission=require, permissions=list(granted), role="admin")),
            client=None, headers={})

    monkeypatch.setattr(routes, "tenant_actor", lambda _: SimpleNamespace(actor_id="admin"))
    body = PolicyInput(policy=Policy(actions=[rule()]))
    for call in (routes.get_web3_policy(request()), routes.put_web3_policy(body, request("campaign:read")),
                 routes.delete_web3_policy(request("campaign:read"))):
        with pytest.raises(ForbiddenError):
            await call
    assert (await routes.get_web3_policy(request("campaign:read")))["data"]["stored"] is None
    await routes.put_web3_policy(body, request("admin"))
    stored = (await routes.get_web3_policy(request("campaign:read")))["data"]["stored"]
    assert stored["policy"]["actions"][0]["kind"] == "swap" and "tenant_id" not in stored
    await routes.delete_web3_policy(request("admin"))
    with pytest.raises(NotFoundError):
        await routes.delete_web3_policy(request("admin"))

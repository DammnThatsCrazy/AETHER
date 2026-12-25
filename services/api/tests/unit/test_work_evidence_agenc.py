"""WO-17 AgenC read connector: normalization, roles, dedup, receipt grading, isolation, erasure."""
from __future__ import annotations

import asyncio
import copy

import pytest

from intelligence.work_evidence import agenc
from intelligence.work_evidence.service import Refused, WorkEvidenceService
from intelligence.work_evidence.store import ERASED_REF, erase_subject_refs
from repositories import repos

TENANT = "tenant-a"
OTHER = "tenant-b"
CREATOR = "CreatorDemo1111111111111111111111111111111"


@pytest.fixture(autouse=True)
def _local_store(monkeypatch: pytest.MonkeyPatch):
    async def no_pool():
        return None

    monkeypatch.setattr(repos, "get_pool", no_pool)
    repos.reset_in_memory_stores()
    yield
    repos.reset_in_memory_stores()


def run(coro):
    return asyncio.run(coro)


class Chain:
    """A recorded verifier: answers by signature, counts calls."""

    def __init__(self, answers: dict[str, tuple[str, str | None]] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[dict] = []

    async def __call__(self, tenant_id: str, transfer: dict) -> tuple[str, str | None]:
        self.calls.append({"tenant": tenant_id, **transfer})
        return self.answers.get(transfer["tx_hash"], ("verified", None))


def _service(chain: Chain | None = None) -> WorkEvidenceService:
    return WorkEvidenceService(verify=chain or Chain())


def _by_id(rows: list[dict]) -> dict[str, dict]:
    return {r["task_id"]: r for r in rows}


def test_demo_fixture_shows_matched_missing_unknown_and_degraded_receipts():
    chain = Chain()
    svc = _service(chain)
    result = run(svc.sync_agenc(TENANT, agenc.fixture_source(), wallets=[CREATOR], chain_checks=True))
    assert result == {"source": "agenc", "fixture": True, "stored": 4, "duplicates": 0, "stale": 0,
                      "skipped_other_creators": 1, "invalid": 0}
    tasks = _by_id(run(svc.marketplace_tasks(TENANT)))
    matched = tasks["task-matched"]
    assert matched["receipt"]["grade"] == "verified" and matched["receipt"]["verification"] == "verified"
    assert matched["outcome"] == "linked" and matched["commerce_order_ref"] == "shopify:order:1001"
    assert matched["settlement"]["asset"] == "USDC" and matched["settlement"]["amount"] == "2.5"
    assert tasks["task-missing-receipt"]["receipt"]["grade"] == "missing"
    unknown = tasks["task-unknown-outcome"]
    assert unknown["outcome"] == "unknown" and unknown["receipt"]["verification"] == "verified"
    unsigned = tasks["task-unsigned"]
    assert unsigned["settlement"]["degraded"] is True and unsigned["receipt"]["verification"] == "claimed"
    assert "task-other-creator" not in tasks
    # Only signed, recognized settlements reach the chain, each checked by the transfer's own
    # accounts: the escrow authority and the worker's destination token account.
    assert sorted(c["reference"] for c in chain.calls) == ["agenc:mainnet:task:task-matched", "agenc:mainnet:task:task-unknown-outcome"]
    call = next(c for c in chain.calls if c["reference"] == "agenc:mainnet:task:task-matched")
    assert call == {"tenant": TENANT, "chain": "solana:mainnet", "tx_hash": matched["settlement"]["signature"],
                    "asset_symbol": "USDC", "amount": "2.5", "payer": "EscrowPda111111111111111111111111111111111111",
                    "recipient": "WorkerUsdcAta1111111111111111111111111111111", "reference": "agenc:mainnet:task:task-matched"}
    assert matched["receipt"]["recipient_binding"] == "token_account_as_reported"


def test_roles_stay_distinct_with_source_ref_and_freshness():
    svc = _service()
    run(svc.sync_agenc(TENANT, agenc.fixture_source(), wallets=[CREATOR], chain_checks=False))
    task = _by_id(run(svc.marketplace_tasks(TENANT)))["task-matched"]
    assert task["source_ref"] == "agenc:mainnet:task:task-matched" and task["label"] == "operator" and task["fixture"] is True
    assert task["task_creator"] == f"solana:wallet:{CREATOR}"
    assert task["worker_agent"] == "solana:agent:agent-refund-reconciler"
    assert task["signing_wallet"] == "solana:wallet:WorkerSigner11111111111111111111111111111111"
    assert task["payout_wallet"] == "solana:wallet:WorkerPayout11111111111111111111111111111111"
    assert task["freshness_seconds"] == 1800


def test_receipts_stay_claimed_without_chain_checks_and_rechecked_later():
    chain = Chain()
    svc = _service(chain)
    run(svc.sync_agenc(TENANT, agenc.fixture_source(), wallets=[CREATOR], chain_checks=False))
    task = _by_id(run(svc.marketplace_tasks(TENANT)))["task-matched"]
    assert task["receipt"] == {"grade": "provider_reported", "verification": "claimed", "verdict": None,
                               "reason": "chain_checks_off"}
    assert chain.calls == []
    # The same read with checks on is not a duplicate: a claimed receipt is re-checked.
    result = run(svc.sync_agenc(TENANT, agenc.fixture_source(), wallets=[CREATOR], chain_checks=True))
    assert result["stored"] == 2 and result["duplicates"] == 2
    assert _by_id(run(svc.marketplace_tasks(TENANT)))["task-matched"]["receipt"]["verification"] == "verified"
    # Verified receipts are final: a third read changes nothing and asks the chain nothing.
    before = len(chain.calls)
    again = run(svc.sync_agenc(TENANT, agenc.fixture_source(), wallets=[CREATOR], chain_checks=True))
    assert again["stored"] == 0 and len(chain.calls) == before


def test_chain_failures_are_graded_and_unreachable_rpc_stays_claimed():
    batch = agenc.fixture_source()
    sigs = {t["task_id"]: (t.get("settlement") or {}).get("signature") for t in batch.tasks}
    chain = Chain({sigs["task-matched"]: ("no_matching_transfer", "no_matching_transfer: payout not found"),
                   sigs["task-unknown-outcome"]: ("verification_unavailable", "verification_unavailable: RPC timeout")})
    svc = _service(chain)
    run(svc.sync_agenc(TENANT, batch, wallets=[CREATOR], chain_checks=True))
    tasks = _by_id(run(svc.marketplace_tasks(TENANT)))
    assert tasks["task-matched"]["receipt"]["verification"] == "failed"
    assert tasks["task-matched"]["receipt"]["verdict"] == "no_matching_transfer"
    pending = tasks["task-unknown-outcome"]["receipt"]
    assert pending["verification"] == "claimed" and pending["verdict"] == "verification_unavailable"


def test_unknown_mint_is_kept_raw_and_never_sent_to_the_chain():
    batch = agenc.fixture_source()
    tasks = copy.deepcopy(batch.tasks)
    tasks[0]["settlement"]["mint"] = "SomeOtherMint1111111111111111111111111111111"
    chain = Chain()
    svc = _service(chain)
    run(svc.sync_agenc(TENANT, agenc.SourceBatch(tasks=tasks, label="operator", fixture=True,
                                                 fetched_at=batch.fetched_at),
                       wallets=[CREATOR], chain_checks=True))
    task = _by_id(run(svc.marketplace_tasks(TENANT)))["task-matched"]
    assert task["settlement"]["asset"] is None and task["settlement"]["amount"] is None
    assert task["settlement"]["amount_atomic"] == "2500000"
    assert task["receipt"]["reason"] == "unverifiable_asset" and task["receipt"]["verification"] == "claimed"
    assert all(c["reference"] != "agenc:mainnet:task:task-matched" for c in chain.calls)


def test_duplicates_tenant_isolation_and_wallets_required():
    svc = _service()
    run(svc.sync_agenc(TENANT, agenc.fixture_source(), wallets=[CREATOR], chain_checks=True))
    again = run(svc.sync_agenc(TENANT, agenc.fixture_source(), wallets=[CREATOR], chain_checks=True))
    assert again["stored"] == 0 and again["duplicates"] == 4
    assert run(svc.marketplace_tasks(OTHER)) == []
    other = run(svc.sync_agenc(OTHER, agenc.fixture_source(), wallets=["SomeoneElse111111111111111111111111111111111"],
                               chain_checks=False))
    assert other["stored"] == 1 and other["skipped_other_creators"] == 4
    assert [t["task_id"] for t in run(svc.marketplace_tasks(OTHER))] == ["task-other-creator"]
    assert len(run(svc.marketplace_tasks(TENANT))) == 4
    with pytest.raises(Refused) as refused:
        run(svc.sync_agenc(TENANT, agenc.fixture_source(), wallets=[], chain_checks=False))
    assert refused.value.code == "wallets_required"


def test_a_bad_record_is_counted_not_stored():
    batch = agenc.fixture_source()
    tasks = [*batch.tasks, {"task_id": "", "creator": CREATOR}, {"task_id": "x", "creator": CREATOR, "cluster": "testnet"}]
    svc = _service()
    result = run(svc.sync_agenc(TENANT, agenc.SourceBatch(tasks=tasks, label="operator", fixture=True,
                                                          fetched_at=batch.fetched_at),
                                wallets=[CREATOR], chain_checks=False))
    assert result["invalid"] == 2 and result["stored"] == 4


def test_erasure_scrubs_wallets_including_the_nested_payer():
    batch = agenc.fixture_source()
    tasks = copy.deepcopy(batch.tasks)
    tasks[0]["settlement"]["payer"] = CREATOR  # the creator signed the transfer itself
    svc = _service()
    run(svc.sync_agenc(TENANT, agenc.SourceBatch(tasks=tasks, label="operator", fixture=True,
                                                 fetched_at=batch.fetched_at),
                       wallets=[CREATOR], chain_checks=False))
    changed = run(erase_subject_refs(TENANT, [f"solana:wallet:{CREATOR}"]))
    assert changed == 4
    task = _by_id(run(svc.marketplace_tasks(TENANT)))["task-matched"]
    assert task["task_creator"] == ERASED_REF and task["settlement"]["payer"] == ERASED_REF
    assert task["subject_erased"] is True
    assert task["worker_agent"] == "solana:agent:agent-refund-reconciler"


def test_check_transfer_records_nothing_and_never_trusts_the_local_stub(monkeypatch: pytest.MonkeyPatch):
    from value.x402.commerce_models import PaymentAuthorization
    from value.x402.verification import VerificationEngine

    engine = VerificationEngine.__new__(VerificationEngine)  # no store, no producer: nothing can be recorded

    def auth(chain: str = "solana:mainnet", asset: str = "USDC") -> PaymentAuthorization:
        return PaymentAuthorization(tenant_id=TENANT, challenge_id="c", approval_id="a", payment_identifier="p",
                                    amount_usd=2.5, asset_symbol=asset, chain=chain, recipient="r", payer="p",
                                    facilitator_id="none")

    sig = "5mAtchedSig1111111111111111111111111111111111111111111111111111111111111111111"
    assert run(engine.check_transfer(auth(), "not-a-signature"))[0] == "malformed"
    assert run(engine.check_transfer(auth(chain="solana:unknown"), sig))[0] == "unverifiable"
    monkeypatch.setenv("AETHER_ENV", "test")
    assert run(engine.check_transfer(auth(), sig))[0] == "verification_unavailable"

    async def solana(self, authorization, tx_hash):
        return False, "no_matching_transfer: nothing paid to r"

    monkeypatch.setenv("AETHER_ENV", "staging")
    monkeypatch.setattr(VerificationEngine, "_verify_solana", solana)
    assert run(engine.check_transfer(auth(), sig)) == ("no_matching_transfer", "no_matching_transfer: nothing paid to r")


def _batch(tasks):
    batch = agenc.fixture_source()
    return agenc.SourceBatch(tasks=tasks, label="operator", fixture=True, fetched_at=batch.fetched_at)


@pytest.mark.parametrize("amount", ["n/a", "-5", "1.5", "NaN", "Infinity"])
def test_a_malformed_amount_is_one_invalid_task_not_a_failed_sync(amount):
    tasks = copy.deepcopy(agenc.fixture_source().tasks)
    tasks[0]["settlement"]["amount_atomic"] = amount
    result = run(_service().sync_agenc(TENANT, _batch(tasks), wallets=[CREATOR], chain_checks=False))
    assert result["invalid"] == 1 and result["stored"] == 3


def test_a_settlement_without_its_transfer_accounts_is_never_checked_or_failed():
    tasks = copy.deepcopy(agenc.fixture_source().tasks)
    del tasks[0]["settlement"]["destination_token_account"]
    del tasks[2]["settlement"]["payer"]
    chain = Chain()
    svc = _service(chain)
    run(svc.sync_agenc(TENANT, _batch(tasks), wallets=[CREATOR], chain_checks=True))
    rows = _by_id(run(svc.marketplace_tasks(TENANT)))
    for task_id in ("task-matched", "task-unknown-outcome"):
        receipt = rows[task_id]["receipt"]
        assert receipt["verification"] == "claimed" and receipt["reason"] == "transfer_accounts_unreported"
    assert rows["task-unknown-outcome"]["settlement"]["payer"] is None  # never the creator by default
    assert chain.calls == []


def test_a_resync_after_erasure_does_not_restore_the_wallets():
    tasks = copy.deepcopy(agenc.fixture_source().tasks)
    tasks[0]["settlement"]["payer"] = CREATOR
    chain = Chain({tasks[0]["settlement"]["signature"]: ("verification_unavailable", "rpc down")})
    svc = _service(chain)
    run(svc.sync_agenc(TENANT, _batch(tasks), wallets=[CREATOR], chain_checks=True))
    run(erase_subject_refs(TENANT, [f"solana:wallet:{CREATOR}"]))
    run(svc.sync_agenc(TENANT, _batch(copy.deepcopy(tasks)), wallets=[CREATOR], chain_checks=True))  # still claimed
    task = _by_id(run(svc.marketplace_tasks(TENANT)))["task-matched"]
    assert task["receipt"]["verification"] == "claimed"
    assert task["task_creator"] == ERASED_REF and task["settlement"]["payer"] == ERASED_REF
    assert task["subject_erased"] is True


def test_an_older_snapshot_never_rolls_back_newer_task_evidence():
    tasks = copy.deepcopy(agenc.fixture_source().tasks)
    newer = tasks[0]
    older = {**copy.deepcopy(newer), "status": "working", "settlement": None,
             "updated_at": "2020-01-01T00:00:00Z"}
    svc = _service()
    run(svc.sync_agenc(TENANT, _batch([newer]), wallets=[CREATOR], chain_checks=False))
    before = _by_id(run(svc.marketplace_tasks(TENANT)))[newer["task_id"]]
    result = run(svc.sync_agenc(TENANT, _batch([older]), wallets=[CREATOR], chain_checks=False))
    assert result["stale"] == 1 and result["stored"] == 0
    after = _by_id(run(svc.marketplace_tasks(TENANT)))[newer["task_id"]]
    assert after["status"] == before["status"] and after["receipt"] == before["receipt"]


def test_the_same_task_id_on_two_clusters_is_two_tasks():
    mainnet = copy.deepcopy(agenc.fixture_source().tasks[0])
    devnet = {**copy.deepcopy(mainnet), "cluster": "devnet"}
    svc = _service()
    run(svc.sync_agenc(TENANT, _batch([mainnet]), wallets=[CREATOR], chain_checks=False))
    result = run(svc.sync_agenc(TENANT, _batch([devnet]), wallets=[CREATOR], chain_checks=False))
    assert result["stored"] == 1 and result["duplicates"] == 0
    chains = sorted(t["chain"] for t in run(svc.marketplace_tasks(TENANT)))
    assert chains == ["solana:devnet", "solana:mainnet"]


def test_a_corrected_settlement_account_is_rechecked_not_a_duplicate():
    task = copy.deepcopy(agenc.fixture_source().tasks[0])
    assert task["settlement"]["signature"] and task["settlement"]["destination_token_account"]
    chain = Chain()
    svc = _service(chain)
    run(svc.sync_agenc(TENANT, _batch([task]), wallets=[CREATOR], chain_checks=True))
    corrected = copy.deepcopy(task)
    corrected["settlement"]["destination_token_account"] = "DestCorrected111111111111111111111111111111"
    result = run(svc.sync_agenc(TENANT, _batch([corrected]), wallets=[CREATOR], chain_checks=True))
    assert result["duplicates"] == 0 and result["stored"] == 1
    assert len(chain.calls) == 2  # the corrected transfer was checked again
    stored = _by_id(run(svc.marketplace_tasks(TENANT)))[task["task_id"]]
    assert stored["settlement"]["destination_token_account"].endswith("DestCorrected111111111111111111111111111111")

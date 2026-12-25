"""Roles on accounts: what each record supports, and what it never does."""
from __future__ import annotations

import json
from typing import Any

import pytest

from intelligence.work_evidence.contracts import parse_time
from intelligence.work_evidence.economics.accounts import accounts, changes, who_acted
from intelligence.work_evidence.economics.explain import explain
from intelligence.work_evidence.economics.synthetic import day

from .conftest import cut_of, raw

W = "eip155:8453:0xAbCdEf"
AT = parse_time(day(10), "at")


def row(kind: str, record_id: str, **fields: Any) -> dict[str, Any]:
    return {"kind": kind, "record_id": record_id, "source_system": "provider", "source_ref": f"{kind}:{record_id}",
            "verification": "verified", "basis": "synthetic", **fields}


def mandate(key: str, actor: str, kind: str = "agent", **fields: Any) -> dict[str, Any]:
    return row("mandate", key, **{"actor_ref": actor, "actor_kind": kind, "organization": "north",
                                  "valid_from": day(0), **fields})


def link(key: str, actor: str | None, role: str = "authorized_spender", **fields: Any) -> dict[str, Any]:
    out = {"account_ref": W, "network": "base", "role": role, "valid_from": day(0), "proof": "provider_record",
           **fields}
    return row("account_link", key, **out, **({"actor_ref": actor} if actor else {}))


def spend(op: str, key: str, at: str = day(10), **fields: Any) -> dict[str, Any]:
    return row("line", op, operation=op, **{"line_kind": "cost", "stage": "settled", "mandate": key, "at": at,
                                            "category": "data", "account_ref": W,
                                            "money": {"amount": "80000", "asset": "USDC", "decimals": 6}, **fields})


SHARED = [mandate("ma", "a"), mandate("mb", "b"), link("la", "a", mandate="ma"), link("lb", "b", mandate="mb")]


def only(rows, at=AT):
    [found] = accounts(cut_of(rows), at=at)
    return found


def codes(found):
    return [m["code"] for m in found["missing"]]


# ------------------------------------------------------------------ accounts

def test_two_agents_on_one_wallet_both_stay():
    found = only(SHARED)
    assert (found["actors"], found["shared"], found["shared_by"]) == (["a", "b"], True, ["a", "b"])
    assert [a["actor_ref"] for a in found["questions"]["can_spend"]["answers"]] == ["a", "b"]


def test_the_same_address_on_another_network_or_in_another_case_is_another_account():
    found = accounts(cut_of([link("one", "a"), link("two", "b", network="ethereum"),
                             link("three", "c", account_ref=W.lower())]), at=AT)
    assert {(x["account_ref"], x["network"], tuple(x["actors"])) for x in found} == {
        (W, "base", ("a",)), (W, "ethereum", ("b",)), (W.lower(), "base", ("c",))}
    assert not any(x["shared"] for x in found)


def test_a_common_funder_or_a_shared_multisig_merges_nothing():
    rows = [link(f"{ref}-{role}", who, role, account_ref=ref) for ref in ("acc-1", "acc-2")
            for role, who in (("payer", "funder"), ("signer", "council"))]
    found = accounts(cut_of([*rows, link("own-1", "a", "beneficial_owner", account_ref="acc-1")]), at=AT)
    assert [x["account_ref"] for x in found] == ["acc-1", "acc-2"]
    assert found[1]["questions"]["accountable"]["state"] == "unknown"


def test_a_rotated_signer_keeps_both_intervals_and_one_is_current():
    rows = [link("s1", "worker-1", "signer", valid_to=day(5)), link("s2", "worker-2", "signer", valid_from=day(5))]
    found = only(rows)
    assert [(r["actor_ref"], r["state"]) for r in found["roles"]] == [("worker-1", "expired"), ("worker-2", "active")]
    assert [a["actor_ref"] for a in found["questions"]["can_spend"]["answers"]] == ["worker-2"]
    assert [r["state"] for r in only(rows, parse_time(day(5), "at"))["roles"]] == ["expired", "active"]
    assert [r["state"] for r in only(rows, parse_time(day(4), "at"))["roles"]] == ["active", "not_started"]


@pytest.mark.parametrize("fields, state, reason", [
    ({"withdrawn_at": day(4)}, "withdrawn", None),
    ({"withdrawn_at": day(4), "valid_to": day(3)}, "expired", None),
    ({"withdrawn_at": day(20)}, "active", None),
    ({"verification": "failed"}, "disputed", "failed_verification"),
    ({"mandate": "mb"}, "disputed", "actor_differs_from_mandate"),
])
def test_the_state_of_a_role(fields, state, reason):
    [role] = only([mandate("mb", "b"), link("l", "a", **fields)])["roles"]
    assert (role["state"], role["state_reason"]) == (state, reason)


@pytest.mark.parametrize("ending", ["valid_to", "revoked_at", "credential_expires_at"])
def test_an_expired_grant_ends_the_right_to_spend_and_not_the_key(ending):
    rows = [mandate("ma", "a", **{ending: day(5)}), link("l", "a", mandate="ma"),
            link("k", "a", "signer", mandate="ma")]
    states = {r["role"]: (r["state"], r["state_reason"], r["mandate_state"]) for r in only(rows)["roles"]}
    assert states == {"authorized_spender": ("expired", "mandate_ended", "ended"), "signer": ("active", None, "ended")}


def test_a_right_to_spend_waits_for_the_permission_to_start():
    found = only([mandate("ma", "a", valid_from=day(20)), link("l", "a", mandate="ma")], at=parse_time(day(10), "at"))
    [role] = found["roles"]
    assert (role["state"], role["state_reason"]) == ("not_started", "mandate_not_started")
    assert found["questions"]["can_spend"]["state"] == "unknown"


def test_human_and_agent_roles_come_only_from_a_supported_mandate():
    rows = [mandate("ma", "a"), mandate("mh", "lee", "human"), mandate("mc", "c", verification="claimed"),
            link("1", "a"), link("2", "lee", "recovery_admin"), link("3", "c"), link("4", "d")]
    assert [r["actor_kind"] for r in only(rows)["roles"]] == ["agent", "human", "unknown", "unknown"]


def test_every_question_is_answered_or_unknown_with_a_reason():
    found = only([link("1", "ops", "creator", valid_to=day(1)), link("2", "a", "signer"),
                  link("3", None, "recovery_admin"), link("4", "gas-co", "fee_sponsor", verification="claimed")])
    asked = {k: (q["state"], q["reason"]) for k, q in found["questions"].items()}
    assert asked == {"created_by": ("answered", None), "can_spend": ("answered", None),
                     "can_change_rules": ("unknown", "nobody_named"), "supplies_value": ("unknown", "only_claimed"),
                     "accountable": ("unknown", "no_record")}
    assert found["questions"]["supplies_value"]["claimed"][0]["actor_ref"] == "gas-co"


def test_a_registry_entry_never_gives_the_right_to_sign():
    rows = [link("old", "seller", "signer", proof="registry_entry")]
    found = only(rows)
    assert found["questions"]["can_spend"]["reason"] == "registry_only"
    assert "registration listed this recipient" in found["roles"][0]["permitted_statement"]


def test_a_registration_that_moves_ends_one_payee_and_starts_another():
    rows = [link("r1", "seller-1", "payout_beneficiary", proof="registry_entry", valid_to=day(5)),
            link("r2", "seller-2", "payout_beneficiary", proof="registry_entry", valid_from=day(5)),
            link("s", "worker", "signer")]
    assert [r["state"] for r in only(rows)["roles"]] == ["expired", "active", "active"]
    assert [(c["change"], c["label"], c["actor_ref"]) for c in changes(cut_of(rows))][-2:] == [
        ("ended", "role_ended", "seller-1"), ("started", "new_payee", "seller-2")]


def test_an_account_can_have_roles_before_it_exists_on_the_network():
    found = only([link("l", "a", "signer")])
    assert found["activity"] == "not_seen" and "may not exist on the network yet" in found["statement"]


def test_an_account_with_no_role_record_is_observed_with_no_actor():
    found = only([mandate("ma", "a"), spend("op", "ma")])
    assert (found["network"], found["roles"], found["operations"]) == (None, [], ["op"])
    assert found["statement"] == "Observed account. The actor is unknown."
    assert {q["reason"] for q in found["questions"].values()} == {"no_record"}


# ------------------------------------------------------------------ who acted

def test_an_exact_mandate_picks_one_actor_on_a_shared_account():
    found = who_acted(cut_of([*SHARED, spend("op", "ma")]), "op")
    assert (found["result"], found["actor_ref"], found["candidates"]) == ("resolved", "a", ["a", "b"])
    assert found["basis"] == ["mandate", "account_role"] and found["missing"] == []


def test_a_shared_account_alone_never_picks_an_actor():
    found = who_acted(cut_of([*SHARED, spend("op", "ma", verification="claimed")]), "op")
    assert (found["result"], found["actor_ref"], found["candidates"]) == ("shared_account", None, ["a", "b"])
    assert codes(found) == ["line_only_claimed"] and found["still_unknown"] == "Which of them made this payment."


def test_one_known_spender_is_still_not_proof_of_who_acted():
    rows = [mandate("ma", "a", verification="claimed"), link("la", "a"), spend("op", "ma")]
    assert who_acted(cut_of(rows), "op")["result"] == "unknown"


def test_a_supported_order_can_name_the_actor_when_the_mandate_is_only_claimed():
    rows = [mandate("ma", "a", verification="claimed"), link("la", "a"), link("lb", "b"),
            spend("op", "ma", line_kind="hire", category=None, supplier="outside", order="o1"),
            row("engagement", "o1", buyer="ma", supplier="outside", ordered_at=day(9), commissioned_by="a")]
    rows[3].pop("category")
    found = who_acted(cut_of(rows), "op")
    assert (found["result"], found["actor_ref"], found["basis"]) == ("resolved", "a", ["order", "account_role"])
    rows[4]["commissioned_by"] = "b"
    found = who_acted(cut_of(rows), "op")
    assert found["result"] == "disputed" and "order_names_another_actor" in codes(found)


def test_an_actor_with_no_role_on_an_account_others_use_is_unknown():
    found = who_acted(cut_of([mandate("ma", "a"), link("lb", "b"), spend("op", "ma")]), "op")
    assert (found["result"], codes(found)) == ("unknown", ["actor_has_no_role"])


def test_acting_after_a_revocation_keeps_the_actor_and_reports_the_authority_apart():
    rows = [*SHARED, spend("op", "ma")]
    rows[0] = mandate("ma", "a", revoked_at=day(5))
    found = who_acted(cut_of(rows), "op")
    assert (found["result"], found["actor_ref"], found["authority"]) == ("resolved", "a", "ended")
    assert codes(found) == ["role_ended"]


def test_an_account_on_two_networks_backs_nobody_because_the_line_does_not_say_which():
    rows = [mandate("ma", "a"), link("1", "a"), link("2", "b", network="ethereum"), spend("op", "ma")]
    found = who_acted(cut_of(rows), "op")
    assert (found["candidates"], codes(found)) == ([], ["network_not_known"])


def test_a_link_that_names_another_actor_for_the_mandate_is_a_dispute():
    found = who_acted(cut_of([mandate("ma", "a"), link("x", "b", mandate="ma"), spend("op", "ma")]), "op")
    assert found["result"] == "disputed" and "link_names_another_actor" in codes(found)


def test_an_accepted_job_with_a_payment_says_received_and_not_net_income():
    found = who_acted(cut_of(raw()), "client-2")
    assert found["permitted_statement"] == "This job produced a received payment for atlas, subject to adjustments."
    assert "net income" in found["still_unknown"]


def test_an_unregistered_worker_can_receive_money_with_no_role_record():
    rows = [mandate("mw", "worker"), spend("op", "mw", line_kind="sale", stage="collected", payer="x",
                                           relation="independent")]
    rows[1].pop("category")
    found = who_acted(cut_of(rows), "op")
    assert (found["result"], codes(found)) == ("resolved", ["no_role_record"])


def test_an_operation_set_aside_is_disputed_and_an_unknown_one_is_an_error():
    rows = [mandate("ma", "a"), spend("op", "ma"), {**spend("op", "ma", category="other"), "record_id": "again"}]
    assert who_acted(cut_of(rows), "op")["result"] == "disputed"
    with pytest.raises(KeyError, match="operation_not_found"):
        who_acted(cut_of(rows), "nothing")


# ------------------------------------------------------------------ history

def cap(units: int) -> dict[str, Any]:
    return {"amount": str(units), "asset": "USDC", "decimals": 6}


def test_history_is_in_order_and_names_what_each_start_changed():
    rows = [mandate("m1", "a", cap=cap(5)), mandate("m2", "a", cap=cap(5)), mandate("m3", "a", cap=cap(9)),
            link("1", "a", mandate="m1", valid_to=day(3)), link("2", "a", mandate="m2", valid_from=day(3)),
            link("3", "a", mandate="m3", valid_from=day(6)), link("4", "k", "signer", valid_from=day(7)),
            link("5", "p", "payout_beneficiary", valid_from=day(8), withdrawn_at=day(9)),
            link("6", "x", verification="failed")]
    found = changes(cut_of(rows))
    assert [(c["record_id"], c["label"]) for c in found] == [
        ("1", "first_role"), ("1", "role_ended"), ("2", "renewed"), ("3", "wider_authority"), ("4", "new_signer"),
        ("5", "new_payee"), ("5", "role_withdrawn")]
    assert [p["still_in_force"] for p in found[3]["previous"]] == [False, True]


def test_a_role_withdrawn_before_it_began_never_started():
    [found] = changes(cut_of([link("1", "a", valid_from=day(5), withdrawn_at=day(2))]))
    assert (found["change"], found["label"]) == ("withdrawn", "never_started")


def test_output_is_json_and_does_not_depend_on_input_order():
    rows = [*raw(), *SHARED, spend("op", "ma")]
    a, b = cut_of(rows), cut_of(rows[::-1])
    assert json.dumps([accounts(a, at=AT), changes(a), who_acted(a, "op")]) == json.dumps(
        [accounts(b, at=AT), changes(b), who_acted(b, "op")])


@pytest.mark.parametrize("amount, label", [("500", "renewed"), ("501", "wider_authority")])
def test_a_limit_written_with_other_decimals_is_compared_by_its_value(amount, label):
    rows = [mandate("m1", "a", cap=cap(5)), mandate("m2", "a", cap={"amount": amount, "asset": "USDC", "decimals": 8}),
            link("1", "a", mandate="m1"), link("2", "a", mandate="m2", valid_from=day(3))]
    assert [c["label"] for c in changes(cut_of(rows))][-1] == label


def test_the_same_address_on_another_network_is_another_account():
    rows = [mandate("ma", "a"), link("k", "a", "signer", mandate="ma", network="base")]

    def acted(network):
        cut = cut_of([*rows, spend("op", "ma", network=network)])
        step = next(s for s in explain(cut, "op")["steps"] if s["step"] == "account")
        seen_on = {a["network"]: (a["activity"], a["operations"]) for a in accounts(cut, at=AT)}
        return "account_role" in who_acted(cut, "op")["basis"], step["state"], seen_on

    assert acted("base") == (True, "observed", {"base": ("seen", ["op"])})
    assert acted(None) == (True, "observed", {"base": ("seen", ["op"])})  # the only network on record
    assert acted("ethereum") == (False, "unknown", {"base": ("not_seen", []), "ethereum": ("seen", ["op"])})
    rows.append(link("k2", "a", "signer", mandate="ma", network="ethereum"))
    assert acted("base")[:2] == (True, "observed") and acted(None)[:2] == (False, "unknown")


# ------------------------------------------------------------------ Solana, and a checkout with no chain at all

SOLANA = "solana:mainnet"


def solana_link(key: str, actor: str, role: str, account: str = "token-account") -> dict[str, Any]:
    return link(key, actor, role, account_ref=f"{SOLANA}:{account}", network=SOLANA)


def test_on_solana_the_fee_payer_and_the_token_account_are_never_the_agent():
    paid = {"account_ref": f"{SOLANA}:token-account", "network": SOLANA}
    rows = [mandate("ma", "a"), solana_link("fee", "relayer", "fee_sponsor"), solana_link("owner", "treasury", "beneficial_owner"),
            spend("x", "ma", **paid)]
    alone = who_acted(cut_of(rows), "x")
    assert alone["candidates"] == [] and "no_role_record" in codes(alone)  # who pays the fee says nothing about who spent
    backed = who_acted(cut_of([*rows, solana_link("authority", "a", "authorized_spender")]), "x")
    assert (backed["actor_ref"], backed["candidates"], "account_role" in backed["basis"]) == ("a", ["a"], True)


def test_a_card_checkout_reads_exactly_like_a_payment_on_a_chain():
    """The control: take the chain away and the money, the order and the customer must not change."""
    from intelligence.work_evidence.economics.engine import project
    from intelligence.work_evidence.economics.lenses import seller

    order = row("engagement", "o1", buyer="client", supplier="ma", ordered_at=day(1), delivered_at=day(3),
                acceptance="accepted", accepted_at=day(3))
    sale = row("line", "p", operation="p", line_kind="sale", stage="collected", mandate="ma", at=day(2), order="o1",
               payer="client", relation="independent", money={"amount": "500", "asset": "USD", "decimals": 2})
    chain = {"account_ref": f"{SOLANA}:token-account", "network": SOLANA}
    card, coin = (cut_of([mandate("ma", "a"), order, {**sale, **more}]) for more in ({}, chain))
    assert project(card)["views"] == project(coin)["views"]
    assert seller(card, "mandate/ma", now=AT)["orders"] == seller(coin, "mandate/ma", now=AT)["orders"]
    acted = who_acted(card, "p")
    assert (acted["actor_ref"], codes(acted)) == ("a", ["no_account"])

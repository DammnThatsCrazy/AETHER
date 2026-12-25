"""Who held which role on an account, and what that supports (EC-03).

An account is one ``account_ref`` on one network. Nothing here joins two
accounts: not the same address on another chain, not a rotated signer, not a
common funder. References are compared exactly as they were sent, because some
networks treat upper and lower case as different addresses.

A role says what an actor could do. It never says what the actor did, so an
account link alone never names who made a payment.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable, Optional

from ..contracts import iso, parse_time
from .contracts import SUPPORTED, AccountLink, Line, Mandate
from .engine import Cut

SPEND_ROLES = frozenset({"signer", "authorized_spender", "custodian"})
INCOMING = frozenset({"sale", "seed", "debt", "subsidy"})
_WIDER = SPEND_ROLES | {"recovery_admin"}

# question → its sentence and the roles that answer it
QUESTIONS: dict[str, tuple[str, frozenset[str]]] = {
    "created_by": ("Who created it?", frozenset({"creator"})),
    "can_spend": ("Who can spend?", SPEND_ROLES),
    "can_change_rules": ("Who can change the rules?", frozenset({"recovery_admin", "custodian"})),
    "supplies_value": ("Who supplies value?", frozenset({"payer", "fee_sponsor"})),
    "accountable": ("Who is accountable?", frozenset({"beneficial_owner"})),
}
REASONS: dict[str, str] = {
    "no_record": "No record answers this.",
    "not_in_force": "A record named someone, but the role was not in force at this time.",
    "nobody_named": "The role is known to exist. No record names who holds it.",
    "only_claimed": "Someone is named, but only by a claim that no provider has confirmed.",
    "registry_only": "Only a registry entry names someone. A registry lists a recipient. It does not show control.",
    "disputed": "The records disagree.",
}
# proof → what the record lets a reader say, and what it leaves open
STATEMENTS: dict[str, tuple[str, str]] = {
    "registry_entry": ("A registration listed this recipient during this interval.",
                       "Whether it operates, who controls it, what it spends and what it sells."),
    "wallet_challenge": ("The account answered a fresh challenge at this time.",
                         "Whether anyone else holds control, who the human owner is, and any transaction."),
    "provider_record": ("The provider recorded this role for this interval.",
                        "Whether the role was used for any one payment."),
    "onchain_policy": ("The account's own rules gave this role during this interval.",
                       "Who chose each action, and who is behind the key."),
    "tenant_declared": ("The tenant stated this role for this interval.",
                        "Whether the provider or the account's own rules agree."),
}


def ended_at(link: AccountLink) -> Optional[tuple[datetime, str]]:
    """When the role ended and how, whichever came first."""
    known = ((link.withdrawn_at, "withdrawn"), (link.valid_to, "expired"))
    ends = [(parse_time(t, "end"), how) for t, how in known if t]
    return min(ends, key=lambda x: (x[0], x[1] != "withdrawn")) if ends else None


def mandate_state(mandate: Optional[Mandate], at: datetime) -> str:
    """``in_force``, ``ended``, ``not_started``, or ``unknown`` when no supported record gives the mandate."""
    if mandate is None or mandate.verification not in SUPPORTED:
        return "unknown"
    if parse_time(mandate.valid_from, "from") > at:
        return "not_started"
    ends = (mandate.valid_to, mandate.revoked_at, mandate.credential_expires_at)
    return "ended" if any(t and parse_time(t, "end") <= at for t in ends) else "in_force"


def _contradicts(cut: Cut, link: AccountLink) -> Optional[str]:
    if link.verification == "failed":
        return "failed_verification"
    mandate = cut.mandates.get(link.mandate or "")
    if mandate and link.actor_ref and mandate.actor_ref != link.actor_ref:
        return "actor_differs_from_mandate"
    return None


def link_state(cut: Cut, link: AccountLink, at: datetime) -> tuple[str, Optional[str]]:
    """The role's state at ``at``, with a reason when the mandate or a conflict decided it."""
    conflict = _contradicts(cut, link)
    if conflict:
        return "disputed", conflict
    if parse_time(link.valid_from, "from") > at:
        return "not_started", None
    end = ended_at(link)
    if end and end[0] <= at:
        return end[1], None
    mandate = cut.mandates.get(link.mandate or "")
    # A spender's right comes from the mandate. A key or an owner may outlive it.
    right = mandate_state(mandate, at) if link.role == "authorized_spender" else None
    if right == "ended":
        return "expired", "mandate_ended"
    if right == "not_started":
        return "not_started", "mandate_not_started"
    return "active", None


def _kind(cut: Cut, link: AccountLink) -> str:
    """Human or agent, only as a mandate states it."""
    kinds = {m.actor_kind for key, m in cut.mandates.items()
             if m.actor_ref == link.actor_ref and link.mandate in (None, key) and m.verification in SUPPORTED}
    return kinds.pop() if len(kinds) == 1 else "unknown"


def _role(cut: Cut, link: AccountLink, at: datetime) -> dict[str, Any]:
    state, reason = link_state(cut, link, at)
    said, unknown = STATEMENTS[link.proof]
    if link.verification not in SUPPORTED:
        said = "This role is only claimed." if state != "disputed" else "This role is disputed."
    return {
        "record_id": link.record_id, "role": link.role, "actor_ref": link.actor_ref, "actor_kind": _kind(cut, link),
        "mandate": link.mandate,
        "mandate_state": mandate_state(cut.mandates.get(link.mandate), at) if link.mandate else None,
        "valid_from": link.valid_from, "valid_to": link.valid_to, "withdrawn_at": link.withdrawn_at,
        "proof": link.proof, "verification": link.verification, "source_system": link.source_system,
        "source_ref": link.source_ref, "state": state, "state_reason": reason,
        "permitted_statement": said, "still_unknown": unknown,
    }


def _answer(name: str, roles: list[dict[str, Any]]) -> dict[str, Any]:
    question, wanted = QUESTIONS[name]
    held = [r for r in roles if r["role"] in wanted]
    # Creating an account is a past event, so it stays true after the record's interval ends.
    current = {"active", "expired"} if name == "created_by" else {"active"}
    live = [r for r in held if r["state"] in current]
    named = [r for r in live if r["actor_ref"]]
    proven = [r for r in named if r["verification"] in SUPPORTED]
    good = [r for r in proven if r["proof"] != "registry_entry"]
    reason = (None if good else "no_record" if not held else "registry_only" if proven else "only_claimed" if named
              else "nobody_named" if live else "disputed" if any(r["state"] == "disputed" for r in held)
              else "not_in_force")
    return {
        "question": question, "state": "answered" if good else "unknown",
        "answers": [{k: r[k] for k in ("actor_ref", "actor_kind", "role", "proof", "record_id")} for r in good],
        "claimed": [{k: r[k] for k in ("actor_ref", "role", "proof", "record_id")} for r in named if r not in good],
        "reason": reason, "text": REASONS[reason] if reason else None,
    }


def accounts(cut: Cut, *, at: datetime) -> list[dict[str, Any]]:
    """Every account with each role held on it, and what is known about its control at ``at``.

    An account that a line or a balance names, and no role record covers, is listed
    with every question unknown, and with a network only if a line names one.
    """
    links: dict[tuple[str, str], list[AccountLink]] = defaultdict(list)
    for link in cut.account_links:
        links[(link.account_ref, link.network)].append(link)
    used: dict[str, list[tuple[Optional[str], str]]] = defaultdict(list)
    for line in cut.lines:
        if line.record.account_ref and line.moved_at <= at:
            used[line.record.account_ref].append((line.record.network, line.operation))
    balanced = {b.account_ref for b in cut.balances if parse_time(b.at, "at") <= at}
    seen = set(used) | balanced
    held = set(links) | {(ref, name) for ref, uses in used.items() for name, _ in uses if name}
    networks: dict[str, set[str]] = defaultdict(set)
    for ref, name in held:
        networks[ref].add(name)
    keys: list[tuple[str, Optional[str]]] = [*sorted(held), *((ref, None) for ref in sorted(seen - set(networks)))]
    out = []
    for ref, network in keys:
        rows = links.get((ref, network), []) if network is not None else []
        roles = [_role(cut, x, at) for x in sorted(rows, key=lambda x: (parse_time(x.valid_from, "from"), x.record_id))]
        spenders = sorted({r["actor_ref"] for r in roles
                           if r["role"] in SPEND_ROLES and r["state"] == "active" and r["actor_ref"]})
        # With two networks, a line that names none cannot say which account it used, and neither can a balance.
        several = len(networks[ref]) > 1
        named = [op for name, op in used[ref] if name == network or (name is None and not several)]
        unplaced = several and (ref in balanced or any(name is None for name, _ in used[ref]))
        activity = "seen" if named or (ref in seen and not several) else "unknown" if unplaced else "not_seen"
        out.append({
            "account_ref": ref, "network": network, "roles": roles,
            "actors": sorted({r["actor_ref"] for r in roles if r["actor_ref"]}),
            "shared": len(spenders) > 1, "shared_by": spenders if len(spenders) > 1 else [],
            "questions": {name: _answer(name, roles) for name in QUESTIONS},
            "activity": activity, "operations": named,
            "statement": _account_text(roles, spenders, activity),
        })
    return out


def _account_text(roles: list[dict[str, Any]], spenders: list[str], activity: str) -> str:
    if not roles:
        return "Observed account. The actor is unknown."
    if len(spenders) > 1:
        return "Several actors can use this account. The account alone does not show who made a payment."
    if activity == "not_seen":
        return "Roles are recorded, and no movement has been seen. The account may not exist on the network yet."
    return "Each role holds only for its own interval."


# ------------------------------------------------------------------ one operation

_ACTED: dict[str, tuple[str, str]] = {
    "resolved": ("The records place this operation with {actor}, within the evidence shown.",
                 "Who chose the action, and who owns the money in the end."),
    "earned": ("This job produced a received payment for {actor}, subject to adjustments.",
               "The net income, until the costs are covered."),
    "shared_account": ("Several actors could use this account at that time.",
                       "Which of them made this payment."),
    "unknown": ("The operation is recorded. The actor is unknown.",
                "Who acted, and under which permission."),
    "disputed": ("The records disagree about this operation.",
                 "Who acted, until the records agree."),
}
MISSING: dict[str, str] = {
    "operation_set_aside": "This operation was set aside because its records disagree or do not add up.",
    "line_only_claimed": "The operation is only claimed. No provider has reported it.",
    "mandate_not_supported": "The mandate that names the actor is only claimed or did not pass its check.",
    "order_names_another_actor": "The order names a different actor.",
    "link_names_another_actor": "The account record for this mandate names a different actor.",
    "actor_has_no_role": "Others held a role on the account at that time. This actor did not.",
    "role_ended": "This actor's role on the account had ended by then.",
    "no_role_record": "No record shows this actor's role on the account at that time.",
    "network_not_known": "The account is recorded on more than one network, and the line does not say which.",
    "no_account": "The line names no account.",
}


def _order_actor(cut: Cut, line: Any) -> Optional[str]:
    """The actor a supported order names for this mandate's side of it."""
    order = cut.engagements.get(line.order or "")
    if order is None or order.verification not in SUPPORTED:
        return None
    return (order.executed_by if order.supplier == line.mandate
            else order.commissioned_by if order.buyer == line.mandate else None)


def links_for(cut: Cut, line: Line) -> list[AccountLink]:
    """The roles recorded on the account a line used. The same address on another network is another account."""
    return [x for x in cut.account_links if line.account_ref and x.account_ref == line.account_ref
            and line.network in (None, x.network)]


def who_acted(cut: Cut, operation: str) -> dict[str, Any]:
    """Which actor the evidence supports for one operation. Raises ``KeyError`` when there is no such operation."""
    found = cut.by_operation().get(operation)
    if found is None:
        aside = [q for q in cut.quarantined if q["operation"] == operation]
        if not aside:
            raise KeyError("operation_not_found")
        return _acted(operation, "disputed", ["operation_set_aside"], mandate=aside[0]["mandate"],
                      evidence=sorted(q["record_id"] for q in aside))
    line, at = found.record, found.at
    mandate = cut.mandates[line.mandate]
    actor, incoming = mandate.actor_ref, line.line_kind in INCOMING
    roles = SPEND_ROLES | {"payout_beneficiary"} if incoming else SPEND_ROLES
    links = links_for(cut, line)
    mixed = len({x.network for x in links}) > 1
    # Every named holder stays a candidate. Only a supported role can back the actor.
    in_force = [] if mixed else [x for x in links if x.role in roles and x.actor_ref
                                 and link_state(cut, x, at)[0] == "active"]
    candidates = sorted({str(x.actor_ref) for x in in_force})
    own = [x for x in links if x.actor_ref == actor and x.role in roles and x.mandate in (None, line.mandate)
           and x.verification in SUPPORTED and x.proof != "registry_entry"]
    backed = [x for x in in_force if x in own]
    ended = any(link_state(cut, x, at)[0] in ("expired", "withdrawn") for x in own)
    named = _order_actor(cut, line)
    conflicts = [code for code, bad in (
        ("order_names_another_actor", named is not None and named not in (actor, line.mandate)),
        ("link_names_another_actor", any(x.mandate == line.mandate and x.actor_ref not in (None, actor)
                                         and x.verification in SUPPORTED for x in links)),
    ) if bad]
    missing = [code for code, gap in (
        ("line_only_claimed", not found.proven),
        ("mandate_not_supported", mandate.verification not in SUPPORTED and named != actor),
    ) if gap]
    account_gap = next((code for code, gap in (
        ("no_account", not line.account_ref), ("network_not_known", mixed), (None, bool(backed)), ("role_ended", ended),
        ("actor_has_no_role", bool(candidates) and actor not in candidates)) if gap), "no_role_record")
    if conflicts:
        result = "disputed"
    elif missing:
        result = "shared_account" if len(candidates) > 1 else "unknown"
    elif account_gap == "actor_has_no_role" and not incoming:
        result = "unknown"
    else:
        result = "resolved"
    basis = [name for name, used in (
        ("mandate", mandate.verification in SUPPORTED), ("order", named in (actor, line.mandate)),
        ("account_role", bool(backed))) if used]
    order = cut.engagements.get(line.order or "")
    earned = (result == "resolved" and line.line_kind == "sale" and line.stage == "collected" and order is not None
              and order.acceptance == "accepted" and order.verification in SUPPORTED)
    return _acted(
        operation, result, [*conflicts, *missing, *([account_gap] if account_gap else [])],
        actor=actor, actor_kind=mandate.actor_kind, mandate=line.mandate, at=iso(at), account_ref=line.account_ref,
        candidates=candidates, authority=mandate_state(mandate, at), basis=basis, evidence=list(found.reports),
        text="earned" if earned else result)


def _acted(operation: str, result: str, missing: list[str], *, mandate: str, evidence: list[str],
           actor: Optional[str] = None, actor_kind: str = "unknown", at: Optional[str] = None,
           account_ref: Optional[str] = None, candidates: Iterable[str] = (), authority: str = "unknown",
           basis: Iterable[str] = (), text: Optional[str] = None) -> dict[str, Any]:
    resolved = result == "resolved"
    said, unknown = _ACTED[text or result]
    return {
        "operation": operation, "result": result, "actor_ref": actor if resolved else None,
        "actor_kind": actor_kind if resolved else "unknown", "mandate": mandate, "at": at,
        "account_ref": account_ref, "candidates": list(candidates), "authority": authority,
        "basis": list(basis) if resolved else [], "evidence": evidence,
        "missing": [{"code": code, "text": MISSING[code]} for code in missing],
        "permitted_statement": said.format(actor=actor), "still_unknown": unknown,
    }


# ------------------------------------------------------------------ history

def _cap(cut: Cut, link: AccountLink) -> Any:
    mandate = cut.mandates.get(link.mandate or "")
    return mandate.cap if mandate else None


def _label(cut: Cut, link: AccountLink, before: list[AccountLink]) -> str:
    """What a new role means, given the roles that started earlier on the same account."""
    if not before:
        return "first_role"
    same = [x for x in before if x.role == link.role and x.actor_ref == link.actor_ref and link.actor_ref]
    if same:
        old, new = _cap(cut, same[-1]), _cap(cut, link)
        comparable = old and new and old.asset == new.asset
        return "wider_authority" if comparable and new.exact > old.exact and link.role in _WIDER else "renewed"
    if link.role == "payout_beneficiary":
        return "new_payee"
    return "new_signer" if link.role == "signer" else "wider_authority" if link.role in _WIDER else "new_role"


def changes(cut: Cut) -> list[dict[str, Any]]:
    """Every start, end and withdrawal of a role, in the order it took effect.

    ``previous`` names the holders of the same role on the same account whose role
    began earlier, and says whether each was still in force. Records that failed
    their check are left out.
    """
    out: list[tuple[datetime, int, str, dict[str, Any]]] = []
    links = sorted((x for x in cut.account_links if x.verification != "failed"),
                   key=lambda x: (parse_time(x.valid_from, "from"), x.record_id))
    for link in links:
        start, end = parse_time(link.valid_from, "from"), ended_at(link)
        before = [x for x in links if (x.account_ref, x.network) == (link.account_ref, link.network)
                  and parse_time(x.valid_from, "from") < start]
        row = {"account_ref": link.account_ref, "network": link.network, "role": link.role,
               "actor_ref": link.actor_ref, "mandate": link.mandate, "record_id": link.record_id,
               "proof": link.proof, "verification": link.verification}
        previous = []
        for x in before:
            if x.role == link.role:
                stop = ended_at(x)
                previous.append({"record_id": x.record_id, "actor_ref": x.actor_ref, "verification": x.verification,
                                 "still_in_force": stop is None or stop[0] > start})
        # A role withdrawn before it began never took effect.
        if end and end[0] <= start:
            out.append((end[0], 0, link.record_id, {"at": iso(end[0]), "change": "withdrawn",
                                                    "label": "never_started", **row, "previous": []}))
            continue
        out.append((start, 1, link.record_id, {"at": iso(start), "change": "started",
                                               "label": _label(cut, link, before), **row, "previous": previous}))
        if end:
            out.append((end[0], 0, link.record_id, {
                "at": iso(end[0]), "change": "ended" if end[1] == "expired" else "withdrawn",
                "label": "role_ended" if end[1] == "expired" else "role_withdrawn", **row, "previous": []}))
    return [row for _, _, _, row in sorted(out, key=lambda x: x[:3])]


__all__ = ["INCOMING", "MISSING", "QUESTIONS", "REASONS", "SPEND_ROLES", "STATEMENTS", "accounts", "changes",
           "ended_at", "link_state", "mandate_state", "who_acted"]

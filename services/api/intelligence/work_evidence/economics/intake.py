"""Read what Aether already holds into the ledger (EC-02, EC-03, EC-04, EC-05, EC-07).

Permissions, attempts, case costs, AI calls, linked accounts, order payments and x402 receipts
already sit in other parts of the platform. This turns each into the same
record a tenant could have sent, joined only on exact ids: a grant, an attempt,
a task, an order or an account. Whatever cannot be joined is skipped, with a
reason, and nothing is guessed.

A source keeps its own grade. A calculated price is an estimate, a sandbox
payment is no payment, and a payer's independence stays unknown until the
tenant says otherwise.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Collection, Iterable, Mapping, Optional

from ..contracts import ContractError, parse_time
from .contracts import SUPPORTED, not_on, parse_record

SYSTEM = "aether_work_evidence"
AI_SYSTEM = "aether_ai_calls"
LINK_SYSTEM = "aether_account_links"
REASON = "The source record changed."
DOUBTED = "The source no longer stands behind this payment, so it is only a claim."
RESTATED = "A newer figure replaces this cost, so it stays only as an estimate."
MAX_DIGITS = 78  # as many as the largest amount a record can hold
MAX_SHOWN = 20
SKIPPED: dict[str, str] = {
    "no_permission_named": "It names no permission, so it cannot be tied to a job.",
    "permission_not_held": "It names a permission that is not on record.",
    "several_permissions": "Its task ran under more than one permission.",
    "no_order_recorded": "No order in the ledger has this reference.",
    "order_not_sold_here": "The order was not sold by a recorded permission.",
    "source_disagrees": "The source itself reports a conflict on this order.",
    "not_final": "The payment is not final.",
    "test_payment": "This was a sandbox payment.",
    "no_account_match": "Neither account belongs to a recorded permission.",
    "several_account_matches": "An account belongs to more than one permission.",
    "not_an_agents_account": "It belongs to someone who holds no recorded permission, so it stays out.",
    "link_ended": "The link was ended before it came in.",
    "no_known_cost": "The source does not know the cost.",
    "already_reported": "Another record already reports the same cost.",
    "held_from_another_source": "The ledger already has this record or evidence from another source.",
    "past_retention": "It is older than the time you keep records for.",
    "withdrawn": "You took this record out.",
    "needs_review": "What you added to this record no longer fits what the source says.",
    "unreadable": "A required field is missing or cannot be read.",
}
# The case cost kinds, as ledger categories.
_CATEGORY = {"model": "model", "tool": "tools", "retry": "model", "reviewer": "labor", "marketplace_fee": "fees",
             "settlement": "fees"}


@dataclass
class Sources:
    grants: list[Mapping[str, Any]] = field(default_factory=list)
    attempts: list[Mapping[str, Any]] = field(default_factory=list)
    costs: list[Mapping[str, Any]] = field(default_factory=list)
    ai_calls: list[Mapping[str, Any]] = field(default_factory=list)
    orders: list[Mapping[str, Any]] = field(default_factory=list)
    x402: list[Mapping[str, Any]] = field(default_factory=list)
    accounts: list[Mapping[str, Any]] = field(default_factory=list)  # each with ``proven``: its proof is still good
    aliases: list[Mapping[str, Any]] = field(default_factory=list)  # agent ids that the platform bound to each other


@dataclass
class Plan:
    records: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    restated: list[dict[str, Any]] = field(default_factory=list)  # held costs that count for nothing now
    doubted: list[dict[str, Any]] = field(default_factory=list)  # held payments the source no longer confirms
    held: Mapping[tuple[str, str], Mapping[str, Any]] = field(default_factory=dict)
    withdrawn: Collection[str] = ()
    before: Optional[datetime] = None  # nothing older than this may come in

    def replaced(self, record_id: str, system: str) -> None:
        """Keep a cost that intake stored earlier as an estimate, which is never counted as spending."""
        old = self.held.get(("line", record_id))
        if old and old["source_system"] == system and old["stage"] != "estimated":
            self.restated.append({**{k: v for k, v in old.items() if v is not None}, "stage": "estimated"})

    def doubt(self, record_id: str) -> None:
        """Keep a payment that intake stored earlier as a claim, which is shown and never counted as earned."""
        old = self.held.get(("line", record_id))
        if old and old["verification"] in SUPPORTED and all(x["record_id"] != record_id for x in self.doubted):
            self.doubted.append({**{k: v for k, v in old.items() if v is not None}, "verification": "claimed"})

    def skip(self, source: str, ref: Any, reason: str) -> None:
        self.skipped.append({"source": source, "ref": str(ref), "reason": reason})

    def show(self) -> dict[str, Any]:
        counts = Counter((s["source"], s["reason"]) for s in self.skipped)
        return {
            "records": len(self.records), "restated": len(self.restated), "doubted": len(self.doubted),
            "by_kind": dict(sorted(Counter(r["kind"] for r in self.records).items())),
            "skipped": [{"source": source, "reason": reason, "count": n, "text": SKIPPED[reason],
                         "refs": sorted(s["ref"] for s in self.skipped
                                        if (s["source"], s["reason"]) == (source, reason))[:MAX_SHOWN]}
                        for (source, reason), n in sorted(counts.items())]}


def money(value: Any, asset: Any, least: int = 2) -> dict[str, Any]:
    """An exact decimal as an atomic amount. Never rounds."""
    exact = Decimal(str(value))
    if not exact.is_finite() or exact < 0 or not asset:
        raise ValueError("not an amount")
    # Digits and exponent, because Decimal arithmetic rounds to its context.
    _, parts, exponent = exact.as_tuple()
    digits, power = "".join(map(str, parts)).lstrip("0"), int(exponent)
    if len(digits) + max(power, 0) > MAX_DIGITS:
        raise ValueError("not an amount")
    whole = digits.rstrip("0")
    power = power + len(digits) - len(whole) if whole else 0
    places = max(least, -power)
    return {"amount": (whole + "0" * (places + power)) if whole else "0",
            "asset": str(asset).upper() if len(str(asset)) <= 5 else str(asset),
            "decimals": places}


def plan(sources: Sources, held: Iterable[Mapping[str, Any]], *, organization: str,
         withdrawn: Collection[str] = (), before: Optional[datetime] = None) -> Plan:
    """The records these sources support, next to what the ledger already holds (``held`` rows)."""
    bodies = [r["body"] for r in held if r.get("body")]
    out = Plan(held={(b["kind"], b["record_id"]): b for b in bodies}, withdrawn=withdrawn, before=before)
    _permissions(out, sources, organization)
    by_attempt = {str(a["attempt_id"]): a for a in sources.attempts}
    mandates = {r["record_id"] for r in out.records} | {b["record_id"] for b in bodies if b["kind"] == "mandate"}
    told = _case_costs(out, sources, by_attempt, mandates)
    _ai_calls(out, sources, mandates, told)
    _orders(out, sources, bodies)
    _accounts(out, sources, bodies)
    # What came in now replaces what was held, so a link that has just ended names nobody.
    _x402(out, sources, list({(b["kind"], b["record_id"]): b for b in [*bodies, *out.records]}.values()))
    out.records = _not_held(out)
    sent = {r["record_id"] for r in out.records}  # another ledger may still confirm the same payment
    out.doubted = [r for r in out.doubted if r["record_id"] not in sent]
    return out


def _add(out: Plan, source: str, ref: Any, **record: Any) -> bool:
    """Keep the record only if the ledger would accept it and the tenant did not delete it or let it expire."""
    try:
        clean = {k: v for k, v in record.items() if v is not None}
        parse_record(clean)
        name = (clean["kind"], clean["record_id"])
        reason = ("withdrawn" if "|".join(name) in out.withdrawn
                  else "past_retention" if name not in out.held and _expired(clean, out.before) else None)
        if reason:
            out.skip(source, ref, reason)
            return False
        out.records.append(clean)
        return True
    except ContractError:
        out.skip(source, ref, "unreadable")
        return False


def _expired(record: Mapping[str, Any], before: Optional[datetime]) -> bool:
    """Whether the fact is older than ``before``. A permission that is still in force is a fact of today."""
    ends = [record.get(f) for f in ("valid_to", "revoked_at")] if record["kind"] == "mandate" else (
        [record.get("withdrawn_at")] if record["kind"] == "account_link" else [record["at"]])
    return before is not None and any(parse_time(t, "at") < before for t in ends if t)


def _permissions(out: Plan, sources: Sources, organization: str) -> None:
    deployed: dict[str, set[str]] = defaultdict(set)
    for a in sources.attempts:
        if a.get("grant_id") and a.get("deployment_ref"):
            deployed[a["grant_id"]].add(a["deployment_ref"])
    for g in sources.grants:
        key = g["grant_id"]
        runs = deployed.get(key, set())
        _add(out, "grants", key, kind="mandate", record_id=key, source_system=SYSTEM, source_ref=f"grant:{key}",
             # A grant that names no source is the tenant's word, so it stays a claim.
             verification="provider_reported" if g.get("source_ref") else "claimed",
             actor_ref=g.get("grantee_agent_ref"), actor_kind="agent", organization=organization,
             valid_from=g.get("issued_at"), valid_to=g.get("expires_at"), revoked_at=g.get("revoked_at"),
             parent_mandate=g.get("parent_grant_id"), grant_id=key, policy_version=g.get("policy_version"),
             deployment_ref=next(iter(runs)) if len(runs) == 1 else None)


def _proof(cost: Mapping[str, Any]) -> str:
    """One transaction can hold a charge and its fee, so the transaction alone does not name a cost.

    The same kind of cost on the same transaction and source is one cost told twice, and stays one.
    """
    if not cost.get("tx_ref"):
        return f"cost:{cost['cost_id']}"
    return ":".join(str(x) for x in (cost["tx_ref"], cost["kind"], cost.get("source_ref")) if x)


def _case_costs(out: Plan, sources: Sources, by_attempt: Mapping[str, Mapping[str, Any]],
                mandates: set[str]) -> set[str]:
    """Costs reported on a case. Returns the grants' tasks whose model cost is already told."""
    told: set[str] = set()
    for c in sources.costs:
        key, attempt = c["cost_id"], by_attempt.get(str(c.get("attempt_id")), {})
        grant = attempt.get("grant_id")
        if grant is None or grant not in mandates:
            out.skip("case_costs", key, "no_permission_named" if grant is None else "permission_not_held")
            continue
        try:
            amount = money(c["amount"], c["asset"])
        except (InvalidOperation, ValueError, KeyError):
            out.skip("case_costs", key, "unreadable")
            continue
        if amount["amount"] == "0":
            out.replaced(f"cost:{key}", SYSTEM)
            continue
        stage = c.get("stage") or "incurred"
        kept = _add(
            out, "case_costs", key, kind="line", record_id=f"cost:{key}", operation=f"cost:{key}", line_kind="cost",
            stage=stage, source_system=SYSTEM, source_ref=_proof(c),
            verification=c.get("verification") or "claimed", mandate=grant, at=c.get("at"), money=amount,
            category=_CATEGORY.get(c["kind"], c["kind"]), network=c.get("network"), task_ref=attempt.get("task_ref"))
        # An estimate, or a report that failed its check, is not spending and must not replace a bill.
        if kept and c["kind"] in ("model", "retry") and stage != "estimated" and c.get("verification") != "failed":
            told |= {str(attempt[f]) for f in ("task_ref", "trace_id") if attempt.get(f)}
    return told


def _ai_calls(out: Plan, sources: Sources, mandates: set[str], told: set[str]) -> None:
    grants: dict[str, set[str]] = defaultdict(set)
    for a in sources.attempts:
        for name in ("task_ref", "trace_id"):
            if a.get(name) and a.get("grant_id"):
                grants[str(a[name])].add(a["grant_id"])
    for f in sources.ai_calls:
        key = f["invocation_id"]
        names = {str(f[n]) for n in ("task_id", "trace_id") if f.get(n)}
        if names & told:
            out.replaced(f"ai:{key}", AI_SYSTEM)
        found = set().union(*(grants.get(n, set()) for n in names)) if names else set()
        reason = ("no_permission_named" if not found else "several_permissions" if len(found) > 1
                  else "permission_not_held" if not found <= mandates else "already_reported" if names & told
                  else "no_known_cost" if f.get("selected_cost") is None else None)
        if reason:
            out.skip("ai_calls", key, reason)
            continue
        try:
            amount = money(f["selected_cost"], f.get("currency"))
        except (InvalidOperation, ValueError):
            out.skip("ai_calls", key, "unreadable")
            continue
        if amount["amount"] == "0":
            out.replaced(f"ai:{key}", AI_SYSTEM)
            continue
        real = f.get("cost_basis") in ("billed", "provider_reported")
        _add(out, "ai_calls", key, kind="line", record_id=f"ai:{key}", operation=f"ai:{key}", line_kind="cost",
             stage="incurred" if real else "estimated", source_system=AI_SYSTEM, source_ref=f"ai:{key}",
             verification="provider_reported" if real else "claimed", mandate=next(iter(found)),
             at=f.get("observed_at"), money=amount, category="model", task_ref=f.get("task_id"))


def _orders(out: Plan, sources: Sources, bodies: list[Mapping[str, Any]]) -> None:
    """Payments and refunds on an order that a recorded permission sold."""
    sold = {b["record_id"]: b for b in bodies if b["kind"] == "engagement"}
    mandates = {b["record_id"] for b in bodies if b["kind"] == "mandate"}
    for ledger in sources.orders:
        ref = ledger.get("commerceOrderRef")
        order = sold.get(str(ref))
        reason = ("no_order_recorded" if order is None else "order_not_sold_here" if order["supplier"] not in mandates
                  else "source_disagrees" if ledger.get("conflictReason") else None)
        if reason or order is None:
            out.skip("orders", ref, reason or "no_order_recorded")
            if ledger.get("conflictReason"):
                _doubt_order(out, ledger)
            continue
        for p in (ledger.get("payments") or {}).values():
            key = f"{p.get('provider')}:{p.get('providerPaymentId')}"
            if p.get("status") != "completed":
                out.skip("orders", key, "not_final")
                out.doubt(f"pay:{key}")
                continue
            _paid(out, key, order["supplier"], p, line_kind="sale", payer=order["buyer"], relation="unknown", order=ref)
        for a in (ledger.get("adjustments") or {}).values():
            _paid(out, f"{a.get('provider')}:{a.get('adjustmentId')}", order["supplier"], a, line_kind="refund",
                  original=f"{a.get('provider')}:{a.get('reversesPaymentId')}")


def _doubt_order(out: Plan, ledger: Mapping[str, Any]) -> None:
    """The source disagrees with itself on this order, so what came in from it earlier is no longer settled."""
    paid = {f"{p.get('provider')}:{p.get('providerPaymentId')}" for p in (ledger.get("payments") or {}).values()}
    ours = [b for (kind, name), b in out.held.items() if kind == "line" and name.startswith("pay:")]
    paid |= {b["operation"] for b in ours if b.get("order") == str(ledger.get("commerceOrderRef"))}
    for b in ours:
        if b["operation"] in paid or b.get("original") in paid:
            out.doubt(b["record_id"])


def _paid(out: Plan, key: str, seller: str, fact: Mapping[str, Any], **fields: Any) -> None:
    try:
        amount = money(fact["amount"], fact["currency"])
    except (InvalidOperation, ValueError, KeyError):
        out.skip("orders", key, "unreadable")
        return
    _add(out, "orders", key, kind="line", record_id=f"pay:{key}", operation=key, stage="collected",
         source_system=fact.get("provider"), source_ref=fact.get("providerPaymentId") or fact.get("adjustmentId"),
         verification="provider_reported", mandate=seller, at=fact.get("occurredAt"), money=amount, **fields)


# How the owner of an account showed that it is theirs: role, proof and grade. A signature shows control of a key.
_SHOWN_BY = {"wallet_proof": ("signer", "wallet_challenge", "verified"),
             "read_only_api_key": ("beneficial_owner", "provider_record", "provider_reported"),
             "oauth": ("beneficial_owner", "provider_record", "provider_reported"),
             "tenant_push": ("beneficial_owner", "tenant_declared", "claimed")}


def _accounts(out: Plan, sources: Sources, bodies: list[Mapping[str, Any]]) -> None:
    """Accounts people linked elsewhere in Aether, for the agents on record only.

    Most linked accounts are customers' own. Those never enter this ledger, and the skip names no account.
    """
    actors = {b["actor_ref"] for b in [*bodies, *out.records] if b["kind"] == "mandate"}
    known: dict[str, set[str]] = defaultdict(set)
    for a in sources.aliases:
        for one, other in ((a["source_agent_ref"], a["canonical_agent_entity_id"]),
                           (a["canonical_agent_entity_id"], a["source_agent_ref"])):
            if other in actors:
                known[one].add(other)
    for x in sources.accounts:
        key, who = x["link_id"], {x["subject_id"]} & actors or known.get(x["subject_id"], set())
        held, ended = out.held.get(("account_link", key)), x.get("revoked_at") or x.get("disconnected_at")
        if len(who) != 1 or x["method"] not in _SHOWN_BY or (ended and not held):
            out.skip("accounts", key, "not_an_agents_account" if len(who) != 1 else "link_ended" if ended else "unreadable")
            continue
        role, proof, grade = _SHOWN_BY[x["method"]]
        if ended and held:
            grade = held["verification"]  # it was as good as this while it lasted
        elif role == "signer" and not x.get("proven"):
            grade = "claimed"
        network = x.get("chain_namespace") or x["venue"]
        _add(out, "accounts", key, kind="account_link", record_id=key, source_system=LINK_SYSTEM, source_ref=key,
             verification=grade, account_ref=f"{network}:{x['account_ref']}", network=network, role=role, proof=proof,
             actor_ref=next(iter(who)), valid_from=x.get("linked_at"), withdrawn_at=ended)


def _x402(out: Plan, sources: Sources, bodies: list[Mapping[str, Any]]) -> None:
    """A verified receipt, tied by the exact account that paid or was paid."""
    links = [b for b in bodies if b["kind"] == "account_link" and b["verification"] in SUPPORTED
             and (b.get("mandate") or b.get("actor_ref"))]
    jobs = [b for b in bodies if b["kind"] == "mandate"]
    for r in sources.x402:
        key = r["receipt_id"]
        if not r.get("verified") or not r.get("verified_at"):
            out.skip("x402", key, "not_final")
            out.doubt(f"x402:{key}")
            continue
        if r.get("environment") != "live":
            out.skip("x402", key, "test_payment")
            continue
        at, network = parse_time(r["verified_at"], "at"), str(r["chain"])
        paid = _holders(links, jobs, network, r["payer"], at, {"signer", "authorized_spender", "payer"})
        got = _holders(links, jobs, network, r["recipient"], at, {"payout_beneficiary", "beneficial_owner"})
        if len(paid) > 1 or len(got) > 1 or not (paid or got):
            out.skip("x402", key, "several_account_matches" if paid or got else "no_account_match")
            continue
        try:
            amount = money(str(r["amount_usd"]), "USD")
        except (InvalidOperation, ValueError):
            out.skip("x402", key, "unreadable")
            continue
        common = {"kind": "line", "record_id": f"x402:{key}", "operation": f"{network}:{r['tx_hash']}",
                  "source_system": "x402", "source_ref": r["tx_hash"], "verification": "verified",
                  "at": r["verified_at"], "money": amount, "network": network}
        if paid and got and paid != got:
            _add(out, "x402", key, **common, line_kind="hire", stage="settled", mandate=paid.pop(), supplier=got.pop(),
                 account_ref=f"{network}:{r['payer']}")
        elif paid and got:
            _add(out, "x402", key, **common, line_kind="transfer", mandate=paid.pop(),
                 account_ref=f"{network}:{r['payer']}")
        elif paid:
            _add(out, "x402", key, **common, line_kind="hire", stage="settled", mandate=paid.pop(),
                 supplier=f"{network}:{r['recipient']}", account_ref=f"{network}:{r['payer']}")
        else:
            _add(out, "x402", key, **common, line_kind="sale", stage="collected", mandate=got.pop(),
                 payer=f"{network}:{r['payer']}", relation="unknown", account_ref=f"{network}:{r['recipient']}")


def _holders(links: Iterable[Mapping[str, Any]], jobs: Iterable[Mapping[str, Any]], network: str, address: str,
             at: datetime, roles: set[str]) -> set[str]:
    """The permissions behind an account at that moment. A link that names only the agent stands for each job it held."""
    names = {address, f"{network}:{address}"}
    if address.startswith("0x"):  # an EVM address means the same in any case
        names |= {address.lower(), f"{network}:{address.lower()}"}
    out: set[str] = set()
    for x in links:
        if x["network"] == network and x["role"] in roles and _in_force(x, at) and (
                x["account_ref"] in names or (address.startswith("0x") and x["account_ref"].lower() in names)):
            out |= {x["mandate"]} if x.get("mandate") else {
                m["record_id"] for m in jobs if m["actor_ref"] == x["actor_ref"] and _in_force(m, at)}
    return out


def _in_force(x: Mapping[str, Any], at: datetime) -> bool:
    return parse_time(x["valid_from"], "from") <= at and all(
        at < parse_time(x[f], f) for f in ("valid_to", "withdrawn_at", "revoked_at") if x.get(f))


def _outdated(held: Mapping[str, Any], new: Mapping[str, Any]) -> frozenset[str]:
    """What the record holds that belonged to the kind or the amount the source has since changed."""
    if new["kind"] != "line":
        return frozenset()
    gone = not_on(new["line_kind"]) | {"stage"} if held["line_kind"] != new["line_kind"] else frozenset()
    return gone | {"allocations", "reporting"} if held["money"] != new["money"] else gone


def _not_held(out: Plan) -> list[dict[str, Any]]:
    """Drop what another source already reported, so one payment never backs two operations.

    On a record that intake made earlier, whatever the tenant added since stays: a limit,
    a project, or who the payer is. The source still decides the fields it reports.
    """
    evidence = {(b["source_system"], b["source_ref"]): b["record_id"] for b in out.held.values() if b["kind"] == "line"}
    kept = []
    for r in out.records:
        held = out.held.get((r["kind"], r["record_id"]))
        proof = evidence.get((r["source_system"], r["source_ref"])) if r["kind"] == "line" else None
        if (held and held["source_system"] != r["source_system"]) or proof not in (None, r["record_id"]):
            out.skip(r["kind"], r["record_id"], "held_from_another_source")
        elif held:
            said = {k: v for k, v in r.items() if (k, v) != ("relation", "unknown")}
            merged = {**r, **{k: v for k, v in held.items() if v is not None and k not in _outdated(held, r)}, **said}
            try:
                parse_record(merged)
            except ContractError:
                out.skip(r["kind"], r["record_id"], "needs_review")  # one bad record must not stop the others
                continue
            kept.append(merged)
        else:
            kept.append(r)
    return kept


__all__ = ["DOUBTED", "REASON", "RESTATED", "SKIPPED", "SYSTEM", "Plan", "Sources", "money", "plan"]

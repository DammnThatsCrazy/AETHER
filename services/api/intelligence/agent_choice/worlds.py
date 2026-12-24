"""Parallel Worlds: what past decisions were open to, had one recorded rule differed.

Each decision is replayed on its own, with one change. The replay stops at the fork: it
says which options would have been open, never which one an agent would have used or how
that would have ended. ``estimates`` may add shares over many decisions, where it earned
that. Which options were open, and which were used, comes from
``ghosts.read_decision``, so the screens cannot disagree. A decision whose rule, price or
options were not recorded is not replayed and is counted. Nothing here names a person,
and nothing is stored.
"""
from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterator, Literal, Optional

from intelligence.agent_behavior.decisions import project_decisions
from intelligence.agent_behavior.facts import AgentFact
from intelligence.agent_behavior.taxonomy import ECONOMIC_EVENTS
from intelligence.agent_choice.estimates import estimate
from intelligence.agent_choice.ghosts import CODE, moment, read_decision

CAUSAL_CLAIM = "counterfactual_estimate"
MAX_CHOICES = 200
#: Refusals that an amount brought about. Limits on a day or on tokens are not about one purchase.
LIMIT_CODES = frozenset({"amount_limit_exceeded", "amount_over_limit", "budget_exceeded", "max_amount_exceeded", "over_budget",
                         "over_limit", "spend_limit_exceeded", "spending_limit_exceeded"})
_STATES = ("unchanged", "contestable", "narrowed", "closed", "not_replayable", "not_about_spending")
_ROLES = ("used", "opened", "shut", "stayed")
_UNRECORDED = ("options_not_recorded", "rule_not_recorded", "price_not_recorded")


@dataclass(frozen=True)
class Change:
    """One difference. ``rule``: it had not been there. ``permission``: ``option`` had been allowed or refused.
    ``limit``: no purchase above ``amount``. ``option``: it had not been there."""

    kind: Literal["rule", "permission", "limit", "option"]
    rule: Optional[str] = None
    version: Optional[str] = None
    option: Optional[str] = None
    allowed: Optional[bool] = None
    amount: Optional[Decimal] = None
    currency: Optional[str] = None


class _Unrecorded(Exception):
    """What the change is about was not recorded, so the decision cannot be replayed."""


class _NoSpending(Exception):
    """The change is about spending, and the decision records none."""


def decisions_in(facts: list[AgentFact], start: Optional[str], end: Optional[str], agent: Optional[str],
               earlier: frozenset) -> Iterator[tuple[dict[str, Any], list[AgentFact], Optional[dict[str, Any]]]]:
    """Every decision that began in the window, with its facts, and None where it lists no option."""
    by_id = {f.event_id: f for f in facts}
    first, last = moment(start), moment(end)
    for envelope in project_decisions(facts)["decisions"]:
        if not first <= moment(envelope["opened_at"]) <= last or agent not in (None, envelope["decision_actor"].get("value")):
            continue
        group = [by_id[ref] for ref in envelope["evidence"]]
        if any((f.agent_ref, f.run_id, ref) in earlier for f in group
               for ref in (f.decision_ref, None if f.decision_ref else f.task_ref) if ref):
            continue                    # its start was not read
        yield envelope, group, read_decision(envelope, by_id)


def _prices(group: list[AgentFact], currency: Optional[str]) -> dict[str, Decimal]:
    """The latest price recorded for each option in this currency, unless it cannot be read. Money that came back later is not one."""
    latest = {f.object_ref: f.amount for f in group if f.event_type in ECONOMIC_EVENTS and f.object_ref and f.amount is not None
              and f.currency == currency}
    return {name: amount for name, amount in latest.items() if amount.is_finite() and amount >= 0}


def _by_a_limit(refusal: AgentFact) -> bool:
    return bool(LIMIT_CODES & {code.lower() for code in refusal.policy_reason_codes})


def _open_after(change: Change, options: list[str], before: list[str], stops: dict[str, list[AgentFact]],
                group: list[AgentFact]) -> list[str]:
    """The options that are open with the change. ``stops`` holds the refusals of each option, ``*`` those of them all."""
    refusals = {f.event_id: f for found in stops.values() for f in found}.values()
    if any(f.object_ref for f in stops.get("*", ())):
        raise _Unrecorded("options_not_recorded")       # it refused something that is not on the list
    if change.kind == "rule" and any(not f.policy_id or f.policy_id == change.rule and change.version and not f.policy_version for f in refusals):
        raise _Unrecorded("rule_not_recorded")          # it could be this very rule

    def lifted(refusal: AgentFact, target: str) -> bool:
        if change.kind == "rule":
            return refusal.policy_id == change.rule and change.version in (None, refusal.policy_version)
        if change.kind == "permission":
            return change.allowed is True and target == change.option
        return change.kind == "limit" and _by_a_limit(refusal)

    left = [name for name in options if name in before or all(
        lifted(f, target) for target in (name, "*") for f in stops.get(target, ()))]
    if change.kind == "option" or change.kind == "permission" and change.allowed is False:
        return [name for name in left if name != change.option]
    if change.kind == "limit":
        if not any(f.event_type in ECONOMIC_EVENTS or f.action_type == "purchase" for f in group) and not any(map(_by_a_limit, refusals)):
            raise _NoSpending
        prices = _prices(group, change.currency)
        for name in options:
            against = [f for target in (name, "*") for f in stops.get(target, ())]
            if name in left or not against or any(f.policy_reason_codes and not _by_a_limit(f) for f in against):
                continue
            if name not in prices or prices[name] <= change.amount:
                raise _Unrecorded("rule_not_recorded")      # no reason is given, so it could be the limit
        if any(name not in prices for name in left):
            raise _Unrecorded("price_not_recorded")
        return [name for name in left if prices[name] <= change.amount]
    return left


def _state(used: Optional[str], before: list[str], after: list[str]) -> str:
    """``used`` is the option that was used last. An earlier one that is closed only makes the list shorter."""
    if after == before:
        return "unchanged"
    if not after:
        return "closed"
    return "contestable" if set(after) - set(before) or used in before and used not in after else "narrowed"


def replay(facts: list[AgentFact], start: Optional[str], end: Optional[str], change: Change, *, agent: Optional[str] = None,
           limit: int = 50, truncated: bool = False, earlier: frozenset = frozenset()) -> dict[str, Any]:
    """Every decision of the window with one change to its rules. ``counts`` adds up to the decisions."""
    counts, unrecorded, opened = Counter(), Counter(), Counter()
    changed, evidence, seen = [], [], 0
    past, contested = [], []
    fork: dict[str, Counter] = defaultdict(Counter)
    for envelope, group, read in decisions_in(facts, start, end, agent, earlier):
        seen += 1
        evidence += envelope["evidence"]
        if read is None:
            counts["not_replayable"] += 1
            unrecorded["options_not_recorded"] += 1
            continue
        options, used = read["options"], read["winner"]
        blocked = {ghost["option"] for ghost in read["dropped"] if ghost["kind"] == "blocked"}
        before = [name for name in options if name not in blocked]
        by_id = {f.event_id: f for f in group}
        stops = {target: [by_id[ref] for ref in refs] for target, refs in envelope["opportunity"]["blocked"].items()}
        if not any(f.object_ref for f in stops.get("*", ())):
            past.append({"at": read["at"], "used_at": read["used_at"], "agent": read["agent"], "open": before, "used": used})
        try:
            after = _open_after(change, options, before, stops, group)
        except _NoSpending:
            counts["not_about_spending"] += 1
            continue
        except _Unrecorded as missing:
            counts["not_replayable"] += 1
            unrecorded[str(missing)] += 1
            continue
        state = _state(used, before, after)
        counts[state] += 1
        if state == "unchanged":
            continue
        new = [name for name in after if name not in before]
        opened.update(new)
        for name in {*before, *after}:
            was_used = name in read["used"]
            fork[name].update({"used": int(was_used), "opened": int(name in new), "shut": int(name not in after),
                               "stayed": int(not was_used and name in before and name in after)})
        if state == "contestable":
            contested.append({"agent": read["agent"], "open": after})
        changed.append({
            "decision_ref": read["decision_ref"], "agent": read["agent"], "run": read["run"], "at": read["at"], "state": state, "used": used,
            "also_used": [name for name in read["used"] if name != used],
            "open_before": before, "open_after": after, "opened": new, "shut": [name for name in before if name not in after],
            "list_complete": envelope["opportunity"]["completeness"] == "complete"})
    changed.sort(key=lambda one: (moment(one["at"]), one["agent"] or "", one["run"] or "", one["decision_ref"]), reverse=True)
    return {
        "causal_claim": CAUSAL_CLAIM, "state": "observed" if seen else "unknown" if truncated else "not_observed",
        "counts": {"decisions": seen, **{state: counts[state] for state in _STATES}},
        "not_replayable": {reason: unrecorded[reason] for reason in _UNRECORDED},
        # What each option was in the decisions that the change touches, and would have been.
        "opened": [{"option": name, "decisions": count} for name, count in sorted(opened.items(), key=lambda item: (-item[1], item[0]))][:MAX_CHOICES],
        "fork": [{"option": name, **{role: count[role] for role in _ROLES}} for name, count in sorted(
            fork.items(), key=lambda item: (-item[1]["opened"], -item[1]["shut"], -item[1]["used"], -item[1]["stayed"], item[0]))][:MAX_CHOICES],
        "decisions": changed[:limit], "decisions_total": len(changed),
        "estimate": estimate(past, contested),
        "evidence": {"facts": len(evidence), "digest": hashlib.sha256("\n".join(sorted(evidence)).encode()).hexdigest()},
    }


def choices(facts: list[AgentFact], start: Optional[str], end: Optional[str], *, earlier: frozenset = frozenset()) -> dict[str, Any]:
    """The rules, options, currencies and agents on record that a change can name."""
    rules, options, refused, currencies, agents = Counter(), Counter(), Counter(), set(), set()
    for envelope, group, read in decisions_in(facts, start, end, None, earlier):
        by_id = {f.event_id: f for f in group}
        stopped = [by_id[ref] for refs in envelope["opportunity"]["blocked"].values() for ref in refs]
        rules.update({(f.policy_id, f.policy_version if CODE.fullmatch(f.policy_version or "") else None)
                      for f in stopped if CODE.fullmatch(f.policy_id or "")})
        currencies |= {f.currency for f in group if f.event_type in ECONOMIC_EVENTS and CODE.fullmatch(f.currency or "")}
        if read is None:
            continue
        agents |= {read["agent"]} - {None}
        options.update(read["options"])
        refused.update(ghost["option"] for ghost in read["dropped"] if ghost["kind"] == "blocked")
    return {
        "rules": [{"rule": rule, "version": version, "decisions": count} for (rule, version), count in sorted(
            rules.items(), key=lambda item: (-item[1], item[0][0], item[0][1] or ""))][:MAX_CHOICES],
        "options": [{"name": name, "decisions": count, "refused": refused[name]} for name, count in sorted(
            options.items(), key=lambda item: (-refused[item[0]], -item[1], item[0]))][:MAX_CHOICES],
        "options_total": len(options), "currencies": sorted(currencies), "agents": sorted(agents)[:MAX_CHOICES],
    }

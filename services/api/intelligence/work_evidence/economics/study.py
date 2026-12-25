"""Study protocol, blinded comparison and negative controls (EC-12).

A protocol is written and hashed before any result is seen, and a result can
only be worked out against the hash it was registered under. Every denominator
keeps the failed, unobserved and inactive cases, because dropping them makes
any method look better than it is. Nothing here reads a store or a clock.

Run it from ``services/api`` with ``python -m intelligence.work_evidence.economics.study``:
``controls``, ``register QUESTION --cutoff DATE``, ``answer PROTOCOL.json RECORDS.json SUBJECT...`` or
``score PROTOCOL.json CASES.json --digest DIGEST``.

Rates and intervals are floats. Money is an int inside and an atomic string outside.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from statistics import NormalDist
from typing import Any, Callable, Iterable, Literal, Mapping, Optional, Sequence, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..contracts import iso, parse_time, sha256_digest
from . import engine, methods, synthetic
from .contracts import SUPPORTED, Atomic, Ref, parse_record

METHODS: tuple[str, ...] = ("chain_only", "registry", "instrumented")
SIMPLE_BASELINES: tuple[str, ...] = ("balance", "inflow")
STATUSES: tuple[str, ...] = ("completed", "failed", "unobserved", "inactive")
MINIMUM_TENANTS = 5

KNOWN_BIAS: dict[str, str] = {
    "consented_only": "Only teams that agreed to take part are included. They may keep better records than others.",
    "small_operators_missing": "Teams without a cost record cannot be scored, so small operators are under-counted.",
    "labels_from_records": "Reviewers label from the records they get. A fact nobody recorded cannot be labelled.",
    "declared_independence": "Who is independent is declared by the source. A hidden link between payers is not seen.",
}


class StudyError(ValueError):
    """A refusal. ``code`` says which rule was broken."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class Protocol(BaseModel):
    """What will be measured, on whom and when it stops, fixed before the results are read."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: Ref
    question: str = Field(min_length=1)
    method: str = Field(min_length=1)
    measures: tuple[str, ...] = Field(min_length=1)
    cohorts: tuple[Ref, ...] = Field(min_length=1)
    unit_of_analysis: str = Field(min_length=1)
    split: Literal["operator_and_time"] = "operator_and_time"
    freeze_days: int = Field(default=90, ge=1)
    prediction_days: int = Field(default=30, ge=1)
    cutoff: Optional[str] = None  # the end of the freeze window; set when a study is registered to run
    negative_controls: tuple[str, ...] = Field(min_length=1)
    stopping_rule: str = Field(min_length=1)
    alpha: float = Field(default=0.05, gt=0, lt=0.5)
    minimum_sample: int = Field(default=300, ge=1)  # independent cases, after grouping by operator
    precision_target: float = Field(default=0.99, gt=0, lt=1)
    maximum_abstention: float = Field(default=0.9, ge=0, le=1)
    asset: Ref = "USD"
    decimals: int = Field(default=2, ge=0, le=36)

    @field_validator("cohorts")
    @classmethod
    def _cohorts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if "all" in value:
            raise ValueError('a cohort cannot be called "all": that name holds the result for every cohort together')
        return value

    @model_validator(mode="before")
    @classmethod
    def _cutoff(cls, value: Any) -> Any:
        if isinstance(value, Mapping) and value.get("cutoff"):
            return {**value, "cutoff": iso(parse_time(value["cutoff"], "cutoff"))}
        return value


def register(protocol: Protocol) -> dict[str, Any]:
    """The protocol as it will be held, and the digest every later result must quote."""
    held = protocol.model_dump(mode="json")
    return {"protocol": held, "digest": sha256_digest(held)}


def check_registered(protocol: Protocol, digest: str) -> bool:
    return bool(register(protocol)["digest"] == digest)


_CONTROLS = ("self_pay", "related_buyers", "sybil_wallets", "off_chain_bill_missing", "hidden_subsidy",
             "replacement_keys")
_STOP = "Score the holdout once, after the prediction window has closed. Stop early only for a data rights failure."


def _question(key: str, question: str, method: str, measures: Sequence[str], cohorts: Sequence[str],
              unit: str) -> Protocol:
    return Protocol(key=key, question=question, method=method, measures=tuple(measures), cohorts=tuple(cohorts),
                    unit_of_analysis=unit, negative_controls=_CONTROLS, stopping_rule=_STOP)


QUESTIONS: tuple[Protocol, ...] = (
    _question("executor_identity", "Can the executor of an operation be identified?",
              "Compare chain-only, registry and instrumented records, blinded, with provider and merchant records"
              " that were held back.",
              ("precision", "recall", "abstention", "false_merges"),
              ("agent", "scheduled_job", "human", "shared_wallet"), "operation"),
    _question("payee_operation", "Does a registered payee operate a working service?",
              "Group payees by registry, age and network. Rebuild listing, availability, completed jobs and repeat"
              " buyers from permitted records.",
              ("stage_conversion", "missing_coverage"),
              ("listed", "available", "completed_job", "repeat_buyer"), "payee"),
    _question("cost_coverage", "Do independent receipts cover an agent team's own bills?",
              "Keep a 90-day ledger with consenting operators. Separate receipts from grants, transfers, rebates and"
              " incentives, then predict the next 30 days without a new deposit.",
              ("independent_cost_coverage", "retained_payers", "sponsor_dependence", "overstatement"),
              ("active", "failed", "inactive"), "agent_team"),
    _question("authority_change", "Does the record of authority survive a change?",
              "Replay parent and child grants, rotation, upgrade, recovery, policy change and late revocation. Compare"
              " the provider's decision with the contract's.",
              ("disagreements_by_reason", "time_to_detect"),
              ("rotation", "upgrade", "recovery", "policy_change", "revocation"), "grant"),
    _question("delivery", "Was the paid service delivered and accepted?",
              "Compare quote, invoice, delivery, acceptance, refund and dispute, including usage billing and partial"
              " delivery.",
              ("undelivered_spend", "net_error"), ("fixed_price", "usage_billed", "partial_delivery"), "operation"),
    _question("continuity", "Does an identity survive a move?",
              "Change the model, host, signer, network and account one at a time. Compare explicit migration records"
              " with inferred continuity.",
              ("false_merges", "missed_continuations", "correction_lag"),
              ("model", "host", "signer", "network", "account"), "migration"),
    _question("minimum_data", "What is the least data that keeps the answer right?",
              "Remove one group of fields at a time. Replay withdrawals and tenant id collisions. Compare pseudonymous"
              " references with raw metadata.",
              ("accuracy_retained", "fields_excluded", "deletion_completion"),
              ("full_record", "pseudonymous", "reduced_fields"), "record_set"),
    _question("review_effort", "Does the evidence shorten the review of a dispute?",
              "Rebuild closed disputes twice, once with this evidence and once without, with different reviewers.",
              ("review_time", "recovered_value", "repeat_use"), ("with_evidence", "without_evidence"), "dispute"),
)


# ------------------------------------------------------------------ statistics

def wilson(successes: float, n: int, confidence: float = 0.95) -> Optional[dict[str, float]]:
    """The two-sided Wilson score interval. ``successes`` may be fractional after a cluster adjustment."""
    if n <= 0:
        return None
    if not 0 <= successes <= n:
        raise ValueError("successes must be between 0 and n")
    z = NormalDist().inv_cdf(0.5 + confidence / 2)
    p, denom = successes / n, 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return {"low": max(0.0, centre - half), "high": min(1.0, centre + half)}


def clopper_pearson_lower(successes: int, n: int, confidence: float = 0.95) -> float:
    """The exact one-sided lower bound. No miss in ``n`` gives ``(1 - confidence) ** (1 / n)``."""
    if n <= 0 or not 0 <= successes <= n:
        raise ValueError("successes must be between 0 and n, and n above 0")
    alpha = 1 - confidence
    if successes == 0:
        return 0.0
    if successes == n:
        return float(alpha ** (1 / n))
    low, high = 0.0, successes / n
    for _ in range(100):  # the tail grows with p, so halving finds the p where it equals alpha
        middle = (low + high) / 2
        low, high = (middle, high) if _upper_tail(successes, n, middle) < alpha else (low, middle)
    return low


def _upper_tail(k: int, n: int, p: float) -> float:
    """P(X >= k) for a binomial, summed over whichever side has fewer terms."""
    if p <= 0:
        return 0.0

    def mass(i: int) -> float:
        choose = math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1)
        return math.exp(choose + i * math.log(p) + (n - i) * math.log1p(-p))

    if n - k < k:
        return math.fsum(mass(i) for i in range(k, n + 1))
    return 1 - math.fsum(mass(i) for i in range(k))


def needed_clean_sample(target: float, confidence: float = 0.95) -> int:
    """The fewest independent cases, all correct, whose exact lower bound reaches ``target``."""
    if not 0 < target < 1 or not 0 < confidence < 1:
        raise ValueError("target and confidence must be between 0 and 1")
    n = max(1, math.ceil(math.log(1 - confidence) / math.log(target)) - 1)
    while clopper_pearson_lower(n, n, confidence) < target:
        n += 1
    return n


def effective_sample(cluster_sizes: Iterable[int]) -> int:
    """How many independent cases a clustered sample is worth, at the most cautious reading.

    Cases of one operator are taken as fully alike (the design effect at an
    intra-cluster correlation of 1), which gives ``(sum m)^2 / sum m^2``, rounded
    down. It equals the number of operators when they are the same size and is
    smaller when one operator dominates.
    """
    sizes = [m for m in cluster_sizes if m > 0]
    return sum(sizes) ** 2 // sum(m * m for m in sizes) if sizes else 0


def cohen_kappa(pairs: Sequence[tuple[Any, Any]]) -> Optional[float]:
    """Agreement of two reviewers beyond chance. ``None`` when chance alone would agree every time."""
    if not pairs:
        return None
    n = len(pairs)
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    chance = sum(first[label] * second[label] for label in first)
    if chance == n * n:
        return None
    observed = sum(a == b for a, b in pairs) * n
    return (observed - chance) / (n * n - chance)


# ------------------------------------------------------------------ split

Key = Union[str, Callable[[Any], Any]]


def _read(item: Any, key: Key) -> Any:
    return key(item) if callable(key) else item.get(key)


def _ids(value: Any) -> frozenset[str]:
    return frozenset([value] if isinstance(value, str) else value or ()) - {""}


def _clusters(ids: Sequence[frozenset[str]]) -> list[str]:
    """One name per item. Items that share any id, directly or through others, get the same name."""
    parent: dict[str, str] = {}

    def root(x: str) -> str:
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x

    for group in ids:
        roots = sorted(root(x) for x in group)
        for other in roots[1:]:
            parent[root(other)] = roots[0]
    return [min(root(x) for x in group) if group else "" for group in ids]


def split(items: Iterable[Any], *, operator_key: Key, time_key: Key, cutoff: Any) -> dict[str, list[Any]]:
    """Split by operator and by time. No operator, and no wallet or agent it shares, is on both sides.

    ``operator_key`` gives one id, or several (the operator, its wallets, its
    agents). Items that share any id stay together. Development keeps its items
    before ``cutoff`` and the holdout keeps its items from ``cutoff`` on. The
    rest are returned as ``excluded`` with a reason, never dropped in silence.
    """
    rows, moment = list(items), parse_time(cutoff, "cutoff")
    names = _clusters([_ids(_read(item, operator_key)) for item in rows])
    # Ordered by hash and dealt in turn: repeatable, and both sides are filled from two operators up.
    ordered = sorted(set(names) - {""}, key=lambda name: sha256_digest([name, iso(moment)]))
    side_of = {name: ("development", "holdout")[i % 2] for i, name in enumerate(ordered)}
    out: dict[str, list[Any]] = {"development": [], "holdout": [], "excluded": []}
    for item, name in zip(rows, names, strict=True):
        if not name:
            out["excluded"].append({"reason": "unknown_operator", "item": item})
            continue
        side, before = side_of[name], parse_time(_read(item, time_key), "time") < moment
        if before == (side == "development"):
            out[side].append(item)
        else:
            out["excluded"].append({"reason": "other_side_of_cutoff", "item": item})
    return out


# ------------------------------------------------------------------ blinded comparison

class Answer(BaseModel):
    """What one method said about one case. No ``answer`` is an abstention."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    blinded: bool = False
    answer: Optional[Ref] = None
    amount: Optional[Atomic] = None
    unknown_cost: Optional[Atomic] = None


class Case(BaseModel):
    """One case. ``labels`` are two reviewers' answers; ``None`` means the reviewer could not establish one."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: Ref
    cohort: Ref
    operator: Union[Ref, tuple[Ref, ...]]
    at: str
    side: Literal["development", "holdout"]
    status: Literal["completed", "failed", "unobserved", "inactive"]
    labels: tuple[Optional[Ref], Optional[Ref]]
    adjudicated: Optional[Ref] = None
    value: Atomic = "0"  # the reconciled amount, in the protocol's asset
    cost: Atomic = "0"
    methods: dict[str, Answer] = Field(default_factory=dict)

    @property
    def disputed(self) -> bool:
        return self.labels[0] != self.labels[1]

    @property
    def truth(self) -> Optional[str]:
        return self.adjudicated if self.disputed else self.labels[0]


def evaluate(cases: Iterable[Mapping[str, Any]], *, protocol: Protocol, digest: str) -> dict[str, Any]:
    """Score every method on the holdout against the adjudicated labels.

    Refuses with a :class:`StudyError` when the protocol was changed, a method
    saw the labels, or the split leaked. A case whose label could not be
    established stays in the denominators, and any answer to it counts as wrong.
    """
    if not check_registered(protocol, digest):
        raise StudyError("protocol_not_registered", "the protocol differs from the one that was registered")
    if protocol.cutoff is None:
        raise StudyError("cutoff_not_registered", "the end of the freeze window must be registered first")
    rows = [Case.model_validate(dict(c)) for c in cases]
    names = _clusters([_ids(c.operator) for c in rows])
    _check_cases(rows, names, protocol)
    held = [(c, name) for c, name in zip(rows, names, strict=True) if c.side == "holdout"]
    groups = {"all": held, **{cohort: [x for x in held if x[0].cohort == cohort] for cohort in protocol.cohorts}}
    results = {method: {cohort: _score(group, method, protocol) for cohort, group in groups.items()}
               for method in (*METHODS, *SIMPLE_BASELINES)}
    independent = effective_sample(Counter(name for _, name in held).values())
    pairs = [c.labels for c, _ in held]
    return {
        "protocol_digest": digest, "question": protocol.question, "asset": protocol.asset,
        "decimals": protocol.decimals, "confidence": 1 - protocol.alpha,
        "state": "measured" if independent >= protocol.minimum_sample else "insufficient_evidence",
        "sample": _sample(held, protocol),
        "cohorts": {k: _sample(g, protocol) for k, g in groups.items() if k != "all"},
        "methods": results,
        "against_simple_baselines": {m: _compare(results, m) for m in METHODS},
        "reviewers": {"cases": len(pairs), "agreed": sum(a == b for a, b in pairs),
                      "adjudicated": sum(a != b for a, b in pairs), "kappa": cohen_kappa(pairs)},
        "bias": _bias(held),
    }


def _check_cases(rows: Sequence[Case], names: Sequence[str], protocol: Protocol) -> None:
    if len({c.case_id for c in rows}) != len(rows):
        raise StudyError("duplicate_case", "a case is listed twice")
    cutoff = parse_time(protocol.cutoff, "cutoff")
    first, last = cutoff - timedelta(days=protocol.freeze_days), cutoff + timedelta(days=protocol.prediction_days)
    sides: dict[str, str] = {}
    for case, name in zip(rows, names, strict=True):
        if case.cohort not in protocol.cohorts:
            raise StudyError("cohort_not_registered", f"cohort {case.cohort} is not in the protocol")
        unknown = set(case.methods) - {*METHODS, *SIMPLE_BASELINES}
        if unknown:
            raise StudyError("method_not_registered", f"unknown method {sorted(unknown)[0]}")
        if not all(answer.blinded for answer in case.methods.values()):
            raise StudyError("not_blinded", "a method could see the labels, or nobody recorded that it could not")
        if case.disputed != ("adjudicated" in case.model_fields_set):
            raise StudyError("labels_not_adjudicated", "adjudicate a case when, and only when, the reviewers disagree")
        at = parse_time(case.at, "at")
        inside = first <= at < cutoff if case.side == "development" else cutoff <= at < last
        if not inside or sides.setdefault(name, case.side) != case.side:
            raise StudyError("split_leaked", "an operator or a date is on the wrong side of the split")


def _sample(group: Sequence[tuple[Case, str]], protocol: Protocol) -> dict[str, Any]:
    status = Counter(c.status for c, _ in group)
    sizes = Counter(name for _, name in group)
    return {"cases": len(group), "operators": len(sizes), "independent_cases": effective_sample(sizes.values()),
            "minimum": protocol.minimum_sample, "by_status": {s: status[s] for s in STATUSES},
            "without_a_label": sum(c.truth is None for c, _ in group)}


def _score(group: Sequence[tuple[Case, str]], method: str, protocol: Protocol) -> dict[str, Any]:
    confidence = 1 - protocol.alpha
    answers = [(c, name, c.methods.get(method, Answer())) for c, name in group]
    given = [(c, name, a) for c, name, a in answers if a.answer is not None]
    labelled = [(c, name, a) for c, name, a in answers if c.truth is not None]
    right = sum(a.answer == c.truth for c, _, a in given)
    size = effective_sample(Counter(name for _, name, _ in answers).values())
    worth = effective_sample(Counter(name for _, name, _ in given).values())
    # Rounded down, so one miss costs at least one whole independent case.
    lower = clopper_pearson_lower(right * worth // len(given), worth, confidence) if given else None
    abstained = len(answers) - len(given)
    enough = size >= protocol.minimum_sample
    met = lower is not None and lower >= protocol.precision_target and (
        abstained <= protocol.maximum_abstention * len(answers))
    money = [(c, a) for c, _, a in answers if a.amount is not None]
    return {
        "state": "measured" if enough else "insufficient_evidence",
        "meets_precision_target": met if enough else None,
        "precision": _rate(right, given, confidence), "precision_lower_bound": lower,
        "recall": _rate(right, labelled, confidence),
        "abstention": _rate(abstained, answers, confidence),
        "false_merges": len({(a.answer, c.truth) for c, _, a in given if c.truth not in (None, a.answer)}),
        # One actor taken for two: the other way round from a false merge.
        "missed_continuations": sum(c.truth == "same" and a.answer == "different" for c, _, a in given),
        "net_error": str(sum(abs(int(a.amount or 0) - int(c.value)) for c, a in money)),
        "overstatement": str(sum(max(0, int(a.amount or 0) - int(c.value)) for c, a in money)),
        "reconciled_value": _share(sum(int(c.value) for c, a in money if a.amount == c.value),
                                   sum(int(c.value) for c, _, _ in answers)),
        # A method that does not say how much cost it could not see is taken to have seen none of it.
        "unknown_cost": _share(sum(min(int(c.cost), int(a.unknown_cost if a.unknown_cost is not None else c.cost))
                                   for c, _, a in answers), sum(int(c.cost) for c, _, _ in answers)),
    }


def _rate(hits: int, of: Sequence[tuple[Any, str, Any]], confidence: float) -> dict[str, Any]:
    n, worth = len(of), effective_sample(Counter(name for _, name, _ in of).values())
    return {"numerator": hits, "denominator": n, "rate": hits / n if n else None, "independent_cases": worth,
            "interval": wilson(min(hits * worth / n, worth), worth, confidence) if n else None}


def _share(part: int, whole: int) -> dict[str, Any]:
    return {"amount": str(part), "of": str(whole), "share": part / whole if whole else None}


def _compare(results: Mapping[str, Mapping[str, Any]], method: str) -> dict[str, Any]:
    """Whether a method finds more than every simple baseline without being less precise."""
    mine, out = results[method]["all"], {}
    for name in SIMPLE_BASELINES:
        theirs = results[name]["all"]
        if mine["state"] != "measured" or mine["precision"]["rate"] is None:
            out[name] = "insufficient_evidence"
        elif theirs["precision"]["rate"] is None:
            out[name] = "baseline_gave_no_answer"
        else:
            better = (mine["precision"]["rate"] >= theirs["precision"]["rate"]
                      and mine["recall"]["numerator"] > theirs["recall"]["numerator"])
            out[name] = "finds_more_at_equal_precision" if better else "adds_little"
    return out


def _bias(held: Sequence[tuple[Case, str]]) -> list[dict[str, str]]:
    out = [{"code": code, "text": text} for code, text in KNOWN_BIAS.items()]
    top = max(Counter(name for _, name in held).values(), default=0)
    if top * 2 > len(held):
        out.append({"code": "one_operator_dominates", "text": "One operator supplies more than half of the cases."})
    if held and all(c.status == "completed" for c, _ in held):
        out.append({"code": "only_completed_cases", "text": "No failed, unobserved or inactive case is listed."})
    unseen = sum(c.status == "unobserved" for c, _ in held)
    if unseen:
        out.append({"code": "unobserved_cases", "text": f"{unseen} of {len(held)} cases were not observed."})
    return out


# ------------------------------------------------------------------ negative controls

def negative_controls() -> list[dict[str, Any]]:
    """Record sets that try to look better than they are, each with what the engine must say about the last period.

    ``known_limit`` marks a set the engine cannot see through from these records
    alone. It is listed with the answer the engine really gives.
    """
    last = 2
    out: list[dict[str, Any]] = []

    def add(control: str, rows: list[dict[str, Any]], coverage: str, independent: str, gaps: Sequence[str] = (),
            known_limit: Optional[str] = None, **more: str) -> None:
        out.append({"control": control, "records": rows, "scope": synthetic.GROUP, "period": last,
                    "expect": {"coverage": coverage, "gaps": list(gaps), "independent": independent, **more},
                    "known_limit": known_limit})

    def changed(operation: str, case: str = "baseline", **change: Any) -> list[dict[str, Any]]:
        return [{**r, **change} if r["kind"] == "line" and r["operation"] == operation else r
                for r in synthetic.records(case)]

    def line(rows: list[dict[str, Any]], operation: str) -> dict[str, Any]:
        return next(r for r in rows if r["kind"] == "line" and r["operation"] == operation)

    add("self_pay", changed("client-2", payer="atlas"), "shortfall", "2000", related="12000")
    add("related_buyers", changed("client-2", relation="related"), "unknown", "2000", ["unknown_payer"],
        unknown="12000")
    add("off_chain_bill_missing", synthetic.records("missing"), "unknown", "14000", ["missing_costs"])

    rows = synthetic.records("sponsor")
    rows.append({**line(rows, "grant-2"), "record_id": "grant-as-sale", "source_ref": "grant-as-sale",
                 "line_kind": "sale", "stage": "collected", "payer": "sponsor", "relation": "independent"})
    add("hidden_subsidy", rows, "unknown", "2000", ["quarantined_lines"], subsidy="0")

    rows = synthetic.records("sponsor")
    old = next(r for r in rows if r["kind"] == "account_link" and r["record_id"] == "base")
    rows.append({**old, "record_id": "base-new-key", "source_ref": "base-new-key", "account_ref": "eip155:8453:new-key",
                 "valid_from": synthetic.day(60)})
    rows.append({**line(rows, "other-2"), "record_id": "other-2-new-key", "source_ref": "other-2-new-key",
                 "account_ref": "eip155:8453:new-key"})
    add("replacement_keys", rows, "shortfall", "2000", subsidy="12000")

    rows = [r for r in synthetic.records() if not (r["kind"] == "line" and r["operation"] == "client-2")]
    sale = line(synthetic.records(), "client-2")
    rows += [{**sale, "record_id": f"sybil-{i}", "source_ref": f"sybil-{i}", "operation": f"sybil-{i}",
              "payer": f"wallet-{i}", "money": {**sale["money"], "amount": "3000"}} for i in range(4)]
    add("sybil_wallets", rows, "covered", "14000", known_limit=(
        "One buyer behind many wallets, each reported as independent, looks like many buyers."
        " A source must report that they are related."))

    rows = [r for r in synthetic.records() if not (r["kind"] == "line" and r["operation"] == "hosting-2")]
    add("off_chain_bill_denied", rows, "covered", "14000", known_limit=(
        "A bill that nobody reported cannot be seen when the operator says the bills are complete."))
    add("subsidy_reported_as_sale", changed("client-2", payer="sponsor"), "covered", "14000", known_limit=(
        "Sponsor money reported only as an independent sale is counted as a sale."))
    add("own_account_as_buyer", changed("client-2", payer="eip155:8453:treasury"), "unknown", "2000", ["unknown_payer"],
        unknown="12000")
    return out


def run_negative_controls() -> list[dict[str, Any]]:
    """Run every control through the engine. ``held`` means that the engine gave the answer it must give."""
    out = []
    for control in negative_controls():
        cut = engine.build_cut([parse_record(r) for r in control["records"]], tenant="control", start=synthetic.START)
        view = engine.project(cut, [control["scope"]])["views"][control["scope"]]
        period = view["periods"][control["period"]]
        found = {name: period[name] for name in control["expect"]}
        state = "failed" if found != control["expect"] else "known_limit" if control["known_limit"] else "held"
        out.append({"control": control["control"], "state": state, "expect": control["expect"], "found": found,
                    "known_limit": control["known_limit"]})
    return out


# ------------------------------------------------------------------ aggregates

def _may_be_studied(rights: Iterable[Any], at: Any) -> bool:
    """Whether one supported ``aggregate_research`` right is live at ``at``. Any withdrawal ends that right for good."""
    moment = parse_time(at, "at")
    return any(r.kind == "rights" and r.purpose == "aggregate_research" and r.verification in SUPPORTED
               and r.withdrawn_at is None and parse_time(r.valid_from, "from") <= moment
               and (r.valid_to is None or moment < parse_time(r.valid_to, "to"))
               for r in (parse_record(x) if isinstance(x, Mapping) else x for x in rights))


def aggregate_export(per_tenant: Iterable[Mapping[str, Any]], *, rights: Mapping[str, Iterable[Any]], at: Any,
                     minimum_tenants: int = MINIMUM_TENANTS) -> dict[str, Any]:
    """Sums over tenants that allow research, with every small or lopsided cell held back.

    ``per_tenant`` rows are ``{tenant, cell, measure, amount, asset, decimals}``.
    ``rights`` maps a tenant to its ``rights`` records. No tenant, reference or
    row is in the output, and no total is given that would reveal a held-back cell.
    """
    if minimum_tenants < MINIMUM_TENANTS:
        raise StudyError("minimum_too_low", f"a cell needs at least {MINIMUM_TENANTS} tenants")
    rows = list(per_tenant)
    tenants = {r["tenant"] for r in rows}
    allowed = {t for t in tenants if _may_be_studied(rights.get(t, ()), at)}
    cells: dict[tuple[str, str, str, int], Counter[str]] = defaultdict(Counter)
    for row in rows:
        if row["tenant"] not in allowed:
            continue
        if any(t in str(row[k]) for t in tenants for k in ("cell", "measure", "asset")):
            raise StudyError("label_names_a_tenant", "a cell or measure name contains a tenant id")
        cells[(row["cell"], row["measure"], row["asset"], int(row["decimals"]))][row["tenant"]] += int(row["amount"])
    out = []
    for (cell, measure, asset, decimals), parts in sorted(cells.items()):
        sizes = [abs(v) for v in parts.values()]
        reason = ("too_few_tenants" if len(parts) < minimum_tenants
                  else "one_tenant_dominates" if max(sizes) * 2 > sum(sizes) else None)
        shown = {"state": "suppressed", "reason": reason} if reason else {
            "state": "shown", "tenants": len(parts), "sum": str(sum(parts.values()))}
        out.append({"cell": cell, "measure": measure, "asset": asset, "decimals": decimals, **shown})
    return {"at": iso(parse_time(at, "at")), "minimum_tenants": minimum_tenants, "cells": out}


# ------------------------------------------------------------------ command line

def main(argv: Optional[Sequence[str]] = None) -> int:
    """Print one JSON answer. Exit 1 on a refusal or a control that failed."""
    parser = argparse.ArgumentParser(description="Run the agent economics study protocol.")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("controls", help="run every negative control")
    fix = steps.add_parser("register", help="fix a question and its cutoff, and print the digest")
    fix.add_argument("question", choices=[q.key for q in QUESTIONS])
    fix.add_argument("--cutoff", required=True, help="end of the freeze window, as an ISO date and time")
    said = steps.add_parser("answer", help="what each method says about each subject, from the frozen records")
    said.add_argument("protocol", type=Path, help="the output of register")
    said.add_argument("records", type=Path, help="a JSON list of records of one operator")
    said.add_argument("subjects", nargs="+", help="operations, scopes, payees, orders, permissions or before>after pairs")
    score = steps.add_parser("score", help="score the holdout against the registered protocol")
    score.add_argument("protocol", type=Path, help="the output of register")
    score.add_argument("cases", type=Path, help="a JSON list of cases")
    score.add_argument("--digest", required=True, help="the digest written down when the protocol was registered")
    args = parser.parse_args(argv)
    try:
        if args.step == "controls":
            found = run_negative_controls()
            print(json.dumps(found, indent=2))
            return int(any(c["state"] == "failed" for c in found))
        if args.step == "register":
            chosen = next(q for q in QUESTIONS if q.key == args.question)
            out = register(Protocol.model_validate({**chosen.model_dump(), "cutoff": args.cutoff}))
        else:
            held = Protocol.model_validate(json.loads(args.protocol.read_text(encoding="utf-8"))["protocol"])
        if args.step == "answer":
            out = methods.answer(held.key, json.loads(args.records.read_text(encoding="utf-8")), args.subjects,
                                 cutoff=held.cutoff, days=held.freeze_days, unit=held.asset, decimals=held.decimals)
        elif args.step == "score":
            out = evaluate(json.loads(args.cases.read_text(encoding="utf-8")), protocol=held, digest=args.digest)
    except (StudyError, ValueError, KeyError, OSError) as exc:
        print(json.dumps({"state": "refused", "reason": str(exc)}))
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["Answer", "Case", "KNOWN_BIAS", "METHODS", "Protocol", "QUESTIONS", "SIMPLE_BASELINES", "StudyError",
           "aggregate_export", "check_registered", "clopper_pearson_lower", "cohen_kappa", "effective_sample",
           "evaluate", "main", "needed_clean_sample", "negative_controls", "register", "run_negative_controls", "split",
           "wilson"]

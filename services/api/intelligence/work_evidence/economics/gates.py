"""Release gates, the cohort scorecard and the run label (EC-13, EC-14, EC-15).

Each function lists what has been shown and what is missing. None of them
approves, enables or promotes anything: a named person does that. Evidence that
is absent, has no reference, or was measured on nothing is never a pass.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Literal, Mapping, Optional

from ..contracts import SCORECARD_MIN_SAMPLE
from .contracts import Money

APPROVES_NOTHING = "This list approves nothing. A named person decides, and records the decision elsewhere."

Rule = Literal["none", "shown", "signed"]
_TARGETS: dict[str, str] = {
    "none": "0, counted over at least one check",
    "shown": "shown to work",
    "signed": "signed by a named person",
}


@dataclass(frozen=True)
class Gate:
    id: str
    group: Literal["technical", "evidence", "people"]
    rule: Rule
    sentence: str


GATES: tuple[Gate, ...] = (
    Gate("unauthorized_joins", "technical", "none", "No records were joined without an exact id and permission."),
    Gate("tenant_leaks", "technical", "none", "No tenant could read another tenant's records."),
    Gate("duplicate_amounts", "technical", "none", "No amount was counted twice."),
    Gate("unsupported_settlement_claims", "technical", "none", "No payment was called settled without proof."),
    Gate("replay_differences", "technical", "none", "The same records in another order gave the same result."),
    Gate("rewind_shown", "technical", "shown", "An earlier reading can be shown as it was known then."),
    Gate("withdrawal_shown", "technical", "shown", "A withdrawn record stays out, even when it is sent again."),
    Gate("deletion_shown", "technical", "shown", "A person and a tenant can be erased."),
    Gate("disablement_shown", "technical", "shown", "The feature can be turned off for one tenant and for all."),
    Gate("direct_payment_parity", "technical", "shown", "Direct payments read the same with the feature on and off."),
    Gate("staging_rehearsal", "technical", "shown", "The full rehearsal passed in staging."),
    Gate("run_label_complete", "technical", "shown", "The run label has no empty field."),
    Gate("identity_mistakes", "evidence", "none", "No two actors were merged by mistake on labelled cases."),
    Gate("overstated_amounts", "evidence", "none", "No labelled amount was overstated, in atomic units."),
    Gate("unexplained_lines", "evidence", "none", "Every included line can be explained from its source."),
    Gate("unresolved_receipt_conflicts", "evidence", "none", "No conflict between receipts is still open."),
    Gate("stale_sources_shown_as_current", "evidence", "none", "No stale source was shown as current."),
    Gate("revocation_history", "evidence", "shown", "The history of revoked permissions is complete."),
    Gate("precision_target", "evidence", "shown",
         "Actor links reach 99% precision, with an exact one-sided 95% lower bound above 99%."),
    Gate("beats_simple_baselines", "evidence", "shown",
         "The full records find more than balances or inflows alone, at the same precision."),
    Gate("review_time_saved", "evidence", "shown", "Reviewers took less time and made no more mistakes."),
    Gate("legal_review", "people", "signed", "Legal reviewed the purposes, the rights and the retention."),
    Gate("security_signoff", "people", "signed", "Security reviewed the build and its access."),
    Gate("pilot_results", "people", "signed", "The results of a consented shadow pilot were reviewed."),
    Gate("scope_decision", "people", "signed", "The release scope was changed on purpose to include this feature."),
)
_BY_ID = {gate.id: gate for gate in GATES}


def _judge(gate: Gate, given: Optional[Mapping[str, Any]]) -> tuple[str, Optional[str]]:
    """The state of one gate and, unless it is met, the reason."""
    if not given or given.get("value") is None:
        return "missing", "No evidence was given."
    if not given.get("evidence_ref"):
        return "missing", "The evidence has no reference, so nobody can check it."
    if gate.group != "technical" and given.get("basis") != "observed":
        return "missing", "This gate needs observed evidence. Synthetic records cannot meet it."
    value = given["value"]
    if gate.rule == "none":
        checked = given.get("checked")
        if type(value) is not int or type(checked) is not int or checked <= 0:
            return "missing", "The count does not say how many checks were made."
        return ("met", None) if value == 0 else ("not_met", f"{value} found in {checked} checks.")
    if value is not True:
        return "not_met", "The evidence says that this does not hold."
    if gate.rule == "signed" and not given.get("signed_by"):
        return "missing", "Nobody is named as having signed."
    return "met", None


def release_gates(evidence: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Every gate and where it stands.

    ``evidence`` maps a gate id to ``{value, evidence_ref, basis}``, plus
    ``checked`` for a gate that counts to zero and ``signed_by`` for a person's.
    """
    unknown = sorted(set(evidence) - set(_BY_ID))
    if unknown:
        raise ValueError(f"unknown_gate: {unknown[0]}")
    rows = []
    for gate in GATES:
        given = evidence.get(gate.id)
        state, reason = _judge(gate, given)
        rows.append({"id": gate.id, "group": gate.group, "sentence": gate.sentence, "target": _TARGETS[gate.rule],
                     "state": state, "reason": reason, "evidence_ref": (given or {}).get("evidence_ref")})
    blocked = [row["id"] for row in rows if row["state"] != "met"]
    return {"state": "blocked" if blocked else "ready_for_review", "blocked_by": blocked, "gates": rows,
            "text": APPROVES_NOTHING}


# ------------------------------------------------------------------ cohorts

SUPPORTS, DOES_NOT_SUPPORT, NOT_ENOUGH = (
    "supports expanding", "does not support expanding", "not enough evidence")
_COUNTS = ("reviews", "review_seconds", "baseline_reviews", "baseline_seconds", "discrepancies",
           "baseline_discrepancies", "mistakes", "baseline_mistakes", "tenants_offered", "tenants_active")


def _ratio(part: int, whole: int) -> dict[str, Optional[int]]:
    return {"numerator": part, "denominator": whole, "basis_points": part * 10_000 // whole if whole else None}


def _cohort(row: Mapping[str, Any]) -> dict[str, Any]:
    if not row.get("cohort"):
        raise ValueError("a cohort needs a name")
    n = {name: row.get(name) for name in _COUNTS}
    if any(v is not None and (type(v) is not int or v < 0) for v in n.values()):
        raise ValueError("counts must be whole numbers of zero or more")
    missing = sorted(name for name, v in n.items() if v is None)
    c = {name: v or 0 for name, v in n.items()}
    costs = {}
    for name in ("provider_expense", "support_cost"):
        costs[name] = Money.model_validate(row[name]).model_dump() if row.get(name) else None
        if costs[name] is None:
            missing.append(name)
    if row.get("rights_hold") is None:
        missing.append("rights_hold")
    small = min(c["reviews"], c["baseline_reviews"]) < SCORECARD_MIN_SAMPLE
    # Compared by multiplying out, so no rate is rounded before it decides anything.
    checks = {
        "less_time_per_review": c["review_seconds"] * c["baseline_reviews"] < c["baseline_seconds"] * c["reviews"],
        "no_fewer_discrepancies":
            c["discrepancies"] * c["baseline_reviews"] >= c["baseline_discrepancies"] * c["reviews"],
        "no_more_mistakes": c["mistakes"] * c["baseline_reviews"] <= c["baseline_mistakes"] * c["reviews"],
        "in_use": c["tenants_active"] > 0,
        "rights_hold": row.get("rights_hold") is True,
    }
    if row.get("rights_hold") is False:
        decision = DOES_NOT_SUPPORT  # no result is worth having without the right to it
    elif missing or small:
        decision = NOT_ENOUGH
    else:
        decision = SUPPORTS if all(checks.values()) else DOES_NOT_SUPPORT
    return {
        "cohort": row["cohort"], "decision": decision, "missing": missing,
        "sample": {"reviews": c["reviews"], "baseline_reviews": c["baseline_reviews"], "minimum": SCORECARD_MIN_SAMPLE},
        "seconds_per_review": {"numerator": c["review_seconds"], "denominator": c["reviews"]},
        "baseline_seconds_per_review": {"numerator": c["baseline_seconds"], "denominator": c["baseline_reviews"]},
        "discrepancies": _ratio(c["discrepancies"], c["reviews"]),
        "baseline_discrepancies": _ratio(c["baseline_discrepancies"], c["baseline_reviews"]),
        "mistakes": _ratio(c["mistakes"], c["reviews"]),
        "baseline_mistakes": _ratio(c["baseline_mistakes"], c["baseline_reviews"]),
        "adoption": _ratio(c["tenants_active"], c["tenants_offered"]),
        **costs, "checks": None if missing or small else checks,
    }


def cohort_scorecard(cohorts: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Each cohort against the simple baseline: the same reviews done without this evidence.

    Costs are shown in their own asset. They are never netted against time saved.
    """
    rows = [_cohort(row) for row in cohorts]
    seen = {row["decision"] for row in rows}
    decision = (DOES_NOT_SUPPORT if DOES_NOT_SUPPORT in seen
                else NOT_ENOUGH if NOT_ENOUGH in seen or not seen else SUPPORTS)
    return {"decision": decision, "cohorts": rows, "text": APPROVES_NOTHING}


# ------------------------------------------------------------------ run label

# Field → where its value must come from.
RUN_LABEL_FIELDS: dict[str, Literal["build", "test", "runtime", "person"]] = {
    "release_sha": "build", "source_run": "build", "manifest_checksum": "build",
    "deployment_run": "runtime", "api_digest": "runtime", "worker_digest": "runtime", "schema_revision": "runtime",
    "effective_flags": "runtime", "tenant_scope": "runtime", "fixture_results": "test", "rollback_proof": "runtime",
    "unknowns": "person",
}
_SHAPES = {"release_sha": r"[0-9a-f]{40}", "manifest_checksum": r"(sha256:)?[0-9a-f]{64}",
           "api_digest": r"sha256:[0-9a-f]{64}", "worker_digest": r"sha256:[0-9a-f]{64}"}


def _label_problem(name: str, given: Any) -> Optional[str]:
    if not isinstance(given, Mapping) or given.get("value") is None:
        return "Nothing was recorded."
    value, wanted = given["value"], RUN_LABEL_FIELDS[name]
    if given.get("source") != wanted:
        return (f"This must be read from the running system, not from a {given.get('source') or 'source left blank'}."
                if wanted == "runtime" else f"This must come from a {wanted}.")
    if name != "unknowns" and value in ("", [], {}):  # an empty list of unknowns is a statement
        return "Nothing was recorded."
    if name in _SHAPES and not re.fullmatch(_SHAPES[name], str(value)):
        return "This is not a full commit id or digest."
    return None


def run_label(record: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """One promotion's record. Each field is ``{value, source}``, with source build, test, runtime or person."""
    extra = sorted(set(record) - set(RUN_LABEL_FIELDS))
    if extra:
        raise ValueError(f"unknown_field: {extra[0]}")
    fields = {}
    for name, source in RUN_LABEL_FIELDS.items():
        problem = _label_problem(name, record.get(name))
        fields[name] = {"state": "empty" if problem else "filled", "needs": source, "reason": problem,
                        "value": None if problem else record[name]["value"]}
    empty = [name for name, row in fields.items() if row["state"] == "empty"]
    return {"state": "incomplete" if empty else "complete", "empty": empty, "fields": fields, "text": APPROVES_NOTHING}


__all__ = ["APPROVES_NOTHING", "GATES", "RUN_LABEL_FIELDS", "cohort_scorecard", "release_gates", "run_label"]

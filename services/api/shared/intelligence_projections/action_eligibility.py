"""Action eligibility: whether a 360 frame's slots support an intended action.

Availability is not permission to act. A slot can be shown to a person with
qualifications while still being too weak, too old, contested or out of scope
for an agent's consequential action. This module states, for each slot an
action depends on, what an agent may do with it, and whether the action as a
whole is eligible.

Per-slot use (the operating rules of the 360 measurement contract):

========================  ============================================
``use``                   available, adequate quality, fresh, allowed
``validate_first``        available but quality not established
``refresh_first``         stale or freshness unknown
``verified_inputs_only``  partial or degraded content
``stop``                  conflicted
``do_not_infer``          unknown, missing or unavailable
``do_not_retry``          not applicable to this subject kind
``do_not_use``            suppressed, or policy not allowing use
========================  ============================================

An investigation may read anything; a consequential action is eligible only
when every slot it requires is ``use``. ``empty`` counts as a real, evidenced
absence and is usable only when the slot carries no blocking reason: an empty
read of a partly implemented slot (for example a join that does not exist yet)
is not evidence that nothing is there, so it is ``do_not_infer``. Disclosed
limitations are permanent qualifications, not blocking reasons.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal, Optional

SlotUse = Literal[
    "use",
    "validate_first",
    "refresh_first",
    "verified_inputs_only",
    "stop",
    "do_not_infer",
    "do_not_retry",
    "do_not_use",
]

# Most to least severe: the action's verdict is the worst required slot's.
_SEVERITY: tuple[SlotUse, ...] = (
    "do_not_use",
    "stop",
    "do_not_infer",
    "do_not_retry",
    "verified_inputs_only",
    "refresh_first",
    "validate_first",
    "use",
)


def _field(obj: Any, name: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _has_blocking_reason(slot: Any) -> bool:
    from shared.intelligence_projections.composition import _DISCLOSURE_REASON_CODES

    codes = _field(slot, "reasonCodes") or ()
    return any(code not in _DISCLOSURE_REASON_CODES for code in codes)


def slot_use(slot: Any) -> SlotUse:
    """What an agent may do with one composed frame slot."""
    state = _field(slot, "state")
    policy = _field(_field(slot, "policyDisposition") or {}, "state")
    if state == "suppressed" or policy in {"denied", "unknown", "redacted"}:
        return "do_not_use"
    if state == "conflicted":
        return "stop"
    if state == "not_applicable":
        return "do_not_retry"
    if state in {"unknown", "missing", "unavailable", "unresolved"} or state is None:
        return "do_not_infer"
    if state in {"partial", "degraded", "truncated"}:
        return "verified_inputs_only"
    if state == "stale":
        return "refresh_first"
    if state == "empty":
        return "do_not_infer" if _has_blocking_reason(slot) else "use"
    if state != "available":
        return "do_not_infer"
    freshness = _field(_field(slot, "freshness") or {}, "state")
    if freshness not in {"fresh", "not_applicable"}:
        return "refresh_first"
    quality = _field(_field(slot, "quality") or {}, "state")
    if quality not in {"adequate", "not_applicable"}:
        return "validate_first"
    return "use"


def evaluate_action_eligibility(
    frame: Any,
    *,
    action: str,
    required_slot_ids: Optional[Iterable[str]] = None,
    consequential: bool = True,
) -> dict[str, Any]:
    """Eligibility of ``action`` over ``frame``.

    ``required_slot_ids``: the slots the action depends on (default: every
    required slot of the frame). A required slot absent from the frame is
    ``do_not_infer``. An investigation (``consequential=False``) is always
    eligible to read, with the same per-slot dispositions reported.
    """
    slots = {_field(slot, "id"): slot for slot in (_field(frame, "slots") or [])}
    if required_slot_ids is None:
        required = [sid for sid, slot in slots.items() if _field(slot, "requirement") == "required"]
    else:
        required = list(dict.fromkeys(required_slot_ids))
    per_slot = {
        sid: {
            "use": slot_use(slots[sid]) if sid in slots else "do_not_infer",
            "state": _field(slots[sid], "state") if sid in slots else "missing",
            "freshness": _field(_field(slots.get(sid), "freshness") or {}, "state") if sid in slots else None,
            "quality": _field(_field(slots.get(sid), "quality") or {}, "state") if sid in slots else None,
        }
        for sid in required
    }
    uses = [entry["use"] for entry in per_slot.values()]
    verdict: SlotUse = min(uses, key=_SEVERITY.index) if uses else "do_not_infer"
    eligible = (not consequential) or (bool(uses) and verdict == "use")
    return {
        "action": action,
        "consequential": consequential,
        "eligible": eligible,
        "verdict": verdict,
        "blockingSlots": sorted(sid for sid, entry in per_slot.items() if entry["use"] != "use"),
        "slots": per_slot,
        "surfaceId": _field(frame, "surfaceId"),
        "frameState": _field(frame, "state"),
        "evaluatedAgainst": _field(frame, "generatedAt"),
    }


def comparable_spend_currency(frame: Any) -> Optional[str]:
    """Accept only a complete Campaign360 join, with priced gross and net revenue."""
    from decimal import Decimal, InvalidOperation

    if (_field(frame, "surfaceId") != "campaign360"
            or _field(_field(frame, "policyDisposition"), "state") != "allowed"):
        return None
    slots = [slot for slot in _field(frame, "slots") or [] if _field(slot, "id") == "performance"]
    if len(slots) != 1 or slot_use(slots[0]) != "use" or _field(slots[0], "state") != "available":
        return None
    sections = _field(_field(slots[0], "content"), "sections") or []
    joined = [s.get("content") for s in sections if isinstance(s, dict)
              and s.get("projectionId") == "campaign360" and s.get("sectionId") == "performance"
              and s.get("state") == "available"]
    if len(joined) != 1 or not isinstance(joined[0], dict):
        return None
    try:
        result = joined[0]
        spend, outcome = result["spendObservations"], result["attributedOutcome"]
        if (result["state"] != "available" or spend["complete"] is not True
                or outcome["state"] != "available" or not 0 < outcome["conversionCount"] <= outcome["creditCount"]):
            return None
        if any(type(outcome[key]) is not int for key in ("conversionCount", "creditCount")):
            return None
        totals = spend["totalsByCurrency"]
        (currency,) = totals.keys()
        if not (isinstance(currency, str) and len(currency) == 3 and currency.isascii()
                and currency.isalpha() and currency.isupper()):
            return None
        cost = Decimal(str(totals[currency]))
        if not cost.is_finite() or cost <= 0:
            return None
        for field in ("grossRevenue", "netRevenue"):
            revenue = outcome[field]
            if (revenue["state"] != "available" or set(revenue["byCurrency"]) != {currency}
                    or not Decimal(str(revenue["byCurrency"][currency])).is_finite()):
                return None
        return currency
    except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation):
        return None

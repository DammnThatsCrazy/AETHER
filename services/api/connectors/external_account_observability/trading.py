"""Trading observations: what a reporting source says happened, and who acted.

A trading observation is a report. Aether stores who reported it, which actor
made the decision, whose portfolio it was for, the route the report names and
the kind-specific evidence. Aether never runs a strategy, places or protects an
order, signs a transaction or moves funds; every model here pins
``execution_by_aether`` to ``False``.

Fifteen kinds share one envelope. Attribution is explicit:

* ``actor``: the person or agent that made this decision;
* ``principal``: whose portfolio the activity is for, when that differs from
  the actor (a ``delegation_id`` is then required);
* ``desk``: optional team, seat role, run and ticket identifiers;
* ``provider``: the reporting source (the wallet app or broker that sent it);
* ``route``: up to 16 ordered steps the report names (aggregator, venue, pool).

Money and quantities are exact decimal strings, never binary floats. Reported
figures stay reported: Aether checks a report's internal consistency against the
requirements it states, and records the result. It never certifies returns.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from graph.web3.trading_platforms import MAX_ROUTE_STEPS, ROUTE_ROLES
from shared.temporal.instant import MIN_INSTANT

ObservationKind = Literal[
    "control", "seat", "review", "follow_up", "session", "strategy", "watch",
    "intent", "order", "fill", "rejection", "position", "liquidity", "portfolio",
    "performance",
]
OBSERVATION_KINDS: tuple[str, ...] = ObservationKind.__args__  # type: ignore[attr-defined]
MarketFamily = Literal["web3", "brokerage", "prediction_market"]
TradingMode = Literal["backtest", "practice", "paper", "live", "unknown"]
ActorKind = Literal["human", "agent"]
OperatingMode = Literal["direct_human", "autonomous_agent", "delegated_agent"]
GateOutcome = Literal["pass", "fail", "unknown", "timeout", "error", "stale", "missing"]

# Each kind maps onto an existing canonical agent event so the Bronze → outbox →
# ``silver_agent_execution_facts`` spine projects it without a new event type.
KIND_EVENT: dict[str, str] = {
    "control": "agent_guardrail_observed",
    "seat": "agent_activity_observed",
    "review": "agent_policy_evaluated",
    "follow_up": "agent_outcome_recorded",
    "session": "agent_performance_snapshot_observed",
    "strategy": "agent_strategy_observed",
    "watch": "agent_activity_observed",
    "intent": "agent_trade_intent_observed",
    "order": "agent_trade_order_observed",
    "fill": "agent_trade_fill_observed",
    "rejection": "agent_trade_rejection_observed",
    "position": "agent_position_observed",
    "liquidity": "agent_activity_observed",
    "portfolio": "agent_portfolio_snapshot_observed",
    "performance": "agent_performance_snapshot_observed",
}

_ID = r"^[A-Za-z0-9][A-Za-z0-9:._@/+=-]{0,255}$"
_FORBIDDEN_EXECUTION_KEYS = frozenset({
    "execute", "place_order", "submit_order", "sign", "signature_request",
    "withdraw", "transfer", "private_key", "seed_phrase", "api_secret",
})


# Reported amounts are bounded so totals over a reconciliation window can be
# computed exactly: 40 significant digits, magnitudes between 1E-40 and 1E+40.
DECIMAL_MAX_DIGITS = 40
DECIMAL_MAX_EXPONENT = 40
# The widest offset a reported instant may carry (real zones: -12:00..+14:00).
MAX_UTC_OFFSET = timedelta(hours=14)


def within_amount_bounds(dec: Decimal) -> bool:
    """True for a finite decimal intake would accept as an amount."""
    return dec.is_zero() or (len(dec.as_tuple().digits) <= DECIMAL_MAX_DIGITS
                             and dec.adjusted() <= DECIMAL_MAX_EXPONENT
                             and dec.as_tuple().exponent >= -DECIMAL_MAX_EXPONENT)


def _decimal(value: Any, field: str, *, signed: bool = True) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"{field} must be an exact decimal string, not a float")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} must be a decimal string") from exc
    if not dec.is_finite():
        raise ValueError(f"{field} must be finite")
    if not within_amount_bounds(dec):
        raise ValueError(f"{field} must have at most {DECIMAL_MAX_DIGITS} significant digits "
                         f"and lie between 1E-{DECIMAL_MAX_EXPONENT} and 1E+{DECIMAL_MAX_EXPONENT}")
    if not signed and dec < 0:
        raise ValueError(f"{field} must not be negative")
    return str(dec)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Party(_Strict):
    kind: ActorKind
    id: str = Field(pattern=_ID)


class Desk(_Strict):
    team_id: Optional[str] = Field(default=None, pattern=_ID)
    role: Optional[str] = Field(default=None, max_length=64)
    run_id: Optional[str] = Field(default=None, pattern=_ID)
    ticket_id: Optional[str] = Field(default=None, pattern=_ID)


class RouteStep(_Strict):
    role: str = "other"
    platform_id: Optional[str] = Field(default=None, max_length=128)
    hostname: Optional[str] = Field(default=None, max_length=253)
    chain_id: Optional[str] = Field(default=None, max_length=64)
    contract_address: Optional[str] = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _one_key(self) -> "RouteStep":
        if self.role not in ROUTE_ROLES:
            raise ValueError("route step role is not recognised")
        keys = sum(bool(v) for v in (self.platform_id, self.hostname, self.contract_address))
        if keys != 1:
            raise ValueError("route step needs exactly one of platform_id, hostname or contract_address")
        if self.contract_address and not self.chain_id:
            raise ValueError("a contract route step needs chain_id")
        return self


class Instrument(_Strict):
    asset_class: Literal[
        "crypto", "token", "perp", "stock", "fund", "future", "option", "bond", "fx",
        "outcome_contract", "lp_token", "other",
    ]
    symbol: Optional[str] = Field(default=None, max_length=64)
    chain_id: Optional[str] = Field(default=None, max_length=64)
    address: Optional[str] = Field(default=None, max_length=128)
    market_id: Optional[str] = Field(default=None, max_length=256)
    outcome: Optional[str] = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _named(self) -> "Instrument":
        if not (self.symbol or self.address or self.market_id):
            raise ValueError("instrument needs symbol, address or market_id")
        if self.asset_class == "outcome_contract" and not (self.market_id and self.outcome):
            raise ValueError("an outcome contract needs market_id and outcome")
        return self


class Gate(_Strict):
    name: str = Field(min_length=1, max_length=64)
    outcome: GateOutcome
    value: Optional[str] = Field(default=None, max_length=128)
    threshold: Optional[str] = Field(default=None, max_length=128)
    age_ms: Optional[int] = Field(default=None, ge=0)
    max_age_ms: Optional[int] = Field(default=None, ge=0)
    reason: Optional[str] = Field(default=None, max_length=512)
    evidence_ref: Optional[str] = Field(default=None, max_length=512)
    # How ``value`` must relate to ``threshold`` for a pass, when both are
    # decimals: a concentration limit is ``at_most``, a liquidity floor ``at_least``.
    comparison: Optional[Literal["at_most", "at_least"]] = None

    @model_validator(mode="after")
    def _comparable(self) -> "Gate":
        # A compared gate's value and threshold must be finite decimals, so the
        # threshold check can never fail on NaN, infinity or free text.
        if self.comparison is not None:
            for name in ("value", "threshold"):
                raw = getattr(self, name)
                if raw is None:
                    continue
                try:
                    number = Decimal(raw)
                except (InvalidOperation, ValueError):
                    raise ValueError(f"gate {self.name}: {name} must be a decimal when comparison is set") from None
                if not number.is_finite():
                    raise ValueError(f"gate {self.name}: {name} must be finite when comparison is set")
        return self


class TradingObservation(_Strict):
    """One reported trading event. ``details`` carries the kind's evidence."""

    schema_version: Literal["1.0"] = "1.0"
    tenant_id: Optional[str] = None
    kind: ObservationKind
    provider: str = Field(min_length=1, max_length=128)
    provider_event_id: str = Field(pattern=_ID)
    observed_at: str = Field(min_length=10, max_length=40)
    market_family: MarketFamily
    mode: TradingMode = "unknown"
    actor: Party
    principal: Optional[Party] = None
    delegation_id: Optional[str] = Field(default=None, pattern=_ID)
    portfolio_id: str = Field(pattern=_ID)
    desk: Optional[Desk] = None
    route: list[RouteStep] = Field(default_factory=list, max_length=MAX_ROUTE_STEPS)
    instrument: Optional[Instrument] = None
    quote_asset: Optional[str] = Field(default=None, max_length=32)
    strategy_id: Optional[str] = Field(default=None, pattern=_ID)
    policy_id: Optional[str] = Field(default=None, pattern=_ID)
    policy_version: Optional[str] = Field(default=None, max_length=64)
    details: dict[str, Any] = Field(default_factory=dict)
    execution_by_aether: Literal[False] = False

    @field_validator("observed_at")
    @classmethod
    def _iso(cls, v: str) -> str:
        # The shape check keeps the stored text predictable; parsing it rejects
        # impossible dates and clocks (2026-99-99T99:99Z) that a PostgreSQL
        # timestamptz cast would otherwise fail on when reads order by it.
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?(Z|[+-]\d{2}:\d{2})", v):
            raise ValueError("observed_at must be an ISO-8601 timestamp with a timezone")
        instant = observed_instant(v)
        if instant is None:
            raise ValueError("observed_at must be a real calendar date and time")
        # Real zones lie within -12:00..+14:00; PostgreSQL refuses a cast with a
        # displacement of 16 hours or more, which would fail every read that
        # orders or windows by this report.
        offset = instant.utcoffset()
        if offset is None or abs(offset) > MAX_UTC_OFFSET:
            raise ValueError("observed_at offset must lie within -14:00..+14:00")
        return v

    @model_validator(mode="after")
    def _attribution(self) -> "TradingObservation":
        if self.principal is not None:
            if self.principal == self.actor:
                raise ValueError("principal must differ from actor; omit it for direct activity")
            if self.actor.kind != "agent":
                raise ValueError("only an agent acts for a principal")
            if not self.delegation_id:
                raise ValueError("delegated activity needs delegation_id")
        elif self.delegation_id:
            raise ValueError("delegation_id needs a principal")
        _scan_execution_keys(self.details)
        check_details(self)
        return self

    @property
    def operating_mode(self) -> OperatingMode:
        if self.principal is not None:
            return "delegated_agent"
        return "direct_human" if self.actor.kind == "human" else "autonomous_agent"

    @property
    def owner(self) -> Party:
        """The reported portfolio owner: the principal, else the actor."""
        return self.principal or self.actor

    @property
    def event_name(self) -> str:
        return KIND_EVENT[self.kind]

    def identity_key(self, tenant_id: str) -> str:
        return f"{tenant_id}|{self.provider.lower()}|{self.provider_event_id}"

    def digest(self) -> str:
        body = self.model_dump(mode="json", exclude={"tenant_id"})
        raw = json.dumps(body, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode()).hexdigest()


def _scan_execution_keys(value: Any, depth: int = 0) -> None:
    if depth > 6:
        raise ValueError("details are nested too deeply")
    if isinstance(value, dict):
        for key, inner in value.items():
            if str(key).lower() in _FORBIDDEN_EXECUTION_KEYS:
                raise ValueError("observations cannot carry execution or secret fields")
            _scan_execution_keys(inner, depth + 1)
    elif isinstance(value, list):
        for inner in value:
            _scan_execution_keys(inner, depth + 1)


def _need(details: dict[str, Any], *keys: str) -> None:
    missing = [k for k in keys if details.get(k) in (None, "", [])]
    if missing:
        raise ValueError(f"details missing: {', '.join(missing)}")


def _one_of(details: dict[str, Any], key: str, allowed: tuple[str, ...]) -> None:
    if details.get(key) not in allowed:
        raise ValueError(f"details.{key} must be one of {', '.join(allowed)}")


def _money(details: dict[str, Any], *keys: str, signed: bool = True) -> None:
    for key in keys:
        if key in details:
            details[key] = _decimal(details[key], f"details.{key}", signed=signed)


def _count(details: dict[str, Any], *keys: str) -> None:
    for key in keys:
        if key in details:
            v = details[key]
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise ValueError(f"details.{key} must be a non-negative integer")


def check_details(obs: TradingObservation) -> None:
    """Kind-specific requirements. Mutates ``details`` only to canonicalise decimals."""
    d = obs.details
    k = obs.kind
    if k == "control":
        _one_of(d, "action", ("pause", "halt", "resume", "mismatch", "no_trade_run"))
    elif k == "seat":
        if not (obs.desk and obs.desk.team_id and obs.desk.role):
            raise ValueError("a seat needs desk.team_id and desk.role")
    elif k == "review":
        _need(d, "decision")
        _one_of(d, "decision", ("approved", "vetoed", "expired", "skipped", "passed", "failed"))
        if not obs.policy_id:
            raise ValueError("a review needs policy_id")
        gates = d.get("gates") or []
        if not isinstance(gates, list) or len(gates) > 64:
            raise ValueError("details.gates must be a list of at most 64 gates")
        d["gates"] = [Gate.model_validate(g).model_dump(mode="json", exclude_none=True) for g in gates]
        if "checklist" in d:
            _one_of(d, "checklist", CHECKLISTS)
        if "sizing" in d:
            _one_of(d, "sizing", ("full", "reduced", "none"))
        if d.get("size_fraction") is None:
            d.pop("size_fraction", None)  # null is an omitted optional fraction
        else:
            d["size_fraction"] = _decimal(d["size_fraction"], "details.size_fraction", signed=False)
            if Decimal(d["size_fraction"]) > 1:
                raise ValueError("details.size_fraction must be between 0 and 1")
            if d.get("sizing") == "full" and Decimal(d["size_fraction"]) < 1:
                raise ValueError("details.size_fraction below 1 needs sizing reduced")
    elif k == "follow_up":
        _need(d, "review_observation_id", "outcome")
        _money(d, "price_change_pct")
    elif k == "session":
        _count(d, "screened", "passed", "blocked", "trades", "wins", "losses")
        if d.get("wins", 0) + d.get("losses", 0) > d.get("trades", d.get("wins", 0) + d.get("losses", 0)):
            raise ValueError("wins plus losses cannot exceed trades")
        _money(d, "start_balance", "end_balance", signed=False)
    elif k == "strategy":
        if not obs.strategy_id:
            raise ValueError("a strategy needs strategy_id")
    elif k == "watch":
        if obs.instrument is None:
            raise ValueError("a watch needs an instrument")
    elif k == "intent":
        if obs.instrument is None:
            raise ValueError("an intent needs an instrument")
        _one_of(d, "side", ("buy", "sell", "long", "short"))
        _money(d, "quantity", "notional", "limit_price", signed=False)
    elif k == "order":
        if obs.instrument is None:
            raise ValueError("an order needs an instrument")
        _need(d, "order_id", "status")
        _one_of(d, "side", ("buy", "sell"))
        _one_of(d, "status", ("pending", "open", "partially_filled", "filled", "cancelled", "expired", "rejected", "replaced"))
        _money(d, "quantity", "limit_price", "stop_price", signed=False)
        if "protection_required" in d and not isinstance(d["protection_required"], bool):
            raise ValueError("details.protection_required must be true or false")
        stop = d.get("stop")
        if stop is not None:
            if not isinstance(stop, dict):
                raise ValueError("details.stop must be an object")
            _one_of(stop, "kind", ("intended", "broker_held"))
            if stop["kind"] == "broker_held" and not stop.get("stop_order_id"):
                raise ValueError("a broker-held stop needs stop_order_id")
            _money(stop, "stop_price", signed=False)
    elif k == "fill":
        _need(d, "quantity", "price")
        if not (d.get("order_id") or d.get("transaction_hash")):
            raise ValueError("a fill needs order_id or transaction_hash")
        _money(d, "quantity", "price", "fee", signed=False)
    elif k == "rejection":
        _need(d, "reason")
        if not (obs.desk and obs.desk.ticket_id) and not d.get("intent_observation_id"):
            raise ValueError("a rejection needs desk.ticket_id or intent_observation_id")
    elif k == "position":
        if obs.instrument is None:
            raise ValueError("a position needs an instrument")
        _one_of(d, "direction", ("long", "short", "flat"))
        _money(d, "quantity", "leverage", "entry_price", signed=False)
        _money(d, "unrealized_pnl", "realized_pnl")
    elif k == "liquidity":
        _need(d, "pool_id", "chain_id")
        _one_of(d, "action", ("add_liquidity", "remove_liquidity", "collect_fees"))
        _money(d, "amount", "fees", signed=False)
    elif k == "portfolio":
        _need(d, "value")
        if not obs.quote_asset:
            raise ValueError("a portfolio snapshot needs quote_asset")
        _money(d, "value", signed=False)
    elif k == "performance":
        _need(d, "window_start", "window_end")
        _money(d, "net_return", "fees", "max_drawdown", "benchmark_return")
        _count(d, "samples", "breaches", "variants_tested")


# ── Consistency of reported decisions ──────────────────────────────────────

# The review's seven-gate checklist, by gate name. A report that names the
# checklist must report every gate; Aether checks the report, it never runs
# a gate. The holder-concentration threshold is whatever the report states.
SEVEN_GATES = ("authority", "sell_simulation", "liquidity", "concentration",
               "creator_history", "final_quote", "freshness")
CHECKLISTS = ("seven_gate",)
_HISTORY_GATE = "creator_history"


def _gate_breaks_its_threshold(gate: dict[str, Any]) -> bool:
    comparison = gate.get("comparison")
    if comparison is None or gate.get("value") is None or gate.get("threshold") is None:
        return False
    try:
        value, threshold = Decimal(str(gate["value"])), Decimal(str(gate["threshold"]))
    except (InvalidOperation, ValueError):
        return False
    if not (value.is_finite() and threshold.is_finite()):
        return False
    return value > threshold if comparison == "at_most" else value < threshold

def review_consistency(obs: TradingObservation) -> dict[str, Any]:
    """Check a review's reported decision against the gate outcomes it reports.

    Timeouts, errors, stale, unknown and missing gates cannot pass. A gate whose
    reported age exceeds its own stated ``max_age_ms`` is stale, and one that
    reports a pass with a value on the wrong side of its own threshold (per its
    ``comparison``) is failing. An approval that reports any non-passing gate
    is ``inconsistent``. With ``checklist: seven_gate`` every one of the seven
    gates must be reported; one left out counts as missing. The one exception
    is a missing or unknown creator history: an approval may proceed on it only
    with explicit reduced sizing (``sizing: reduced``). Aether does not run the
    gates; this only compares what the report says.
    """
    if obs.kind == "order":
        return order_protection(obs)
    if obs.kind != "review":
        return {"status": "not_applicable"}
    details = obs.details
    reasons: list[str] = []
    gates = list(details.get("gates") or [])
    checklist = details.get("checklist")
    missing_gates: list[str] = []
    if checklist == "seven_gate":
        named = {g["name"] for g in gates}
        missing_gates = [name for name in SEVEN_GATES if name not in named]
        gates += [{"name": name, "outcome": "missing"} for name in missing_gates]
    decision = details["decision"]
    approving = decision in ("approved", "passed")
    reduced = details.get("sizing") == "reduced"
    failing: list[str] = []
    waived: list[str] = []
    for gate in gates:
        outcome = gate["outcome"]
        if outcome == "pass" and gate.get("max_age_ms") is not None and gate.get("age_ms") is not None \
                and gate["age_ms"] > gate["max_age_ms"]:
            outcome = "stale"
            reasons.append(f"gate {gate['name']} reported pass but is older than its limit")
        if outcome == "pass" and _gate_breaks_its_threshold(gate):
            outcome = "fail"
            reasons.append(f"gate {gate['name']} reported pass beyond its own threshold")
        if outcome == "pass":
            continue
        if gate["name"] == _HISTORY_GATE and outcome in ("missing", "unknown") and reduced:
            waived.append(gate["name"])  # a missing history, sized down explicitly
            continue
        failing.append(gate["name"])
    if approving and failing:
        if _HISTORY_GATE in failing and not reduced and all(
                g["outcome"] in ("missing", "unknown") for g in gates if g["name"] == _HISTORY_GATE):
            reasons.append("approval with a missing creator history needs explicit reduced sizing")
        reasons.append("approval reported with non-passing gates: " + ", ".join(failing))
    if approving and not gates:
        reasons.append("approval reported without gate results")
    out: dict[str, Any] = {
        "status": "inconsistent" if reasons else "consistent",
        "reasons": reasons,
        "non_passing_gates": failing,
    }
    if checklist:
        out["checklist"] = {"name": checklist, "missing_gates": missing_gates,
                            "reduced_sizing_for": waived, "sizing": details.get("sizing")}
    return out


_PROTECTED_STATUSES = ("open", "partially_filled", "filled")


def order_protection(obs: TradingObservation) -> dict[str, Any]:
    """What protects a reported order: a broker-held stop (with its order id),
    an intended stop only, or nothing. Observation only: Aether never places
    or protects an order. An order report that says protection is required
    (``details.protection_required``) but has no broker-held stop is
    ``inconsistent``; otherwise the protection is reported, not judged."""
    stop = obs.details.get("stop") or {}
    protection = ("broker_held" if stop.get("kind") == "broker_held"
                  else "intended_only" if stop.get("kind") == "intended" else "none")
    reasons: list[str] = []
    if obs.details.get("protection_required") is True and protection != "broker_held" \
            and obs.details.get("status") in _PROTECTED_STATUSES:
        reasons.append(f"protection required but the order has {protection.replace('_', ' ')} protection")
    return {"status": "inconsistent" if reasons else "consistent", "reasons": reasons,
            "protection": protection}


def observed_instant(value: Any) -> Optional[datetime]:
    """``observed_at`` as a timezone-aware instant, or None when it is not one.

    Reports carry their own offsets, so their text does not sort by time
    (``23:00+14:00`` is earlier than ``14:00Z``); compare these instants.
    """
    if not isinstance(value, str):
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    head, dot, rest = text.partition(".")
    if dot:  # fromisoformat takes at most microseconds
        digits = re.match(r"\d+", rest)
        frac = digits.group(0) if digits else ""
        text = f"{head}.{(frac + '000000')[:6]}{rest[len(frac):]}"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def instant_sort_key(row: dict[str, Any]) -> tuple[datetime, str]:
    """Newest-first sort key: the observed instant, then the observation id."""
    return (observed_instant(row.get("observed_at")) or MIN_INSTANT,
            str(row.get("observation_id") or ""))


def consent_purposes(obs: TradingObservation) -> list[str]:
    """Consent purposes a human actor or principal must hold for this report.

    Web3 consent is needed when the market family is web3 or the route or the
    instrument names a chain. Intake checks these purposes and stores them on
    the row, and reads recheck the stored list, so the two never diverge.
    """
    purposes = ["financial_activity"]
    if obs.market_family == "web3" or any(s.chain_id for s in obs.route) or (
        obs.instrument is not None and obs.instrument.chain_id
    ):
        purposes.append("web3")
    return purposes


def stored_consent_purposes(row: dict[str, Any]) -> list[str]:
    """The purposes stored at intake, or the same rule rebuilt from a stored row."""
    stored = row.get("consent_purposes")
    if isinstance(stored, list) and stored:
        return [str(p) for p in stored]
    purposes = ["financial_activity"]
    instrument = row.get("instrument") if isinstance(row.get("instrument"), dict) else {}
    route = row.get("route") if isinstance(row.get("route"), list) else []
    if row.get("market_family") == "web3" or instrument.get("chain_id") or any(
        isinstance(step, dict) and (step.get("chain_id") or step.get("key_type") == "contract")
        for step in route
    ):
        purposes.append("web3")
    return purposes


def consent_subjects(obs: TradingObservation) -> list[tuple[str, list[str]]]:
    """Humans whose receipts the intake must check, with the purposes needed.

    The owner is the principal, else the actor, so it is always one of these.
    """
    purposes = consent_purposes(obs)
    out = []
    for party in (obs.actor, obs.principal):
        if party is not None and party.kind == "human":
            out.append((party.id, purposes))
    return out

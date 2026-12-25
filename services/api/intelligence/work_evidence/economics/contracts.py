"""Records for agent economics (WO-17, EC-02 to EC-10).

Every record is something a tenant's own system, wallet provider, marketplace,
merchant or biller reported. Aether stores it, grades it and works out what it
supports. It never creates a wallet, holds a key, issues a grant or moves money
(ADR-012, ADR-014).

A record is a flat JSON object: ``kind``, ``record_id``, the evidence envelope
(``source_system``, ``source_ref``, ``verification``, ``basis``) and the fields
of its kind. Amounts are atomic integer strings with an asset and a number of
decimals, so no amount is ever rounded or converted.
"""
from __future__ import annotations

from fractions import Fraction
from typing import Annotated, Any, Literal, Mapping, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator, model_validator

from ..contracts import ContractError, iso, parse_time, sha256_digest

CONTRACT_VERSION = "2026-12-24"

Ref = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^[^\s\x00-\x1f]+$")]
Atomic = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,77})$")]

# Which grades may support a positive conclusion. A claim is kept and shown, never counted as proof.
SUPPORTED = frozenset({"provider_reported", "verified"})

AccountRole = Literal[
    "beneficial_owner", "signer", "authorized_spender", "fee_sponsor", "payout_beneficiary",
    "custodian", "recovery_admin", "creator", "payer",
]
Relation = Literal["independent", "related", "unknown"]
Verification = Literal["claimed", "provider_reported", "verified", "failed"]
LineKind = Literal[
    "sale", "refund", "hire", "cost", "seed", "debt", "subsidy", "transfer", "prepay",
]
Stage = Literal["promised", "billed", "collected", "estimated", "incurred", "settled", "denied"]
Purpose = Literal["reconciliation", "group_reporting", "aggregate_research"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _time(value: Any) -> Any:
    return iso(parse_time(value, "time")) if value not in (None, "") else None


class Money(_Model):
    """An amount in its own asset. ``decimals`` says where the point goes."""

    amount: Atomic
    asset: Ref
    decimals: int = Field(ge=0, le=36)

    @property
    def units(self) -> int:
        return int(self.amount)

    @property
    def exact(self) -> Fraction:
        """The amount itself: one asset can be written with other decimals by another source or network."""
        return Fraction(self.units, 10 ** self.decimals)


class Reporting(Money):
    """The same amount in a reporting currency, at a rate the source can show."""

    rate_ref: Ref
    rate_at: str

    _t = field_validator("rate_at", mode="before")(_time)


class _Record(_Model):
    record_id: Ref
    source_system: Ref
    source_ref: Ref
    verification: Verification = "claimed"
    basis: Literal["observed", "synthetic"] = "observed"


class Mandate(_Record):
    """One actor's authority to do one job for one organization, as observed.

    ``record_id`` is the mandate. Two mandates of the same actor stay two
    mandates: neither money nor budget moves between them.
    """

    kind: Literal["mandate"]
    actor_ref: Ref
    actor_kind: Literal["human", "agent", "unknown"]
    organization: Ref
    valid_from: str
    valid_to: Optional[str] = None
    revoked_at: Optional[str] = None
    credential_expires_at: Optional[str] = None
    parent_mandate: Optional[Ref] = None
    grant_id: Optional[Ref] = None
    deployment_ref: Optional[Ref] = None
    project_ref: Optional[Ref] = None
    cap: Optional[Money] = None
    # The rules the signer enforces, as its provider reported them. Aether enforces none of them.
    per_purchase: Optional[Money] = None
    per_period: Optional[Money] = None
    period_days: Optional[int] = Field(default=None, ge=1, le=366)
    allowed_payees: Optional[list[Ref]] = Field(default=None, min_length=1, max_length=200)
    allowed_networks: Optional[list[Ref]] = Field(default=None, min_length=1, max_length=50)
    policy_version: Optional[Ref] = None
    approvals_needed: Optional[int] = Field(default=None, ge=0, le=100)  # for each payment

    _t = field_validator("valid_from", "valid_to", "revoked_at", "credential_expires_at", mode="before")(_time)

    @model_validator(mode="after")
    def _check(self) -> "Mandate":
        _interval(self.valid_from, self.valid_to)
        if (self.per_period is None) != (self.period_days is None):
            raise ValueError("a limit per period needs both an amount and a number of days")
        if self.parent_mandate == self.record_id:
            raise ValueError("a mandate cannot be its own parent")
        return self


class AccountLink(_Record):
    """One role that one actor held on one account for one interval.

    ``account_ref`` is the chain-aware address (CAIP-10) or the provider's own
    account id. No actor means the role is known to exist and nobody is named.
    """

    kind: Literal["account_link"]
    account_ref: Ref
    network: Ref
    role: AccountRole
    valid_from: str
    valid_to: Optional[str] = None
    withdrawn_at: Optional[str] = None
    actor_ref: Optional[Ref] = None
    mandate: Optional[Ref] = None
    proof: Literal["provider_record", "wallet_challenge", "registry_entry", "onchain_policy", "tenant_declared"]

    _t = field_validator("valid_from", "valid_to", "withdrawn_at", mode="before")(_time)

    @model_validator(mode="after")
    def _check(self) -> "AccountLink":
        _interval(self.valid_from, self.valid_to)
        return self


class Engagement(_Record):
    """One order: who commissioned it, who did it, and whether the result was accepted.

    ``record_id`` is the order. ``parent_order`` links a subcontract to the
    order it helps to fill, to any depth.
    """

    kind: Literal["engagement"]
    buyer: Ref  # a mandate id, or an outside party
    supplier: Ref
    ordered_at: str
    parent_order: Optional[Ref] = None
    task_ref: Optional[Ref] = None
    attempt_id: Optional[Ref] = None
    grant_id: Optional[Ref] = None
    commissioned_by: Optional[Ref] = None
    executed_by: Optional[Ref] = None
    due_at: Optional[str] = None
    delivered_at: Optional[str] = None
    acceptance: Literal["pending", "accepted", "returned", "disputed", "unknown"] = "unknown"
    accepted_at: Optional[str] = None
    ordered_units: Optional[Atomic] = None  # for work delivered in parts, in the order's own unit
    delivered_units: Optional[Atomic] = None

    _t = field_validator("ordered_at", "due_at", "delivered_at", "accepted_at", mode="before")(_time)

    @model_validator(mode="after")
    def _check(self) -> "Engagement":
        if self.parent_order == self.record_id:
            raise ValueError("an order cannot be its own parent")
        if self.buyer == self.supplier:
            raise ValueError("buyer and supplier are the same")
        if self.delivered_units is not None and self.ordered_units is None:
            raise ValueError("delivered units need the ordered units")
        return self


_LINE_FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {  # kind → required, also allowed
    "sale": (frozenset({"payer", "relation"}), frozenset()),
    "refund": (frozenset({"original"}), frozenset()),
    "hire": (frozenset({"supplier"}), frozenset()),
    "cost": (frozenset({"category"}), frozenset({"credit_pool", "quantity", "quantity_unit", "paid_by"})),
    "prepay": (frozenset({"credit_pool"}), frozenset({"paid_by"})),
    "seed": (frozenset(), frozenset({"payer"})),
    "debt": (frozenset(), frozenset({"payer"})),
    "subsidy": (frozenset(), frozenset({"payer"})),
    "transfer": (frozenset(), frozenset()),
}
_KIND_FIELDS = frozenset({"supplier", "payer", "relation", "original", "category", "credit_pool", "paid_by",
                          "quantity", "quantity_unit"})
_LINE_STAGES: dict[str, frozenset[str]] = {
    "sale": frozenset({"promised", "billed", "collected", "denied"}),
    "refund": frozenset({"promised", "collected", "denied"}),
    "hire": frozenset({"promised", "billed", "settled", "denied"}),
    "cost": frozenset({"estimated", "incurred", "settled", "denied"}),
}


class Allocation(_Model):
    """The part of one payment that belongs to one order. Channels, escrow and split payments need it."""

    order: Ref
    amount: Atomic  # in the line's own asset


class Line(_Record):
    """One economic line on one mandate.

    ``operation`` names the real-world event and is shared by every report of
    it: each stage, each webhook and each transport leg. An operation counts once.
    """

    kind: Literal["line"]
    operation: Ref
    line_kind: LineKind
    stage: Stage = "settled"
    mandate: Ref
    at: str
    money: Money
    reporting: Optional[Reporting] = None
    account_ref: Optional[Ref] = None
    network: Optional[Ref] = None
    order: Optional[Ref] = None
    allocations: Optional[list[Allocation]] = Field(default=None, min_length=1, max_length=500)
    task_ref: Optional[Ref] = None
    supplier: Optional[Ref] = None
    payer: Optional[Ref] = None
    relation: Optional[Relation] = None
    original: Optional[Ref] = None
    category: Optional[Ref] = None
    credit_pool: Optional[Ref] = None
    paid_by: Optional[Ref] = None
    quantity: Optional[Atomic] = None
    quantity_unit: Optional[Ref] = None

    _t = field_validator("at", mode="before")(_time)

    @model_validator(mode="before")
    @classmethod
    def _default_stage(cls, value: Any) -> Any:
        if isinstance(value, Mapping) and not value.get("stage"):
            collected = value.get("line_kind") in ("sale", "refund")
            return {**value, "stage": "collected" if collected else "settled"}
        return value

    @model_validator(mode="after")
    def _check(self) -> "Line":
        if self.money.units == 0:
            raise ValueError("a line needs an amount above zero")
        required, allowed = _LINE_FIELDS[self.line_kind]
        given = {f for f in _KIND_FIELDS if getattr(self, f) is not None}
        if not required <= given or not given <= required | allowed:
            raise ValueError(f"a {self.line_kind} line needs {sorted(required)} and may add {sorted(allowed)}")
        if self.stage not in _LINE_STAGES.get(self.line_kind, frozenset({"settled", "denied"})):
            raise ValueError(f"a {self.line_kind} line cannot be {self.stage}")
        if self.supplier is not None and self.supplier == self.mandate:
            raise ValueError("a mandate cannot hire itself")
        if self.allocations is not None:
            if self.line_kind not in ("sale", "hire") or self.order is not None:
                raise ValueError("only a sale or a hire without its own order may be split across orders")
            if len({a.order for a in self.allocations}) != len(self.allocations):
                raise ValueError("an order appears twice in one split")
            if sum(int(a.amount) for a in self.allocations) > self.money.units:
                raise ValueError("a split is larger than the payment")
        return self


def not_on(line_kind: str) -> frozenset[str]:
    """The fields that a line of this kind may not hold."""
    required, allowed = _LINE_FIELDS[line_kind]
    return _KIND_FIELDS - required - allowed | (frozenset() if line_kind in ("sale", "hire") else {"allocations"})


class Coverage(_Record):
    """The operator's statement that a mandate's bills or receipts are complete for an interval.

    Without one, a missing bill cannot be told from no bill, so the result stays unknown.
    """

    kind: Literal["coverage"]
    mandate: Ref
    period_start: str
    period_end: str
    bills_complete: bool
    receipts_complete: bool

    _t = field_validator("period_start", "period_end", mode="before")(_time)

    @model_validator(mode="after")
    def _check(self) -> "Coverage":
        _interval(self.period_start, self.period_end)
        return self


class Balance(_Record):
    """What one account held in one asset at one instant, as its provider reported it."""

    kind: Literal["balance"]
    account_ref: Ref
    at: str
    total: Money
    locked: Atomic = "0"
    reserved: Atomic = "0"
    credit_pool: Optional[Ref] = None

    _t = field_validator("at", mode="before")(_time)


class Commitment(_Record):
    """Money a mandate has promised and not yet spent."""

    kind: Literal["commitment"]
    mandate: Ref
    money: Money
    made_at: str
    due_at: Optional[str] = None
    closed_at: Optional[str] = None  # released, or replaced by the settled line
    account_ref: Optional[Ref] = None

    _t = field_validator("made_at", "due_at", "closed_at", mode="before")(_time)


class RouteLeg(_Record):
    """One leg of a payment that crossed networks. It is transport: it never adds a dollar.

    ``instrument`` is an opaque reference made inside the tenant's boundary
    from the origin network, deposit address and memo. Never the raw values.
    """

    kind: Literal["route_leg"]
    operation: Ref
    protocol: Ref
    leg: Literal["origin_deposit", "message_sent", "message_verified", "message_delivered",
                 "destination_payout", "refund_return", "buffer_return"]
    state: Literal["reported", "final", "failed", "held", "reorged"]
    network: Ref
    at: str
    instrument: Optional[Ref] = None
    money: Optional[Money] = None
    tx_ref: Optional[Ref] = None
    position: Optional[Ref] = None  # block hash and log index
    replaces: Optional[Ref] = None

    _t = field_validator("at", mode="before")(_time)


class Decision(_Record):
    """Who or what chose one operation, and how it was approved. A signature alone never shows this."""

    kind: Literal["decision"]
    operation: Ref
    at: str
    chosen_by: Literal["person", "script", "scheduled_job", "model", "several", "unknown"]
    approval: Literal["person_approved", "within_rules", "none", "unknown"] = "unknown"
    approver_ref: Optional[Ref] = None
    run_ref: Optional[Ref] = None
    policy_version: Optional[Ref] = None

    _t = field_validator("at", mode="before")(_time)


class Move(_Record):
    """A stated change to one actor. Without one, two actors that look alike stay two actors."""

    kind: Literal["move"]
    actor_ref: Ref
    what: Literal["model", "host", "signer", "network", "account", "platform"]
    before: Ref
    after: Ref
    at: str
    proof: Literal["provider_record", "signed_statement", "tenant_declared"]

    _t = field_validator("at", mode="before")(_time)

    @model_validator(mode="after")
    def _check(self) -> "Move":
        if self.before == self.after:
            raise ValueError("a move needs two different values")
        return self


class ReportingGroup(_Record):
    """Organizations of this tenant that one named person allowed to be read as one group."""

    kind: Literal["group"]
    organizations: list[Ref] = Field(min_length=1, max_length=50)
    authorized_by: Ref
    valid_from: str
    valid_to: Optional[str] = None

    _t = field_validator("valid_from", "valid_to", mode="before")(_time)


class Rights(_Record):
    """What the tenant allows this evidence to be used for, and until when."""

    kind: Literal["rights"]
    purpose: Purpose
    granted_by: Ref
    valid_from: str
    valid_to: Optional[str] = None
    withdrawn_at: Optional[str] = None
    retention_days: Optional[int] = Field(default=None, ge=1, le=3650)

    _t = field_validator("valid_from", "valid_to", "withdrawn_at", mode="before")(_time)


class Review(_Record):
    """One person's review of one signal. Aether writes it when they open or close it. No tenant system sends one.

    ``record_id`` is the signal. It says what the signal was about, so that it
    still reads once the records behind the signal have been put right.
    """

    kind: Literal["review"]
    signal_kind: Ref
    state: Literal["open", "closed"]
    opened_at: str
    opened_by: Ref
    outcome: Optional[Literal["explained", "records_fixed", "loss_confirmed"]] = None
    closed_at: Optional[str] = None
    closed_by: Optional[Ref] = None
    case_id: Optional[Ref] = None  # the Work Evidence case opened with it
    operation: Optional[Ref] = None
    order: Optional[Ref] = None
    mandate: Optional[Ref] = None

    _t = field_validator("opened_at", "closed_at", mode="before")(_time)

    @model_validator(mode="after")
    def _check(self) -> "Review":
        if len({self.state == "closed", *(x is not None for x in (self.outcome, self.closed_at, self.closed_by))}) > 1:
            raise ValueError("a closed review needs an outcome, a time and a person, and an open one has none")
        return self


Words = Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f]+$")]


class SharedOrder(_Model):
    reference: Ref  # what both sides call it
    order: Ref  # this tenant's own order


class Share(_Record):
    """This tenant's half of an agreement to look at named orders with another tenant. Aether writes it.

    Nothing is shown unless the other tenant holds the other half and both are active.
    """

    kind: Literal["share"]
    state: Literal["offered", "answered", "active", "ended"]
    own_name: Words  # how this tenant chose to be called
    purpose: Words
    orders: list[SharedOrder] = Field(min_length=1, max_length=100)
    until: str
    opened_at: str
    opened_by: Ref
    code_digest: Optional[Ref] = None
    peer: Optional[Ref] = None
    peer_name: Optional[Words] = None
    ended_at: Optional[str] = None
    ended_by: Optional[Ref] = None

    _t = field_validator("until", "opened_at", "ended_at", mode="before")(_time)

    @model_validator(mode="after")
    def _check(self) -> "Share":
        if len({o.reference for o in self.orders}) != len(self.orders) or len({o.order for o in self.orders}) != len(self.orders):
            raise ValueError("a reference or an order appears twice")
        if (self.state == "offered") != (self.code_digest is not None):
            raise ValueError("an offer has a code until it is answered or ended")
        if self.state in ("answered", "active") and self.peer is None:
            raise ValueError("an answered share names the other side")
        return self


Record = Annotated[
    Union[Mandate, AccountLink, Engagement, Line, Coverage, Balance, Commitment, RouteLeg, ReportingGroup, Rights,
          Decision, Move, Review, Share],
    Field(discriminator="kind"),
]
# What a tenant may send, and all that a figure may read. Reviews and shares are left out: only Aether writes them.
KINDS: tuple[str, ...] = ("mandate", "account_link", "engagement", "line", "coverage", "balance",
                          "commitment", "route_leg", "group", "rights", "decision", "move")
_ADAPTER: TypeAdapter[Any] = TypeAdapter(Record)

# Fields that may name a person or a personal wallet. Erasure replaces them.
PERSON_FIELDS: dict[str, tuple[str, ...]] = {
    "mandate": ("actor_ref", "organization", "allowed_payees"),  # a person can trade in their own name
    "account_link": ("actor_ref", "account_ref"),
    "engagement": ("buyer", "supplier", "commissioned_by", "executed_by"),
    "line": ("supplier", "payer", "paid_by", "account_ref"),
    "balance": ("account_ref",),
    "commitment": ("account_ref",),
    "group": ("authorized_by", "organizations"),
    "rights": ("granted_by",),
    "decision": ("approver_ref",),
    "move": ("actor_ref", "before", "after"),
    "review": ("opened_by", "closed_by"),
    "share": ("opened_by", "ended_by", "own_name", "peer_name"),  # a person can trade in their own name
}


def _interval(start: str, end: Optional[str]) -> None:
    if end is not None and parse_time(end, "end") <= parse_time(start, "start"):
        raise ValueError("an interval must end after it starts")


def parse_record(value: Mapping[str, Any]) -> Any:
    """Validate one record. The error names the field and never repeats the value."""
    try:
        return _ADAPTER.validate_python(dict(value))
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        where = ".".join(str(p) for p in first["loc"]) or "record"
        raise ContractError(f"{where}: {first['msg']}") from None


def body(record: Any) -> dict[str, Any]:
    return record.model_dump(mode="json", exclude_none=True)


def record_digest(record: Any) -> str:
    return sha256_digest(body(record))


__all__ = [name for name in dir() if not name.startswith("_")]

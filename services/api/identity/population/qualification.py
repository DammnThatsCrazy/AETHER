"""Population qualification (C6): typed definitions, a compiled plan, an explained evaluation.

A population definition is a boolean expression over typed predicates:

    {"op": "all", "args": [
        {"kind": "semantic_fact", "action": "purchased", "min_count": 2, "within_days": 30},
        {"op": "not", "args": [{"kind": "population", "population_id": "pop-churned"}]}]}

* ``PopulationExpression``: ``all`` / ``any`` / ``not`` (exactly one argument).
* Predicates: ``semantic_fact`` (an action on an object, optionally counted in a
  window), ``graph`` (an edge to a target), ``metric`` (a computation-registry
  value compared to a threshold), ``attribution`` (credit from a campaign or
  channel) and ``population`` (membership in another population).

:func:`compile_definition` validates the expression (depth, size, vocabulary)
and returns a :class:`QualificationPlan` whose predicates are ordered cheapest
first (semantic facts first, population references last). :func:`evaluate`
runs the plan over candidate entities with one resolver per predicate kind and
three-valued logic: a predicate is true, false or **unknown** (no evidence or
no resolver), and unknown is never read as false. Each entity gets an
explanation listing which predicates matched, failed or were unknown.
:func:`apply_qualification` writes the outcome through the existing
``PopulationMembershipGovernor``: qualified entities join, previously active
members that now fail leave, and unknown outcomes change nothing.

Raw-dict definitions (``{"filters": [{"field", "op", "value"}]}``) go through
:func:`legacy_definition`, which maps each filter to a ``metric`` predicate on a
profile attribute and marks the definition as adapted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Awaitable, Callable, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_DEPTH = 8
MAX_PREDICATES = 64
#: Cheapest-first evaluation order by predicate kind.
KIND_COST = {"semantic_fact": 0, "tenant_surface": 0, "metric": 1, "attribution": 2, "graph": 3,
             "population": 4}
COMPARATORS = ("gt", "gte", "lt", "lte", "eq", "neq")


class QualificationError(ValueError):
    """A definition that cannot be compiled."""


class _Predicate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SemanticFactPredicate(_Predicate):
    kind: Literal["semantic_fact"] = "semantic_fact"
    action: str = Field(min_length=1, max_length=96)
    object_kind: Optional[str] = Field(default=None, max_length=64)
    object_id: Optional[str] = Field(default=None, max_length=256)
    min_count: int = Field(default=1, ge=1, le=1_000_000)
    within_days: Optional[int] = Field(default=None, ge=1, le=3650)

    @field_validator("action")
    @classmethod
    def _known_action(cls, value: str) -> str:
        from shared.semantic.generated_registry import SEMANTIC_ACTIONS

        if value not in SEMANTIC_ACTIONS:
            raise ValueError(f"unknown semantic action {value!r}")
        return value


class GraphPredicate(_Predicate):
    kind: Literal["graph"] = "graph"
    edge_type: str = Field(min_length=1, max_length=96)
    target_id: Optional[str] = Field(default=None, max_length=256)
    direction: Literal["out", "in"] = "out"


class MetricPredicate(_Predicate):
    kind: Literal["metric"] = "metric"
    metric: str = Field(min_length=1, max_length=128)
    op: Literal["gt", "gte", "lt", "lte", "eq", "neq"]
    value: Decimal
    #: ``computation`` = a computation-registry definition id; ``profile_attribute``
    #: = a raw profile field (legacy definitions only).
    source: Literal["computation", "profile_attribute"] = "computation"


class AttributionPredicate(_Predicate):
    kind: Literal["attribution"] = "attribution"
    campaign_id: Optional[str] = Field(default=None, max_length=256)
    channel: Optional[str] = Field(default=None, max_length=96)
    min_credit: Decimal = Field(default=Decimal("0"), ge=0)


class PopulationRefPredicate(_Predicate):
    kind: Literal["population"] = "population"
    population_id: str = Field(min_length=1, max_length=256)


class TenantSurfacePredicate(_Predicate):
    """WO-15: entities active on a tenant surface (``any``) or on every listed one (``all``)."""

    kind: Literal["tenant_surface"] = "tenant_surface"
    tenant_surface_ids: tuple[str, ...] = Field(min_length=1, max_length=8)
    match: Literal["any", "all"] = "any"


Predicate = Annotated[
    Union[SemanticFactPredicate, GraphPredicate, MetricPredicate, AttributionPredicate,
          PopulationRefPredicate, TenantSurfacePredicate],
    Field(discriminator="kind"),
]


class PopulationExpression(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    op: Literal["all", "any", "not"]
    args: list[Union["PopulationExpression", Predicate]] = Field(min_length=1)

    @field_validator("args")
    @classmethod
    def _not_takes_one(cls, value: list, info: Any) -> list:
        if info.data.get("op") == "not" and len(value) != 1:
            raise ValueError("'not' takes exactly one argument")
        return value


class PopulationDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    entity_kind: str = Field(default="user", max_length=64)
    expression: Union[PopulationExpression, Predicate]
    #: Set by :func:`legacy_definition`; a typed definition leaves it False.
    adapted_from_legacy: bool = False


PopulationExpression.model_rebuild()


@dataclass(frozen=True)
class PlannedPredicate:
    key: str  # stable path in the expression, e.g. "0.1"
    predicate: Any


@dataclass(frozen=True)
class QualificationPlan:
    definition: PopulationDefinition
    predicates: tuple[PlannedPredicate, ...]  # cheapest first
    kinds: frozenset[str]
    population_refs: frozenset[str]


def _walk(node: Any, path: str, depth: int, out: list[PlannedPredicate]) -> None:
    if depth > MAX_DEPTH:
        raise QualificationError(f"expression deeper than {MAX_DEPTH}")
    if isinstance(node, PopulationExpression):
        for index, arg in enumerate(node.args):
            _walk(arg, f"{path}.{index}" if path else str(index), depth + 1, out)
        return
    out.append(PlannedPredicate(path or "0", node))
    if len(out) > MAX_PREDICATES:
        raise QualificationError(f"more than {MAX_PREDICATES} predicates")


def compile_definition(definition: PopulationDefinition | dict) -> QualificationPlan:
    """Validate and plan a definition (raw dicts are parsed, legacy ones adapted)."""
    if isinstance(definition, dict):
        definition = parse_definition(definition)
    found: list[PlannedPredicate] = []
    _walk(definition.expression, "", 1, found)
    ordered = tuple(sorted(found, key=lambda p: (KIND_COST[p.predicate.kind], p.key)))
    return QualificationPlan(
        definition=definition,
        predicates=ordered,
        kinds=frozenset(p.predicate.kind for p in ordered),
        population_refs=frozenset(p.predicate.population_id for p in ordered
                                  if p.predicate.kind == "population"),
    )


def parse_definition(raw: dict) -> PopulationDefinition:
    if not isinstance(raw, dict):
        raise QualificationError("a definition is a JSON object")
    if "expression" in raw:
        try:
            return PopulationDefinition.model_validate(raw)
        except Exception as exc:  # noqa: BLE001 - surfaced as a compile error
            raise QualificationError(str(exc)) from exc
    return legacy_definition(raw)


def legacy_definition(raw: dict) -> PopulationDefinition:
    """Adapt ``{"filters": [{"field", "op", "value"}]}`` to an ALL of attribute metrics."""
    filters = raw.get("filters") or []
    if not isinstance(filters, list) or not filters:
        raise QualificationError("legacy definition has no filters to qualify on")
    predicates = []
    for item in filters:
        if not isinstance(item, dict) or item.get("op") not in COMPARATORS:
            raise QualificationError(f"unsupported legacy filter {item!r}")
        try:
            value = Decimal(str(item.get("value")))
        except (InvalidOperation, ValueError) as exc:
            raise QualificationError(f"legacy filter value is not numeric: {item!r}") from exc
        predicates.append(MetricPredicate(metric=str(item.get("field")), op=item["op"], value=value,
                                          source="profile_attribute"))
    expression = predicates[0] if len(predicates) == 1 else PopulationExpression(op="all", args=predicates)
    return PopulationDefinition(expression=expression, adapted_from_legacy=True,
                                entity_kind=str(raw.get("entity_kind") or "user"))


# ── evaluation ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class PredicateOutcome:
    matched: Optional[bool]  # None = unknown
    evidence_refs: tuple[str, ...] = ()
    reason: Optional[str] = None


#: resolver(tenant_id, predicate, entity_ids) -> {entity_id: PredicateOutcome}
Resolver = Callable[[str, Any, list[str]], Awaitable[dict[str, PredicateOutcome]]]


@dataclass
class Qualification:
    entity_id: str
    qualified: Optional[bool]  # None = unknown
    matched: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)

    def explanation(self) -> dict[str, Any]:
        verdict = {True: "included", False: "excluded", None: "unknown"}[self.qualified]
        return {"entity_id": self.entity_id, "verdict": verdict, "matched": self.matched,
                "failed": self.failed, "unknown": self.unknown, "evidence_refs": self.evidence_refs}


def _kleene(op: str, values: list[Optional[bool]]) -> Optional[bool]:
    if op == "not":
        return None if values[0] is None else not values[0]
    if op == "all":
        if any(v is False for v in values):
            return False
        return None if any(v is None for v in values) else True
    if any(v is True for v in values):
        return True
    return None if any(v is None for v in values) else False


def _truth(node: Any, path: str, outcomes: dict[str, PredicateOutcome]) -> Optional[bool]:
    if isinstance(node, PopulationExpression):
        return _kleene(node.op, [_truth(arg, f"{path}.{i}" if path else str(i), outcomes)
                                 for i, arg in enumerate(node.args)])
    return outcomes[path or "0"].matched


def _describe(predicate: Any) -> str:
    fields = predicate.model_dump(exclude_none=True, mode="json")
    kind = fields.pop("kind")
    return kind + "(" + ", ".join(f"{k}={v}" for k, v in sorted(fields.items())) + ")"


async def evaluate(
    plan: QualificationPlan, tenant_id: str, entity_ids: list[str],
    resolvers: dict[str, Resolver],
) -> list[Qualification]:
    """Three-valued evaluation of every candidate, with per-predicate explanations."""
    per_key: dict[str, dict[str, PredicateOutcome]] = {}
    for planned in plan.predicates:
        resolver = resolvers.get(planned.predicate.kind)
        if resolver is None:
            per_key[planned.key] = {e: PredicateOutcome(None, reason="no_resolver") for e in entity_ids}
            continue
        try:
            result = await resolver(tenant_id, planned.predicate, list(entity_ids))
        except Exception as exc:  # noqa: BLE001 - a failing source is unknown, never false
            result = {e: PredicateOutcome(None, reason=f"resolver_error:{type(exc).__name__}")
                      for e in entity_ids}
        per_key[planned.key] = {e: result.get(e, PredicateOutcome(None, reason="no_evidence"))
                                for e in entity_ids}
    out = []
    for entity in entity_ids:
        outcomes = {key: values[entity] for key, values in per_key.items()}
        q = Qualification(entity, _truth(plan.definition.expression, "", outcomes))
        for planned in plan.predicates:
            outcome = outcomes[planned.key]
            label = _describe(planned.predicate)
            bucket = q.matched if outcome.matched is True else (
                q.failed if outcome.matched is False else q.unknown)
            bucket.append(f"{label}: {outcome.reason}" if outcome.reason else label)
            q.evidence_refs.extend(outcome.evidence_refs)
        out.append(q)
    return out


async def apply_qualification(
    governor: Any, population: dict, tenant_id: str, results: list[Qualification],
    active_member_ids: set[str],
) -> dict[str, Any]:
    """Write the outcome through the membership governor; unknown changes nothing."""
    joined, left, unchanged, unknown, denied = [], [], [], [], []
    for q in results:
        if q.qualified is None:
            unknown.append(q.entity_id)
            continue
        if q.qualified and q.entity_id not in active_member_ids:
            try:
                await governor.add_membership(
                    population=population, entity_id=q.entity_id, tenant_id=tenant_id,
                    reason=_reason(q), evidence_refs=q.evidence_refs[:50], source_tag="qualification")
                joined.append(q.entity_id)
            except Exception as exc:  # noqa: BLE001 - consent/rights denial is reported per entity
                denied.append({"entity_id": q.entity_id, "reason": type(exc).__name__})
        elif not q.qualified and q.entity_id in active_member_ids:
            await governor.remove_membership(population=population, entity_id=q.entity_id,
                                             tenant_id=tenant_id, reason=_reason(q))
            left.append(q.entity_id)
        else:
            unchanged.append(q.entity_id)
    return {"joined": joined, "left": left, "unchanged": unchanged, "unknown": unknown,
            "denied": denied, "explanations": [q.explanation() for q in results]}


def _reason(q: Qualification) -> str:
    if q.qualified:
        return "qualified: " + "; ".join(q.matched)[:900]
    return "no longer qualifies: " + "; ".join(q.failed)[:900]


__all__ = [
    "AttributionPredicate",
    "GraphPredicate",
    "MetricPredicate",
    "PlannedPredicate",
    "PopulationDefinition",
    "PopulationExpression",
    "PopulationRefPredicate",
    "PredicateOutcome",
    "Qualification",
    "QualificationError",
    "QualificationPlan",
    "SemanticFactPredicate",
    "apply_qualification",
    "compile_definition",
    "evaluate",
    "legacy_definition",
    "parse_definition",
]

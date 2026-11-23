"""Suggested import mappings: starter templates and per-column guesses.

The analyzer profiles each column (name, inferred type, sensitivity); this
module turns that profile into a mapping the visitor can accept as-is:

1. a tenant template whose header signature matches wins (``source: saved``);
2. otherwise the best-fitting starter template — contacts, orders, products or
   events — matched by column names and types (``source: starter``);
3. columns no template claims stay unmapped and are listed, never guessed into
   a field they might not belong to.

A suggestion is a proposal: it is validated like any mapping, identifier and
other governance-sensitive rules still require approval, and nothing is
written until the visitor accepts. Each suggested column carries a confidence
(``high`` when a template's required column matched by name and type,
``medium`` for a name-only match) so the panel can ask about the uncertain ones.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

_CONFIDENCE_ORDER = {"high": 2, "medium": 1, "low": 0}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")


@dataclass(frozen=True)
class _Slot:
    """One role a template fills from a column (e.g. "the customer's email")."""

    role: str
    names: tuple[str, ...]           # normalized name tokens that identify it
    types: tuple[str, ...] = ()      # inferred types that confirm it
    required: bool = False


@dataclass(frozen=True)
class StarterTemplate:
    template_id: str
    name: str
    description: str
    slots: tuple[_Slot, ...]
    # role → list of (primitive, target_field, transform); constants separately.
    rules: dict[str, tuple[tuple[str, str, str], ...]] = field(default_factory=dict)
    constants: tuple[tuple[str, str, str], ...] = ()   # (primitive, field, value)
    # Constants that only apply when a role is present (role, primitive, field, value).
    role_constants: tuple[tuple[str, str, str, str], ...] = ()


_ID = ("id", "external_id", "uuid")
_EMAIL = ("email", "email_address", "e_mail", "mail")
_PHONE = ("phone", "phone_number", "mobile", "telephone", "tel")
_NAME = ("name", "full_name", "display_name", "customer_name", "contact_name")
_WHEN = ("date", "created_at", "timestamp", "time", "occurred_at", "order_date", "ordered_at",
         "event_time", "datetime")

STARTER_TEMPLATES: tuple[StarterTemplate, ...] = (
    StarterTemplate(
        template_id="starter:contacts",
        name="Contacts",
        description="People and customers: email or phone, name, your own ID",
        slots=(
            _Slot("person_id", ("customer_id", "contact_id", "user_id", "person_id", *_ID)),
            _Slot("email", _EMAIL, ("email",), required=True),
            _Slot("phone", _PHONE, ("phone",)),
            _Slot("name", _NAME),
        ),
        # The person's own ID keys the entity and links its identifier; without
        # one, the email does both (the first rule to claim a field wins).
        rules={
            "person_id": (("entity", "external_id", "trim"), ("identifier", "entity_ref", "trim")),
            "email": (("identifier", "value", "lowercase"), ("entity", "external_id", "lowercase"),
                      ("identifier", "entity_ref", "lowercase")),
            "phone": (("identifier", "value", "trim"),),
            "name": (("entity", "display_name", "trim"),),
        },
        constants=(("entity", "entity_type", "person"),),
        role_constants=(
            ("email", "identifier", "identifier_type", "email"),
            ("phone", "identifier", "identifier_type", "phone"),
        ),
    ),
    StarterTemplate(
        template_id="starter:orders",
        name="Orders",
        description="Orders and transactions: order ID, amount, date, customer",
        slots=(
            _Slot("order_id", ("order_id", "order_number", "transaction_id", "invoice_id")),
            _Slot("amount", ("amount", "total", "order_total", "revenue", "value", "price",
                             "subtotal"), ("integer", "float"),
                  required=True),
            _Slot("when", _WHEN, ("datetime", "date")),
            _Slot("customer", ("customer_email", "email", "customer_id", "user_id", "customer")),
            _Slot("currency", ("currency", "currency_code")),
        ),
        rules={
            "order_id": (("action", "resource_ref", "trim"),),
            "amount": (("metric", "value", "to_number"),),
            "when": (("action", "occurred_at", "to_timestamp"),
                     ("metric", "observed_at", "to_timestamp")),
            "customer": (("action", "entity_ref", "trim"), ("metric", "entity_ref", "trim")),
            "currency": (("metric", "unit", "uppercase"),),
        },
        constants=(("action", "action_type", "order_placed"), ("metric", "metric_name", "order_value")),
    ),
    StarterTemplate(
        template_id="starter:products",
        name="Products",
        description="Your catalog: SKU or product ID, title, price",
        slots=(
            _Slot("sku", ("sku", "product_id", "item_id", "variant_id", *_ID), required=True),
            _Slot("title", ("title", "product_name", "name", "product_title", "item_name"),
                  required=True),
            _Slot("price", ("price", "unit_price", "list_price", "amount"),
                  ("integer", "float")),
        ),
        rules={
            "sku": (("resource", "external_id", "trim"), ("metric", "entity_ref", "trim")),
            "title": (("resource", "name", "trim"),),
            "price": (("metric", "value", "to_number"),),
        },
        constants=(("resource", "resource_type", "product"),),
        role_constants=(("price", "metric", "metric_name", "price"),),
    ),
    StarterTemplate(
        template_id="starter:events",
        name="Events",
        description="Things people did: event name, time, who did it",
        slots=(
            _Slot("event", ("event", "event_name", "event_type", "action", "activity"),
                  required=True),
            _Slot("when", _WHEN, ("datetime", "date"), required=True),
            _Slot("who", ("user_id", "email", "customer_id", "anonymous_id", "person_id",
                          "contact_id")),
            _Slot("properties", ("properties", "props", "metadata", "attributes")),
        ),
        rules={
            "event": (("action", "action_type", "trim"),),
            "when": (("action", "occurred_at", "to_timestamp"),),
            "who": (("action", "entity_ref", "trim"),),
            "properties": (("action", "properties", "json_parse"),),
        },
    ),
)


@dataclass
class _Match:
    template: StarterTemplate
    columns: dict[str, tuple[str, str]]   # role → (column name, confidence)

    @property
    def score(self) -> tuple[int, int, int]:
        required = [s for s in self.template.slots if s.required]
        required_hits = sum(1 for s in required if s.role in self.columns)
        high = sum(1 for _, conf in self.columns.values() if conf == "high")
        return (int(required_hits == len(required)), len(self.columns), high)


def _match(template: StarterTemplate, columns: list[dict]) -> _Match:
    taken: set[str] = set()
    found: dict[str, tuple[str, str]] = {}
    for slot in template.slots:
        best: Optional[tuple[tuple[int, int], str, str]] = None
        for column in columns:
            name = column.get("name") or ""
            if name in taken:
                continue
            norm = _norm(name)
            exact = norm in slot.names
            if exact or any(norm.endswith("_" + token) for token in slot.names if len(token) > 3):
                typed = not slot.types or column.get("inferred_type") in slot.types
                # An exact name beats a suffix match; a confirming type raises confidence.
                rank = (int(exact), int(typed))
                confidence = "high" if exact and typed else "medium"
                if best is None or rank > best[0]:
                    best = (rank, name, confidence)
        if best:
            found[slot.role] = (best[1], best[2])
            taken.add(best[1])
    return _Match(template, found)


def _rules_for(match: _Match) -> tuple[list[dict], list[dict]]:
    template = match.template
    fields: list[dict] = []
    per_column: list[dict] = []
    seen_targets: set[tuple[str, str]] = set()
    for role, (column, confidence) in match.columns.items():
        targets = []
        for primitive, target, transform in template.rules.get(role, ()):
            if (primitive, target) in seen_targets:
                continue  # one source per field (e.g. email and phone both identifiers)
            seen_targets.add((primitive, target))
            fields.append({"source_column": column, "primitive": primitive,
                           "target_field": target, "transform": transform,
                           "required": False})
            targets.append(f"{primitive}.{target}")
        per_column.append({"column": column, "role": role, "confidence": confidence,
                           "targets": targets, "mapped": bool(targets)})
    present_primitives = {f["primitive"] for f in fields}
    constants = list(template.constants) + [
        (primitive, target, value) for role, primitive, target, value in template.role_constants
        if role in match.columns and any(
            c["role"] == role and c["mapped"] for c in per_column)
    ]
    for primitive, target, value in constants:
        if primitive in present_primitives and (primitive, target) not in seen_targets:
            seen_targets.add((primitive, target))
            fields.append({"source_column": "", "primitive": primitive, "target_field": target,
                           "transform": "none", "required": False, "constant": value})
    return fields, per_column


def suggest_mapping(columns: list[dict], *, saved_template: Optional[dict] = None) -> dict:
    """The mapping to propose for these profiled columns.

    ``columns`` are analyzer profiles (``name``, ``inferred_type``,
    ``sensitivity``). ``saved_template`` is the tenant template whose header
    signature matched, if any.
    """
    names = [c.get("name") for c in columns if c.get("name")]
    if saved_template and saved_template.get("fields"):
        fields = [dict(f) for f in saved_template["fields"]]
        mapped = {f.get("source_column") for f in fields if f.get("source_column")}
        return {
            "source": "saved",
            "template": {"id": saved_template.get("id"), "name": saved_template.get("name")},
            "fields": fields,
            "columns": [{"column": n, "role": None, "confidence": "high", "mapped": n in mapped,
                         "targets": [f"{f['primitive']}.{f['target_field']}" for f in fields
                                     if f.get("source_column") == n]} for n in names],
            "unmapped": [n for n in names if n not in mapped],
        }
    matches = sorted((_match(t, columns) for t in STARTER_TEMPLATES), key=lambda m: m.score, reverse=True)
    best = matches[0] if matches else None
    if not best or not best.score[0]:
        return {"source": "none", "template": None, "fields": [],
                "columns": [{"column": n, "role": None, "confidence": "low", "mapped": False,
                             "targets": []} for n in names],
                "unmapped": names,
                "starter_templates": [_starter_view(t) for t in STARTER_TEMPLATES]}
    fields, per_column = _rules_for(best)
    mapped = {c["column"] for c in per_column if c["mapped"]}
    for name in names:
        if name not in {c["column"] for c in per_column}:
            per_column.append({"column": name, "role": None, "confidence": "low", "mapped": False,
                               "targets": []})
    order = {n: i for i, n in enumerate(names)}
    per_column.sort(key=lambda c: order.get(c["column"], len(order)))
    return {
        "source": "starter",
        "template": _starter_view(best.template),
        "fields": fields,
        "columns": per_column,
        "unmapped": [n for n in names if n not in mapped],
        "starter_templates": [_starter_view(t) for t in STARTER_TEMPLATES],
    }


def starter_mapping(template_id: str, columns: list[dict]) -> dict:
    """Map with one chosen starter template (the visitor switched templates)."""
    template = next((t for t in STARTER_TEMPLATES if t.template_id == template_id), None)
    if template is None:
        raise KeyError(template_id)
    fields, per_column = _rules_for(_match(template, columns))
    names = [c.get("name") for c in columns if c.get("name")]
    mapped = {c["column"] for c in per_column if c["mapped"]}
    return {"source": "starter", "template": _starter_view(template), "fields": fields,
            "columns": per_column + [{"column": n, "role": None, "confidence": "low", "mapped": False,
                                      "targets": []} for n in names if n not in {c["column"] for c in per_column}],
            "unmapped": [n for n in names if n not in mapped],
            "starter_templates": [_starter_view(t) for t in STARTER_TEMPLATES]}


def _starter_view(template: StarterTemplate) -> dict:
    return {"id": template.template_id, "name": template.name, "description": template.description}


__all__ = ["STARTER_TEMPLATES", "StarterTemplate", "starter_mapping", "suggest_mapping"]

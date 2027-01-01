"""Stored source-authority rules and the one reader that applies them to facts.

Rules and equivalence keys live in ``source_authority_rules`` and
``observation_equivalence_keys``. A rule is never edited: it is closed at a time
and a new one starts, so an answer for a past ``as_of`` can be given again. A
row without ``tenant_id`` is a global rule.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional
from uuid import uuid4

from shared.semantic.source_authority import AuthorityRule, EquivalenceKey, Statement, assess, parse_window
from shared.semantic.store import SemanticFactStore

MAX_RULES = 200
MAX_FACTS = 500
#: The property a fact states about its object. Facts carry no other comparable value.
VALUE = "value"


def _list(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        value = json.loads(value)
    return tuple(str(item) for item in value or ())


def _rule(row: dict[str, Any]) -> AuthorityRule:
    return AuthorityRule(
        rule_id=row["rule_id"], domain=row["domain"], property_path=row["property_path"],
        source_precedence=_list(row["source_precedence"]), conflict_strategy=row["conflict_strategy"] or "precedence",
        valid_from=row["valid_from"], valid_to=row["valid_to"], tenant_id=row["tenant_id"],
        environment_id=row["environment_id"], policy_ref=row["policy_ref"])


def _key(row: dict[str, Any]) -> EquivalenceKey:
    return EquivalenceKey(
        key_id=row["key_id"], domain=row["domain"], key_components=_list(row["key_components"]),
        candidate_types=_list(row["candidate_types"]), window=parse_window(row["equivalence_window"]),
        normalization_rules=_list(row["normalization_rules"]), dedupe_policy=row["semantic_dedupe_policy"] or "collapse",
        tenant_id=row["tenant_id"], environment_id=row["environment_id"],
        valid_from=row.get("valid_from"), valid_to=row.get("valid_to"))


def _window_text(window: Optional[timedelta]) -> Optional[str]:
    return window and f"PT{int(window.total_seconds())}S"


def key_view(key: EquivalenceKey) -> dict[str, Any]:
    return {
        "key_id": key.key_id, "domain": key.domain, "key_components": list(key.key_components),
        "candidate_types": list(key.candidate_types), "equivalence_window": _window_text(key.window),
        "normalization_rules": list(key.normalization_rules), "semantic_dedupe_policy": key.dedupe_policy,
        "valid_from": key.valid_from and key.valid_from.isoformat(),
        "valid_to": key.valid_to and key.valid_to.isoformat(),
        "tenant_id": key.tenant_id, "environment_id": key.environment_id,
    }


def rule_view(rule: AuthorityRule) -> dict[str, Any]:
    return {
        "rule_id": rule.rule_id, "domain": rule.domain, "property_path": rule.property_path,
        "source_precedence": list(rule.source_precedence), "conflict_strategy": rule.conflict_strategy,
        "valid_from": rule.valid_from and rule.valid_from.isoformat(),
        "valid_to": rule.valid_to and rule.valid_to.isoformat(),
        "tenant_id": rule.tenant_id, "environment_id": rule.environment_id, "policy_ref": rule.policy_ref,
    }


class SourceAuthorityStore:
    _rules: dict[str, dict[str, Any]] = {}
    _keys: dict[str, dict[str, Any]] = {}

    def __init__(self, pool: Any = None) -> None:
        self._given = pool

    async def _pool(self) -> Any:
        from repositories.repos import get_pool

        return self._given or await get_pool()

    async def rules(self, tenant_id: Optional[str], domain: Optional[str] = None) -> list[AuthorityRule]:
        """A tenant's rules and the global ones; with no tenant, only the global ones."""
        return [_rule(row) for row in await self._read("source_authority_rules", self._rules, tenant_id, domain)]

    async def keys(self, tenant_id: Optional[str], domain: Optional[str] = None) -> list[EquivalenceKey]:
        return [_key(row) for row in await self._read("observation_equivalence_keys", self._keys, tenant_id, domain)]

    async def _read(self, table: str, memory: dict, tenant_id: Optional[str], domain: Optional[str]) -> list[dict]:
        pool = await self._pool()
        if pool is None:
            rows = [row for row in memory.values() if row["tenant_id"] in (None, tenant_id)
                    and (domain is None or row["domain"] == domain)]
        else:
            rows = [dict(row) for row in await pool.fetch(
                f"SELECT * FROM {table} WHERE (tenant_id IS NULL OR tenant_id = $1) "
                f"AND ($2::text IS NULL OR domain = $2) ORDER BY created_at DESC LIMIT {MAX_RULES + 1}",
                tenant_id, domain)]
        if len(rows) > MAX_RULES:
            # Leaving rules out could silently change which one decides.
            raise RuntimeError("too many source-authority rules to evaluate")
        return rows

    async def add_rule(
        self, *, domain: str, property_path: str, source_precedence: list[str], conflict_strategy: str,
        valid_from: Optional[datetime], valid_to: Optional[datetime], tenant_id: Optional[str],
        environment_id: Optional[str], policy_ref: Optional[str],
    ) -> AuthorityRule:
        now = datetime.now(timezone.utc)
        # An open start would rewrite every past answer, so a rule starts now unless a time is given.
        rule = AuthorityRule(
            rule_id=f"sar_{uuid4().hex}", domain=domain, property_path=property_path,
            source_precedence=tuple(source_precedence), conflict_strategy=conflict_strategy,
            valid_from=valid_from or now, valid_to=valid_to, tenant_id=tenant_id, environment_id=environment_id,
            policy_ref=policy_ref)
        row = {**{name: getattr(rule, name) for name in (
            "rule_id", "domain", "property_path", "conflict_strategy", "valid_from", "valid_to", "policy_ref",
            "tenant_id", "environment_id")}, "source_precedence": list(rule.source_precedence)}
        pool = await self._pool()
        if pool is None:
            self._rules[rule.rule_id] = row
            return rule
        await pool.execute(
            "INSERT INTO source_authority_rules (rule_id, domain, property_path, source_precedence, conflict_strategy, "
            "valid_from, valid_to, policy_ref, tenant_id, environment_id) VALUES ($1,$2,$3,$4::jsonb,$5,$6,$7,$8,$9,$10)",
            rule.rule_id, domain, property_path, json.dumps(list(rule.source_precedence)), conflict_strategy,
            rule.valid_from, valid_to, policy_ref, tenant_id, environment_id)
        return rule

    async def close_rule(self, rule_id: str, *, tenant_id: Optional[str], at: Optional[datetime] = None) -> bool:
        """End an open rule now. False when this scope has no such open rule."""
        return await self._close("source_authority_rules", "rule_id", self._rules, rule_id, tenant_id, at)

    async def add_key(
        self, *, domain: str, key_components: list[str], candidate_types: list[str],
        equivalence_window: Optional[str], normalization_rules: list[str], semantic_dedupe_policy: str,
        valid_from: Optional[datetime], valid_to: Optional[datetime], tenant_id: Optional[str],
        environment_id: Optional[str],
    ) -> EquivalenceKey:
        """Keys are closed and never edited, like rules, and start now unless a time is given."""
        row = {
            "key_id": f"oek_{uuid4().hex}", "domain": domain, "key_components": list(key_components),
            "candidate_types": list(candidate_types), "equivalence_window": equivalence_window,
            "normalization_rules": list(normalization_rules), "semantic_dedupe_policy": semantic_dedupe_policy,
            "tenant_id": tenant_id, "environment_id": environment_id,
            "valid_from": valid_from or datetime.now(timezone.utc), "valid_to": valid_to}
        key = _key(row)
        pool = await self._pool()
        if pool is None:
            self._keys[key.key_id] = row
            return key
        await pool.execute(
            "INSERT INTO observation_equivalence_keys (key_id, domain, key_components, candidate_types, "
            "equivalence_window, normalization_rules, semantic_dedupe_policy, tenant_id, environment_id, valid_from, "
            "valid_to) VALUES ($1,$2,$3::jsonb,$4::jsonb,$5,$6::jsonb,$7,$8,$9,$10,$11)",
            *(json.dumps(value) if isinstance(value, list) else value for value in row.values()))
        return key

    async def close_key(self, key_id: str, *, tenant_id: Optional[str], at: Optional[datetime] = None) -> bool:
        """End an open key now. False when this scope has no such open key."""
        return await self._close("observation_equivalence_keys", "key_id", self._keys, key_id, tenant_id, at)

    async def _close(self, table: str, column: str, memory: dict, row_id: str, tenant_id: Optional[str],
                     at: Optional[datetime]) -> bool:
        at = at or datetime.now(timezone.utc)
        pool = await self._pool()
        if pool is None:
            row = memory.get(row_id)
            if (row is None or row["tenant_id"] != tenant_id or (row["valid_to"] and row["valid_to"] <= at)
                    or (row["valid_from"] and row["valid_from"] >= at)):
                return False
            row["valid_to"] = at
            return True
        return await pool.fetchval(
            f"UPDATE {table} SET valid_to = $3 WHERE {column} = $1 AND tenant_id IS NOT DISTINCT FROM $2 "
            f"AND (valid_to IS NULL OR valid_to > $3) AND (valid_from IS NULL OR valid_from < $3) RETURNING {column}",
            row_id, tenant_id, at) is not None


def _statement(row: dict[str, Any]) -> Optional[Statement]:
    if row["value_amount"] is None or not row["value_currency"]:
        return None
    data = row["data"]
    data = json.loads(data) if isinstance(data, str) else data
    origin = data.get("provenance") or {}
    # The same spelling for 5, 5.0 and 5.00, as in SemanticValue.
    amount = format(Decimal(str(row["value_amount"])).normalize(), "f")
    return Statement(
        statement_id=row["fact_id"], value=f"{amount} {row['value_currency']}",
        occurred_at=row["occurred_at"], observed_at=row["observed_at"] or row["occurred_at"],
        provider=origin.get("provider") or "", account_id=origin.get("accountId") or "",
        connection_id=origin.get("connectionId") or "", source_type=row["source_type"],
        object_id=row["object_id"] or "", action=row["action"])


async def assess_object(
    tenant_id: str, *, object_kind: str, object_id: str, as_of: Optional[datetime] = None,
    environment_id: Optional[str] = None, facts: Optional[SemanticFactStore] = None,
    store: Optional[SourceAuthorityStore] = None,
) -> dict[str, Any]:
    """Which value stands for one object, per observation, and what it rests on."""
    as_of = as_of or datetime.now(timezone.utc)
    facts, store = facts or SemanticFactStore(), store or SourceAuthorityStore()
    rows = await facts.for_object(tenant_id, object_kind, object_id, known_at=as_of, limit=MAX_FACTS + 1)
    statements = [statement for row in rows[:MAX_FACTS] if (statement := _statement(row)) is not None]
    answers = assess(
        statements, domain=object_kind, property_path=VALUE, tenant_id=tenant_id, as_of=as_of,
        environment_id=environment_id, rules=await store.rules(tenant_id, object_kind),
        keys=await store.keys(tenant_id, object_kind))
    return {"object_kind": object_kind, "object_id": object_id, "property": VALUE, "as_of": as_of.isoformat(),
            "environment_id": environment_id, "facts_read": min(len(rows), MAX_FACTS),
            "facts_without_value": len(rows[:MAX_FACTS]) - len(statements),
            "complete": len(rows) <= MAX_FACTS, "observations": answers}


async def standing_for_actors(
    tenant_id: str, actor_ids: list[str], *, as_of: Optional[datetime] = None, limit: int = 10,
    facts: Optional[SemanticFactStore] = None, store: Optional[SourceAuthorityStore] = None,
) -> dict[str, Any]:
    """How well the values on a person's newest objects are supported. Counts and object ids, no values."""
    as_of = as_of or datetime.now(timezone.utc)
    facts, store = facts or SemanticFactStore(), store or SourceAuthorityStore()
    objects = await facts.valued_objects(tenant_id, actor_ids, known_at=as_of, limit=limit + 1)
    by_standing: dict[str, int] = {}
    disputed = []
    for kind, object_id in objects[:limit]:
        answer = await assess_object(tenant_id, object_kind=kind, object_id=object_id, as_of=as_of, facts=facts,
                                     store=store)
        for observation in answer["observations"]:
            by_standing[observation["standing"]] = by_standing.get(observation["standing"], 0) + 1
            if observation["standing"] == "disputed":
                disputed.append({"object_kind": kind, "object_id": object_id, "action": observation["action"],
                                 "reason": observation["reason"]})
    return {"objects": len(objects[:limit]), "complete": len(objects) <= limit, "byStanding": by_standing,
            "disputed": disputed}


__all__ = ["SourceAuthorityStore", "assess_object", "key_view", "rule_view", "standing_for_actors"]

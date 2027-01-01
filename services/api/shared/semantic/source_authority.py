"""Which source is believed when several state the same thing, and what that is worth.

Semantic facts from different sources can describe one object: an order in the
shop, the same order reported by the website, and its payment. They may agree,
repeat each other or contradict each other. This module answers, for one object
and one property, at one moment:

* which value stands, and by which rule;
* whether the sources that agree are really independent;
* whether the value is only reported or was verified.

It is pure. Rules and facts come from the caller, nothing is written, and no
fact is removed or changed because another one is preferred.

**Comparable.** Statements are compared only inside one observation. Without an
equivalence key, all statements about the object with the same action are one
observation. A key can name further components and a time window, so that two
separate payments of one invoice are not read as a contradiction.

**One voice per source.** A later statement of the same provider account
replaces its earlier one. A webhook and a poll of one account are one source.

**Independence.** Sources with the same upstream count once, however many they
are. Two chain explorers repeat one chain; they do not confirm each other.

**Rules.** A rule orders sources for one ``(domain, property)``; authority is
never a general statement about a provider. A tenant's rule goes before a
global one, and a rule for the environment before one for any environment. A
rule counts from ``valid_from`` until just before ``valid_to``, judged at
``as_of``. Without a rule, or when the rule does not decide, a contradiction
stays ``disputed`` and no value is chosen.

**Standing.** ``reported`` rests on one independent upstream and
``corroborated`` on two or more. Agreement never becomes ``verified``: only a
source that checked the fact itself can say that.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from typing import Any, Iterable, Literal, Mapping, Optional

CONFLICT_STRATEGIES = ("precedence", "latest", "hold")
DEDUPE_POLICIES = ("collapse", "keep")
NORMALIZATIONS = ("lowercase", "strip")
KEY_COMPONENTS = ("object_id", "action", "value", "provider", "account_id", "connection_id")

#: Providers that read the same upstream. Anything else is its own upstream.
SHARED_UPSTREAMS: Mapping[str, str] = MappingProxyType({
    name: "blockchain" for name in (
        "alchemy", "blockscout", "dune", "ethereum", "etherscan", "helius", "infura", "quicknode", "solana",
        "base", "optimism", "polygon", "arbitrum",
    )
})
#: What the tenant's own website or application reports.
FIRST_PARTY = "first_party"

Standing = Literal["reported", "corroborated", "verified", "disputed", "unknown"]


@dataclass(frozen=True)
class Statement:
    """What one source said about the property."""

    statement_id: str
    value: str
    occurred_at: datetime
    observed_at: datetime
    provider: str = ""
    account_id: str = ""
    connection_id: str = ""
    source_type: str = ""
    object_id: str = ""
    action: str = ""
    #: The source checked the fact itself, for example against a finalized block.
    verified: bool = False

    @property
    def source(self) -> tuple[str, str]:
        return self.provider or FIRST_PARTY, self.account_id

    @property
    def upstream(self) -> str:
        return SHARED_UPSTREAMS.get(self.provider, self.provider) or FIRST_PARTY

    def named(self) -> frozenset[str]:
        """Every way a rule may name this source."""
        provider = self.provider or FIRST_PARTY
        names = {provider}
        if self.account_id:
            names.add(f"{provider}:{self.account_id}")
        if self.connection_id:
            names.add(f"connection:{self.connection_id}")
        return frozenset(names)


def _check_period(start: Optional[datetime], end: Optional[datetime]) -> None:
    for moment in (start, end):
        if moment is not None and moment.tzinfo is None:
            raise ValueError("times need a time zone")
    if start and end and start >= end:
        raise ValueError("the end must be after the start")


@dataclass(frozen=True)
class AuthorityRule:
    rule_id: str
    domain: str
    property_path: str
    source_precedence: tuple[str, ...] = ()
    conflict_strategy: str = "precedence"
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    tenant_id: Optional[str] = None
    environment_id: Optional[str] = None
    policy_ref: Optional[str] = None

    def __post_init__(self) -> None:
        if not (self.rule_id and self.domain and self.property_path):
            raise ValueError("a rule needs an id, a domain and a property")
        if self.conflict_strategy not in CONFLICT_STRATEGIES:
            raise ValueError(f"unknown conflict strategy {self.conflict_strategy!r}")
        if self.conflict_strategy == "precedence" and not self.source_precedence:
            raise ValueError("a precedence rule needs at least one source")
        if len(set(self.source_precedence)) != len(self.source_precedence):
            raise ValueError("a source can have one place in a rule")
        _check_period(self.valid_from, self.valid_to)


@dataclass(frozen=True)
class EquivalenceKey:
    key_id: str
    domain: str
    key_components: tuple[str, ...] = ("object_id", "action")
    #: Actions the key is for. Empty means all.
    candidate_types: tuple[str, ...] = ()
    window: Optional[timedelta] = None
    normalization_rules: tuple[str, ...] = ()
    dedupe_policy: str = "collapse"
    tenant_id: Optional[str] = None
    environment_id: Optional[str] = None
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None

    def __post_init__(self) -> None:
        _check_period(self.valid_from, self.valid_to)
        for given, known, what in (
            (self.key_components, KEY_COMPONENTS, "component"), ((self.dedupe_policy,), DEDUPE_POLICIES, "policy"),
            (self.normalization_rules, NORMALIZATIONS, "normalization"),
        ):
            if unknown := set(given) - set(known):
                raise ValueError(f"unknown equivalence {what}: {', '.join(sorted(unknown))}")
        if not self.key_components:
            raise ValueError("an equivalence key needs a component")
        if self.window is not None and self.window <= timedelta(0):
            raise ValueError("an equivalence window must be positive")


_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def parse_window(text: Optional[str]) -> Optional[timedelta]:
    """An ISO 8601 duration of days, hours, minutes and seconds, such as ``PT10M``."""
    if not text:
        return None
    match = _DURATION.match(text)
    if match is None or not any(match.groups()):
        raise ValueError("expected a duration such as PT10M or P1D")
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)


def _applies(item: Any, domain: str, tenant_id: str, environment_id: Optional[str]) -> bool:
    return (item.domain == domain and item.tenant_id in (None, tenant_id)
            and item.environment_id in (None, environment_id))


def _in_force(item: Any, as_of: datetime) -> bool:
    return (item.valid_from is None or item.valid_from <= as_of) and (item.valid_to is None or as_of < item.valid_to)


def _closeness(item: Any) -> tuple[bool, bool]:
    return item.tenant_id is not None, item.environment_id is not None


def effective_rule(
    rules: Iterable[AuthorityRule], *, domain: str, property_path: str, tenant_id: str,
    environment_id: Optional[str], as_of: datetime,
) -> tuple[Optional[AuthorityRule], Optional[str]]:
    """The rule in force, or why there is none (``no_rule`` or ``ambiguous_rules``)."""
    found = [
        rule for rule in rules
        if rule.property_path == property_path and _applies(rule, domain, tenant_id, environment_id)
        and _in_force(rule, as_of)
    ]
    if not found:
        return None, "no_rule"
    oldest = datetime.min.replace(tzinfo=timezone.utc)

    def rank(rule: AuthorityRule) -> tuple:
        return *_closeness(rule), rule.valid_from or oldest

    best = max(rank(rule) for rule in found)
    chosen = [rule for rule in found if rank(rule) == best]
    # Two rules of the same rank would make the answer depend on the order of reading.
    return (chosen[0], None) if len(chosen) == 1 else (None, "ambiguous_rules")


def _component(statement: Statement, name: str, rules: tuple[str, ...]) -> str:
    value = str(getattr(statement, name) or "")
    if "strip" in rules:
        value = value.strip()
    return value.lower() if "lowercase" in rules else value


def group_observations(
    statements: Iterable[Statement], keys: Iterable[EquivalenceKey] = (), *, domain: str, tenant_id: str,
    environment_id: Optional[str] = None,
) -> list[tuple[list[Statement], Optional[EquivalenceKey]]]:
    """Statements that describe the same occurrence, in the order they happened."""
    usable = sorted((key for key in keys if _applies(key, domain, tenant_id, environment_id)),
                    key=lambda key: (*_closeness(key), key.key_id), reverse=True)
    buckets: dict[tuple, list[list[Statement]]] = {}
    used: dict[tuple, Optional[EquivalenceKey]] = {}
    for statement in sorted(statements, key=lambda item: (item.occurred_at, item.statement_id)):
        key = next((k for k in usable if not k.candidate_types or statement.action in k.candidate_types), None)
        if key is None:
            bucket: tuple = ("", statement.object_id, statement.action)
        else:
            bucket = (key.key_id, *(_component(statement, name, key.normalization_rules) for name in key.key_components))
        used[bucket] = key
        groups = buckets.setdefault(bucket, [])
        # The window is measured from the first statement, so a long chain cannot grow without end.
        if groups and (key is None or key.window is None
                       or statement.occurred_at - groups[-1][0].occurred_at <= key.window):
            groups[-1].append(statement)
        else:
            groups.append([statement])
    found = [(group, used[bucket]) for bucket, groups in buckets.items() for group in groups]
    return sorted(found, key=lambda item: (item[0][0].occurred_at, item[0][0].statement_id))


def _voices(group: list[Statement], key: Optional[EquivalenceKey]) -> list[Statement]:
    if key is not None and key.dedupe_policy == "keep":
        return list(group)
    latest: dict[tuple[str, str], Statement] = {}
    for statement in group:
        before = latest.get(statement.source)
        if before is None or (statement.observed_at, statement.statement_id) > (before.observed_at, before.statement_id):
            latest[statement.source] = statement
    return list(latest.values())


def _decide(voices: list[Statement], rule: Optional[AuthorityRule], missing: Optional[str]
            ) -> tuple[Optional[Statement], str]:
    """The statement that stands when sources contradict each other, or why none does."""
    if rule is None:
        return None, missing or "no_rule"
    if rule.conflict_strategy == "hold":
        return None, "held_for_review"
    candidates, reason = voices, "latest"
    if rule.source_precedence:
        for name in rule.source_precedence:
            preferred = [voice for voice in voices if name in voice.named()]
            if preferred:
                candidates, reason = preferred, "precedence"
                break
        else:
            return None, "no_source_in_rule"
    if len({voice.value for voice in candidates}) == 1:
        return max(candidates, key=lambda voice: (voice.observed_at, voice.statement_id)), reason
    if rule.conflict_strategy != "latest":
        return None, "preferred_sources_disagree"
    newest = max(voice.observed_at for voice in candidates)
    last = [voice for voice in candidates if voice.observed_at == newest]
    if len({voice.value for voice in last}) != 1:
        return None, "preferred_sources_disagree"
    return last[0], "latest"


def assess(
    statements: Iterable[Statement], *, domain: str, property_path: str, tenant_id: str, as_of: datetime,
    environment_id: Optional[str] = None, rules: Iterable[AuthorityRule] = (), keys: Iterable[EquivalenceKey] = (),
) -> list[dict[str, Any]]:
    """One answer per observation, from what was known at ``as_of``."""
    if as_of.tzinfo is None:
        raise ValueError("as_of needs a time zone")
    known = [statement for statement in statements if statement.observed_at <= as_of]
    rule, missing = effective_rule(rules, domain=domain, property_path=property_path, tenant_id=tenant_id,
                                   environment_id=environment_id, as_of=as_of)
    keys = [key for key in keys if _in_force(key, as_of)]
    answers = []
    for group, key in group_observations(known, keys, domain=domain, tenant_id=tenant_id,
                                         environment_id=environment_id):
        voices = _voices(group, key)
        values = {voice.value for voice in voices}
        if len(values) == 1:
            chosen, reason = max(voices, key=lambda voice: (voice.observed_at, voice.statement_id)), "agreed"
        else:
            chosen, reason = _decide(voices, rule, missing)
        agreeing = [voice for voice in voices if chosen is not None and voice.value == chosen.value]
        upstreams = sorted({voice.upstream for voice in agreeing})
        standing: Standing
        if chosen is None:
            standing = "disputed"
        elif any(voice.verified for voice in agreeing):
            standing = "verified"
        else:
            standing = "corroborated" if len(upstreams) > 1 else "reported"
        answers.append({
            "action": group[0].action, "occurred_at": group[0].occurred_at.isoformat(),
            "value": chosen.value if chosen else None, "standing": standing, "reason": reason,
            "contradicted": len(values) > 1,
            "rule_id": rule.rule_id if rule and reason not in ("agreed", "no_rule", "ambiguous_rules") else None,
            "equivalence_key_id": key.key_id if key else None,
            "independent_upstreams": upstreams,
            "statements": [{
                "statement_id": voice.statement_id, "value": voice.value, "provider": voice.provider or FIRST_PARTY,
                "account_id": voice.account_id or None, "connection_id": voice.connection_id or None,
                "upstream": voice.upstream, "observed_at": voice.observed_at.isoformat(),
                "verified": voice.verified, "stands": chosen is not None and voice.value == chosen.value,
            } for voice in sorted(voices, key=lambda voice: (voice.observed_at, voice.statement_id))],
            "repeated_statements": len(group) - len(voices),
        })
    return answers


__all__ = [
    "AuthorityRule", "CONFLICT_STRATEGIES", "EquivalenceKey", "FIRST_PARTY", "SHARED_UPSTREAMS", "Statement",
    "assess", "effective_rule", "group_observations", "parse_window",
]

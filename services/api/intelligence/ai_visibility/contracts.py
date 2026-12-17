"""WO-16 AI visibility contracts (answer engine optimization).

The closed vocabularies live in ``packages/shared/contracts/ai-visibility-vocabulary.json``
so the API and the web app read one list. This module loads them once and
defines the records every other module passes around.

Measurement doctrine (ADR-012 carve-out, ``ADR-013``): a *probe run* is Aether
asking public answer engines its own questions, as a synthetic monitor would.
It never acts for a tenant or an agent, never publishes, never sends mail and
never writes to a tenant's systems. Fix drafts are text for a person to review.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

CONTRACT_VERSION = "2026-12-17"

_CONTRACT = Path(__file__).resolve().parents[4] / "packages" / "shared" / "contracts" / "ai-visibility-vocabulary.json"


@lru_cache(maxsize=1)
def vocabulary() -> dict[str, Any]:
    return json.loads(_CONTRACT.read_text(encoding="utf-8"))


def _ids(key: str) -> frozenset[str]:
    return frozenset(vocabulary()[key])


ENGINES: dict[str, dict[str, Any]] = {e["id"]: e for e in vocabulary()["engines"]}
LIVE_ENGINES = frozenset(e for e, spec in ENGINES.items() if spec["surface"] != "fixture")
QUESTION_INTENTS = _ids("question_intents")
QUESTION_REGISTERS = _ids("question_registers")
QUESTION_ORIGINS = _ids("question_origins")
MENTION_KINDS = _ids("mention_kinds")
POSITION_CLASSES = _ids("position_classes")
CLAIM_KINDS = _ids("claim_kinds")
CLAIM_VERDICTS = _ids("claim_verdicts")
SITE_CHECK_KINDS = _ids("site_check_kinds")
GAP_KINDS = _ids("gap_kinds")
FIX_KINDS = _ids("fix_kinds")
FIX_STATES = _ids("fix_states")
PROBE_RUN_STATES = _ids("probe_run_states")
HARNESS_AGENTS = _ids("harness_agents")
HARNESS_STEPS = tuple(vocabulary()["harness_steps"])
HARNESS_FAILURE_KINDS = _ids("harness_failure_kinds")
SOURCES: dict[str, dict[str, Any]] = {s["id"]: s for s in vocabulary()["sources"]}
AI_CRAWLERS: tuple[dict[str, str], ...] = tuple(vocabulary()["ai_crawlers"])
ENTITLEMENT = vocabulary()["entitlement"]

# Mentions that count as the engine recommending a brand.
RECOMMENDING = frozenset({"recommended"})
# Mentions that count as visible at all (cited-only is visibility of a page, not of the brand).
VISIBLE = frozenset({"recommended", "mentioned", "compared", "negative"})


class ContractError(ValueError):
    """A request or record broke the AI visibility contract."""


def digest(*parts: Any) -> str:
    material = json.dumps([str(p) for p in parts], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


_COUNTRY = re.compile(r"^[A-Z]{2}$")
_LANG = re.compile(r"^[a-z]{2}(-[A-Z]{2})?$")


@dataclass(frozen=True)
class Brand:
    """A brand the tenant tracks: its own (``own=True``) or a competitor."""

    name: str
    aliases: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()
    own: bool = False
    # Names of other companies an engine might confuse this brand with.
    confusable_with: tuple[str, ...] = ()

    def names(self) -> tuple[str, ...]:
        seen: list[str] = []
        for n in (self.name, *self.aliases):
            n = n.strip()
            if n and n.lower() not in {s.lower() for s in seen}:
                seen.append(n)
        return tuple(seen)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "aliases": list(self.aliases), "domains": list(self.domains),
                "own": self.own, "confusable_with": list(self.confusable_with)}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Brand":
        name = str(d.get("name") or "").strip()
        if not name:
            raise ContractError("brand name is required")
        return Brand(name=name, aliases=tuple(str(a) for a in d.get("aliases") or ()),
                     domains=tuple(str(x).lower().removeprefix("www.") for x in d.get("domains") or ()),
                     own=bool(d.get("own")), confusable_with=tuple(str(c) for c in d.get("confusable_with") or ()))


MAX_FACT_PATTERN_CHARS = 200
MAX_FACT_PATTERNS = 10
MAX_FACT_SCAN_CHARS = 20_000
FACT_SCAN_WINDOW = 500
_FACT_WINDOW_OVERLAP = 120
_MAX_REPEATS = 3
_MAX_BRANCH_PATHS = 8


def _unsafe(reason: str) -> ContractError:
    return ContractError(f"fact_pattern_unsafe: {reason}")


def _vet(parsed: Any, inside_repeat: bool = False) -> tuple[int, int]:
    """``(repeats, branch paths)`` of a parsed fact pattern; raise on unsafe shapes.

    Repeats are made possessive (they never give characters back), so a
    pattern may not nest a repeat or an alternation inside a repeat, repeat
    ``.``, use lazy repeats, backreferences or lookarounds.
    """
    from re import _constants as C  # type: ignore[attr-defined]

    repeats, paths = 0, 1
    for op, av in parsed:
        if op is C.MIN_REPEAT:
            raise _unsafe("lazy repeats are not allowed")
        if op in (C.MAX_REPEAT, C.POSSESSIVE_REPEAT):
            _lo, hi, body = av
            many = hi is C.MAXREPEAT or hi > 1
            if many and inside_repeat:
                raise _unsafe("a repeat may not contain another repeat")
            if many and any(o is C.ANY for o, _ in body):
                raise _unsafe("'.' cannot repeat; describe the gap with a class such as [^$]{0,40}")
            inner_repeats, inner_paths = _vet(body, inside_repeat or many)
            if many and inner_paths > 1:
                raise _unsafe("a repeat may not contain an alternation")
            repeats += inner_repeats + (1 if many else 0)
            paths *= inner_paths
        elif op is C.SUBPATTERN:
            r, p = _vet(av[-1], inside_repeat)
            repeats, paths = repeats + r, paths * p
        elif op is C.ATOMIC_GROUP:
            r, p = _vet(av, inside_repeat)
            repeats, paths = repeats + r, paths * p
        elif op is C.BRANCH:
            branch_paths = 0
            for b in av[1]:
                r, p = _vet(b, inside_repeat)
                repeats, branch_paths = repeats + r, branch_paths + p
            paths *= max(1, branch_paths)
        elif op in (C.GROUPREF, C.GROUPREF_EXISTS, C.ASSERT, C.ASSERT_NOT):
            raise _unsafe("backreferences and lookarounds are not allowed")
    return repeats, paths


def _make_possessive(parsed: Any) -> None:
    from re import _constants as C  # type: ignore[attr-defined]

    data = parsed.data
    for i, (op, av) in enumerate(data):
        if op is C.MAX_REPEAT:
            _make_possessive(av[2])
            data[i] = (C.POSSESSIVE_REPEAT, av)
        elif op is C.SUBPATTERN:
            _make_possessive(av[-1])
        elif op is C.ATOMIC_GROUP:
            _make_possessive(av)
        elif op is C.BRANCH:
            for b in av[1]:
                _make_possessive(b)


@lru_cache(maxsize=2048)
def fact_pattern(pattern: str) -> re.Pattern[str]:
    """Compile a tenant-supplied fact regex into a form whose matching time is bounded.

    Tenants write these patterns and they run on the API worker against
    engine answers and fetched pages. Only a small subset is accepted (at most
    200 characters, three repeats and eight alternative paths; no nested
    repeats or alternations inside repeats, no repeated ``.``, no lazy
    repeats, backreferences or lookarounds), and every repeat is compiled
    possessive, so the engine never backtracks into it. ``fact_search`` scans
    at most ``MAX_FACT_SCAN_CHARS`` in windows of ``FACT_SCAN_WINDOW``.
    """
    if len(pattern) > MAX_FACT_PATTERN_CHARS:
        raise _unsafe(f"longer than {MAX_FACT_PATTERN_CHARS} characters")
    try:
        from re import _compiler, _parser  # type: ignore[attr-defined]

        parsed = _parser.parse(pattern, re.I)
    except re.error as exc:
        raise ContractError(f"invalid fact pattern {pattern!r}: {exc}") from exc
    repeats, paths = _vet(parsed)
    if repeats > _MAX_REPEATS:
        raise _unsafe(f"more than {_MAX_REPEATS} repeats")
    if paths > _MAX_BRANCH_PATHS:
        raise _unsafe(f"more than {_MAX_BRANCH_PATHS} alternative paths")
    _make_possessive(parsed)
    return _compiler.compile(parsed, re.I)


def fact_search(pattern: str, text: str) -> Optional[re.Match[str]]:
    """Search ``text`` with a vetted fact pattern; an unsafe stored pattern never runs.

    The text is scanned in overlapping windows, so each search is bounded by
    the window size rather than the page size. Match offsets are absolute.
    """
    try:
        compiled = fact_pattern(pattern)
    except ContractError:
        return None
    text = text[:MAX_FACT_SCAN_CHARS]
    step = FACT_SCAN_WINDOW - _FACT_WINDOW_OVERLAP
    offset = 0
    while True:
        m = compiled.search(text, offset, min(len(text), offset + FACT_SCAN_WINDOW))
        if m or offset + FACT_SCAN_WINDOW >= len(text):
            return m
        offset += step


@dataclass(frozen=True)
class BrandFact:
    """A fact the tenant asserts about its own product (price, feature, limit...).

    ``value`` is the canonical text; ``patterns`` are regexes that match a
    correct statement, ``wrong_patterns`` ones that match a known wrong one
    (an old price, a feature that does not exist).
    """

    fact_id: str
    kind: str
    subject: str
    value: str
    patterns: tuple[str, ...] = ()
    wrong_patterns: tuple[str, ...] = ()
    source_url: Optional[str] = None
    updated_at: Optional[str] = None

    def __post_init__(self) -> None:
        if self.kind not in CLAIM_KINDS:
            raise ContractError(f"unknown fact kind {self.kind!r}")
        if len(self.patterns) > MAX_FACT_PATTERNS or len(self.wrong_patterns) > MAX_FACT_PATTERNS:
            raise _unsafe(f"at most {MAX_FACT_PATTERNS} patterns and {MAX_FACT_PATTERNS} wrong patterns per fact")
        for p in (*self.patterns, *self.wrong_patterns):
            fact_pattern(p)

    def to_dict(self) -> dict[str, Any]:
        return {"fact_id": self.fact_id, "kind": self.kind, "subject": self.subject, "value": self.value,
                "patterns": list(self.patterns), "wrong_patterns": list(self.wrong_patterns),
                "source_url": self.source_url, "updated_at": self.updated_at}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "BrandFact":
        subject = str(d.get("subject") or "").strip()
        value = str(d.get("value") or "").strip()
        if not subject or not value:
            raise ContractError("a fact needs a subject and a value")
        fid = str(d.get("fact_id") or "") or "fact_" + digest(d.get("kind"), subject)
        return BrandFact(fact_id=fid, kind=str(d.get("kind") or ""), subject=subject, value=value,
                         patterns=tuple(d.get("patterns") or ()), wrong_patterns=tuple(d.get("wrong_patterns") or ()),
                         source_url=d.get("source_url"), updated_at=d.get("updated_at"))


MAX_QUESTION_COUNTRIES = 30  # the same bound as a run's country override


@dataclass(frozen=True)
class Question:
    """One buyer question in a question set, with the dimensions it is split by."""

    question_id: str
    text: str
    intent: str = "other"
    register: str = "buyer_plain"
    persona: Optional[str] = None
    budget: Optional[str] = None
    use_case: Optional[str] = None
    countries: tuple[str, ...] = ("US",)
    language: str = "en"
    branded: bool = False
    origin: str = "manual"
    # Opaque reference to where it was mined (ticket id, call id, thread URL). Never the source text.
    source_ref: Optional[str] = None
    weight: float = 1.0
    variant_of: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ContractError("question text is required")
        if len(self.text) > 600:
            raise ContractError("question text is longer than 600 characters")
        if self.intent not in QUESTION_INTENTS:
            raise ContractError(f"unknown intent {self.intent!r}")
        if self.register not in QUESTION_REGISTERS:
            raise ContractError(f"unknown register {self.register!r}")
        if self.origin not in QUESTION_ORIGINS:
            raise ContractError(f"unknown origin {self.origin!r}")
        if len(self.countries) > MAX_QUESTION_COUNTRIES:
            raise ContractError(f"a question can be asked in at most {MAX_QUESTION_COUNTRIES} countries")
        if not self.countries or any(not _COUNTRY.match(c) for c in self.countries):
            raise ContractError("countries must be ISO 3166-1 alpha-2 codes")
        if not _LANG.match(self.language):
            raise ContractError("language must look like en or en-GB")
        if not 0 < self.weight <= 100:
            raise ContractError("weight must be in (0, 100]")

    def to_dict(self) -> dict[str, Any]:
        return {"question_id": self.question_id, "text": self.text, "intent": self.intent,
                "register": self.register, "persona": self.persona, "budget": self.budget,
                "use_case": self.use_case, "countries": list(self.countries), "language": self.language,
                "branded": self.branded, "origin": self.origin, "source_ref": self.source_ref,
                "weight": self.weight, "variant_of": self.variant_of}

    @staticmethod
    def from_dict(d: dict[str, Any], *, set_id: str = "") -> "Question":
        text = " ".join(str(d.get("text") or "").split())
        qid = str(d.get("question_id") or "") or "q_" + digest(set_id, text.lower(), d.get("persona"),
                                                             d.get("register", "buyer_plain"))
        return Question(question_id=qid, text=text, intent=str(d.get("intent") or "other"),
                        register=str(d.get("register") or "buyer_plain"), persona=d.get("persona"),
                        budget=d.get("budget"), use_case=d.get("use_case"),
                        countries=tuple(str(c).upper() for c in d.get("countries") or ("US",)),
                        language=str(d.get("language") or "en"), branded=bool(d.get("branded")),
                        origin=str(d.get("origin") or "manual"), source_ref=d.get("source_ref"),
                        weight=float(d.get("weight") or 1.0), variant_of=d.get("variant_of"))


@dataclass(frozen=True)
class Citation:
    url: str
    domain: str
    title: Optional[str] = None
    position: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"url": self.url, "domain": self.domain, "title": self.title, "position": self.position}


@dataclass(frozen=True)
class EngineAnswer:
    """What one engine answered to one question in one country."""

    engine: str
    surface: str
    model: str
    text: str
    citations: tuple[Citation, ...] = ()
    country: str = "US"
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    raw_ref: Optional[str] = None


@dataclass(frozen=True)
class BrandMention:
    brand: str
    own: bool
    kind: str
    position: str
    rank: Optional[int] = None
    snippet: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {"brand": self.brand, "own": self.own, "kind": self.kind, "position": self.position,
                "rank": self.rank, "snippet": self.snippet}


@dataclass(frozen=True)
class ClaimCheck:
    fact_id: str
    kind: str
    verdict: str
    statement: str
    expected: str
    # Cited URLs whose text carries the same wrong statement, when traced.
    traced_to: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"fact_id": self.fact_id, "kind": self.kind, "verdict": self.verdict, "statement": self.statement,
                "expected": self.expected, "traced_to": list(self.traced_to)}


@dataclass
class AnswerAnalysis:
    mentions: list[BrandMention] = field(default_factory=list)
    claims: list[ClaimCheck] = field(default_factory=list)
    discovered_brands: list[str] = field(default_factory=list)
    nobody_recommended: bool = False

    def own(self) -> Optional[BrandMention]:
        return next((m for m in self.mentions if m.own), None)

    def to_dict(self) -> dict[str, Any]:
        return {"mentions": [m.to_dict() for m in self.mentions], "claims": [c.to_dict() for c in self.claims],
                "discovered_brands": list(self.discovered_brands), "nobody_recommended": self.nobody_recommended}


def normalize_domain(url_or_host: str) -> str:
    host = url_or_host.strip().lower()
    host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", host)
    host = host.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].split("@")[-1].split(":", 1)[0]
    return host.removeprefix("www.")


def domain_kind(domain: str, own_domains: set[str], competitor_domains: set[str]) -> str:
    v = vocabulary()
    d = normalize_domain(domain)

    def within(hosts) -> bool:
        return any(d == h or d.endswith("." + h) for h in hosts)

    if within(own_domains):
        return "own"
    if within(competitor_domains):
        return "competitor"
    if within(v["review_site_domains"]):
        return "review_site"
    if within(v["community_domains"]):
        return "community"
    if within(v["video_domains"]):
        return "video"
    if within(v["code_host_domains"]):
        return "code_host"
    if d.startswith("docs.") or d.startswith("developer.") or ".readthedocs." in d:
        return "docs"
    return "other"


__all__ = [name for name in dir() if not name.startswith("_")]

"""Buyer question sets: what buyers ask AI engines, split the ways the answers differ.

* Questions come from people (manual), from connected sources the tenant
  granted for this purpose (sales calls, support tickets), from public
  sources (Reddit, forums, People Also Ask, Search Console queries), or as
  generated variants (plain buyer wording vs industry jargon).
* Mined text is redacted before it is stored. Only the question and an opaque
  ``source_ref`` survive; the call or ticket text never does.
* Branded questions ("is Acme worth it") are kept to check facts but are left
  out of the discovery score, which measures whether engines find the brand
  unprompted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from .contracts import Brand, ContractError, Question, digest

MAX_QUESTIONS_PER_SET = 2000

# ── Redaction ────────────────────────────────────────────────────────────────

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d ().-]{7,}\d)(?!\w)")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_URL_SECRET = re.compile(r"(https?://\S+?)([?#]\S*)")
_HANDLE = re.compile(r"(?<![\w@])@[A-Za-z0-9_]{2,30}\b")
_GREETING_NAME = re.compile(r"\b(hi|hello|hey|dear|thanks|thank you),?\s+[A-Z][a-z]+\b", re.I)
_MY_NAME = re.compile(r"\b(my name is|this is|i am|i'm)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b")
_ACCOUNT_ID = re.compile(r"\b(?:acct|account|order|invoice|ticket|case)[ #:_-]*[A-Za-z0-9-]{4,}\b", re.I)


def redact(text: str) -> tuple[str, bool]:
    """Remove personal data from mined text. Returns the text and whether anything was removed."""
    out = text
    out = _EMAIL.sub("[email]", out)
    out = _CARD.sub("[number]", out)
    out = _PHONE.sub("[phone]", out)
    out = _URL_SECRET.sub(lambda m: m.group(1), out)
    out = _HANDLE.sub("[handle]", out)
    out = _MY_NAME.sub(lambda m: m.group(1) + " [name]", out)
    out = _GREETING_NAME.sub(lambda m: m.group(1) + " [name]", out)
    out = _ACCOUNT_ID.sub("[reference]", out)
    return " ".join(out.split()), out != text


# ── Mining ───────────────────────────────────────────────────────────────────

_QUESTION_START = re.compile(
    r"^(what|which|who|how|is|are|can|does|do|should|why|where|when|any|best|recommend|looking for|"
    r"need|alternatives?|compare)\b", re.I)
_INTENT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pricing", re.compile(r"\b(price|pricing|cost|costs|how much|cheap|cheapest|free tier|per seat|per month|budget)\b", re.I)),
    ("x_vs_y", re.compile(r"\b(vs\.?|versus|compared to|or)\b.*\b(better|vs\.?|versus|difference)\b|\b\w+ vs\.? \w+", re.I)),
    ("alternatives", re.compile(r"\b(alternatives?|instead of|replace|replacement|switch from|competitors?)\b", re.I)),
    ("best_x", re.compile(r"\b(best|top|leading|recommend(?:ed|ation)?s?|good)\b", re.I)),
    ("integration", re.compile(r"\b(integrat\w*|connect\w*|works with|plugin|sdk|api)\b", re.I)),
    ("review", re.compile(r"\b(review|reviews|worth it|legit|reliable|trust)\b", re.I)),
    ("how_to", re.compile(r"^(how (do|can|to)|steps to|guide)\b", re.I)),
    ("problem", re.compile(r"\b(why (is|does)|not working|error|issue|problem|fix)\b", re.I)),
)


def classify_intent(text: str) -> str:
    for intent, pattern in _INTENT_RULES:
        if pattern.search(text):
            return intent
    return "other"


def is_branded(text: str, own: Optional[Brand]) -> bool:
    if own is None:
        return False
    return any(re.search(rf"(?<![A-Za-z0-9]){re.escape(n)}(?![A-Za-z0-9])", text, re.I) for n in own.names())


def _candidate_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[?!.])\s+|\n+", text)
    out = []
    for p in parts:
        p = p.strip().strip('"').strip()
        if 12 <= len(p) <= 300 and (p.endswith("?") or _QUESTION_START.match(p)):
            out.append(p if p.endswith("?") else p.rstrip(".") + "?")
    return out


@dataclass(frozen=True)
class MinedSource:
    """One document to mine: a call transcript, a ticket, a thread, a PAA list."""

    origin: str
    text: str
    source_ref: str
    country: Optional[str] = None
    persona: Optional[str] = None
    # True only when the tenant granted this source for question mining.
    consented: bool = False
    contains_personal_data: bool = True


def mine(sources: Iterable[MinedSource], *, own: Optional[Brand], set_id: str,
         default_countries: tuple[str, ...] = ("US",)) -> tuple[list[Question], dict[str, int]]:
    """Extract buyer questions. Private sources need the tenant's consent; all text is redacted."""
    stats = {"sources": 0, "refused_no_consent": 0, "questions": 0, "redacted": 0, "duplicates": 0}
    seen: set[str] = set()
    questions: list[Question] = []
    for src in sources:
        stats["sources"] += 1
        if src.contains_personal_data and not src.consented:
            stats["refused_no_consent"] += 1
            continue
        for sentence in _candidate_sentences(src.text):
            text, changed = redact(sentence)
            if changed:
                stats["redacted"] += 1
            # A question that is mostly placeholders is not a buyer question any more.
            if text.count("[") > 2 or len(text) < 12:
                continue
            key = re.sub(r"\W+", " ", text.lower()).strip()
            if key in seen:
                stats["duplicates"] += 1
                continue
            seen.add(key)
            countries = (src.country.upper(),) if src.country else default_countries
            questions.append(Question.from_dict({
                "text": text, "intent": classify_intent(text), "origin": src.origin,
                "source_ref": src.source_ref, "countries": countries, "persona": src.persona,
                "branded": is_branded(text, own)}, set_id=set_id))
            stats["questions"] += 1
    return questions, stats


# ── Variants ─────────────────────────────────────────────────────────────────

def register_variants(q: Question, glossary: dict[str, str], *, set_id: str) -> list[Question]:
    """The same question in buyer wording and in industry jargon.

    ``glossary`` maps a jargon term to its plain wording ("CDP" -> "customer data
    tool"). Answers often differ by register, so both are measured.
    """
    out: list[Question] = []
    lowered = q.text
    if q.register == "industry_jargon":
        plain = q.text
        for term, words in glossary.items():
            plain = re.sub(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", words, plain, flags=re.I)
        if plain != q.text:
            out.append(Question.from_dict({**q.to_dict(), "question_id": "", "text": plain, "register": "buyer_plain",
                                           "origin": "generated_variant", "variant_of": q.question_id}, set_id=set_id))
    else:
        jargon = lowered
        for term, words in glossary.items():
            jargon = re.sub(rf"(?<![A-Za-z0-9]){re.escape(words)}(?![A-Za-z0-9])", term, jargon, flags=re.I)
        if jargon != q.text:
            out.append(Question.from_dict({**q.to_dict(), "question_id": "", "text": jargon, "register": "industry_jargon",
                                           "origin": "generated_variant", "variant_of": q.question_id}, set_id=set_id))
    return out


def comparison_questions(own: Brand, competitors: Iterable[Brand], category: str, *, set_id: str,
                         countries: tuple[str, ...] = ("US",)) -> list[Question]:
    """The post's standard set: "best X", "X vs Y", alternatives and pricing questions."""
    qs = [
        {"text": f"What is the best {category}?", "intent": "best_x"},
        {"text": f"What are the top {category} tools for a small team?", "intent": "best_x", "budget": "small"},
        {"text": f"Which {category} is best for an enterprise?", "intent": "best_x", "budget": "enterprise"},
        {"text": f"How much does a {category} cost?", "intent": "pricing"},
    ]
    for comp in competitors:
        qs.append({"text": f"What are the best alternatives to {comp.name}?", "intent": "alternatives"})
        qs.append({"text": f"{own.name} vs {comp.name}: which is better?", "intent": "x_vs_y", "branded": True})
    qs.append({"text": f"How much does {own.name} cost?", "intent": "pricing", "branded": True})
    qs.append({"text": f"What does {own.name} do?", "intent": "branded_fact", "branded": True})
    return [Question.from_dict({**q, "origin": "seed", "countries": countries}, set_id=set_id) for q in qs]


# ── Sets ─────────────────────────────────────────────────────────────────────

CADENCES = {"daily": 1, "weekly": 7, "biweekly": 14, "monthly": 30, "manual": 0}


@dataclass
class QuestionSet:
    set_id: str
    tenant_id: str
    name: str
    category: str
    brands: list[Brand]
    questions: list[Question]
    engines: tuple[str, ...] = ("openai", "anthropic", "gemini", "perplexity")
    repeats: int = 1
    cadence: str = "weekly"
    glossary: dict[str, str] | None = None
    revision: int = 0

    def own(self) -> Optional[Brand]:
        return next((b for b in self.brands if b.own), None)

    def competitors(self) -> list[Brand]:
        return [b for b in self.brands if not b.own]

    def validate(self) -> None:
        from .contracts import ENGINES

        if not self.name.strip():
            raise ContractError("question set name is required")
        if sum(1 for b in self.brands if b.own) != 1:
            raise ContractError("a question set tracks exactly one own brand")
        if len({b.name.lower() for b in self.brands}) != len(self.brands):
            raise ContractError("brand names must be unique")
        if not self.questions:
            raise ContractError("a question set needs at least one question")
        if len(self.questions) > MAX_QUESTIONS_PER_SET:
            raise ContractError(f"a question set holds at most {MAX_QUESTIONS_PER_SET} questions")
        if len({q.question_id for q in self.questions}) != len(self.questions):
            raise ContractError("question ids must be unique")
        unknown = [e for e in self.engines if e not in ENGINES]
        if unknown or not self.engines:
            raise ContractError(f"unknown engines: {unknown}")
        if not 1 <= self.repeats <= 5:
            raise ContractError("repeats must be between 1 and 5")
        if self.cadence not in CADENCES:
            raise ContractError(f"cadence must be one of {sorted(CADENCES)}")

    def to_dict(self) -> dict[str, Any]:
        return {"set_id": self.set_id, "tenant_id": self.tenant_id, "name": self.name, "category": self.category,
                "brands": [b.to_dict() for b in self.brands], "questions": [q.to_dict() for q in self.questions],
                "engines": list(self.engines), "repeats": self.repeats, "cadence": self.cadence,
                "glossary": dict(self.glossary or {}), "revision": self.revision}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "QuestionSet":
        set_id = str(d.get("set_id") or "") or "qs_" + digest(d.get("tenant_id"), d.get("name"))
        qs = QuestionSet(
            set_id=set_id, tenant_id=str(d.get("tenant_id") or ""), name=str(d.get("name") or ""),
            category=str(d.get("category") or ""), brands=[Brand.from_dict(b) for b in d.get("brands") or ()],
            questions=[Question.from_dict(q, set_id=set_id) for q in d.get("questions") or ()],
            engines=tuple(d.get("engines") or ("openai", "anthropic", "gemini", "perplexity")),
            repeats=int(d.get("repeats") or 1), cadence=str(d.get("cadence") or "weekly"),
            glossary=dict(d.get("glossary") or {}), revision=int(d.get("revision") or 0))
        own = qs.own()
        # Branded is derived, so a question naming the brand can never inflate the discovery score.
        qs.questions = [Question.from_dict({**q.to_dict(), "branded": q.branded or is_branded(q.text, own)},
                                           set_id=set_id) for q in qs.questions]
        return qs


__all__ = ["CADENCES", "MAX_QUESTIONS_PER_SET", "MinedSource", "QuestionSet", "classify_intent",
           "comparison_questions", "is_branded", "mine", "redact", "register_variants"]

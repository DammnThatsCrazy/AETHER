"""Read one engine answer: who is mentioned, where, whether it is a recommendation,
which tenant facts it gets right or wrong, and which brands appear that nobody tracks.

Deterministic and network-free, so a stored answer always re-analyses to the
same result. Kept separate per signal, as the post asks: a mention, a citation
and a recommendation are different things.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

from .contracts import (
    AnswerAnalysis,
    Brand,
    BrandFact,
    BrandMention,
    ClaimCheck,
    EngineAnswer,
    fact_search,
    normalize_domain,
)

# Words around a brand name that make the sentence a recommendation, a comparison or a warning.
_RECOMMEND = re.compile(
    r"\b(recommend(?:ed|s)?|best (?:choice|option|pick|fit)|top (?:choice|pick)|go with|choose|"
    r"we(?:'d| would) suggest|i(?:'d| would) suggest|suggest(?:ed)?|ideal for|great (?:choice|option|fit)|"
    r"stands? out|leading|winner|first choice|strong(?:est)? (?:choice|option))\b", re.I)
_COMPARE = re.compile(r"\b(vs\.?|versus|compared (?:to|with)|whereas|while|unlike|alternative to)\b", re.I)
_NEGATIVE = re.compile(
    r"\b(avoid|not recommended|downside|drawback|lacks?|limited|expensive|outdated|deprecated|"
    r"complain(?:t|ts)?|issues? with|problems? with|worse|weak(?:er|ness)?)\b", re.I)
_LIST_ITEM = re.compile(r"^\s*(?:(\d{1,2})[.)]|[-*\u2022])\s+(.*)$")
_BOLD = re.compile(r"\*\*([^*\n]{2,60})\*\*")
_HEADING = re.compile(r"^\s*#{1,4}\s+(.{2,80})$")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_PROPER = re.compile(r"\b([A-Z][A-Za-z0-9]+(?:[ .-][A-Z][A-Za-z0-9]+){0,2})\b")
_STOP = frozenset({
    "The", "This", "That", "These", "Those", "It", "Its", "If", "In", "On", "For", "With", "And", "Or", "But",
    "Best", "Top", "Pros", "Cons", "Pricing", "Price", "Features", "Overview", "Summary", "Conclusion", "Note",
    "Free", "Pro", "Plus", "Enterprise", "Business", "Team", "Starter", "Basic", "Premium", "Yes", "No",
    "You", "Your", "We", "Our", "They", "Here", "There", "When", "What", "Why", "How", "Which", "Who",
    "Use", "Using", "Key", "Ideal", "Great", "Good", "Strong", "Option", "Options", "Alternative", "Alternatives",
    "API", "SDK", "SaaS", "AI", "ML", "CRM", "CDP", "SEO", "AEO", "UI", "UX", "US", "UK", "EU", "USD",
    "Google", "Search", "Reddit", "YouTube", "GitHub", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
})


def _name_pattern(name: str) -> re.Pattern[str]:
    escaped = re.escape(name).replace(r"\ ", r"[\s-]?")
    return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.I)


def _lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip()]


def _ranked_entries(text: str) -> list[str]:
    """The answer's ranked or bulleted entries (list items, then bold headings), in order."""
    return [entry for entry, _ in _entries_with_lead_in(text)]


def _entries_with_lead_in(text: str) -> list[tuple[str, str]]:
    """Each ranked entry with the line that introduces its list ("Tools to avoid:")."""
    entries: list[tuple[str, str]] = []
    lead_in = ""
    lines = _lines(text)
    for i, ln in enumerate(lines):
        m = _LIST_ITEM.match(ln)
        if m:
            entries.append((m.group(2), lead_in))
            continue
        h = _HEADING.match(ln)
        if h:
            # A heading that opens a list ("## Top tools") is that list's
            # context, not a ranked product; a heading per product is an entry.
            opens_list = i + 1 < len(lines) and bool(_LIST_ITEM.match(lines[i + 1]))
            if not opens_list:
                entries.append((h.group(1), lead_in))
            lead_in = h.group(1)
            continue
        lead_in = ln.strip()
    return entries


def _positive(text: str) -> bool:
    """Recommendation wording, ignoring negated phrases such as "not recommended"."""
    return bool(_RECOMMEND.search(_NEGATIVE.sub(" ", text)))


# A clause boundary, and words just before a brand that point a recommendation away from it.
_CLAUSE = re.compile(r"[;,]|\b(?:while|whereas|but|although|though)\b", re.I)
_DEMOTED = re.compile(r"\b(?:over|than|instead of|rather than|unlike|versus|vs\.?|compared (?:to|with)|"
                      r"alternative to|not|never)\W+(?:\w+\W+){0,2}$", re.I)


def _recommends(sentence: str, patterns: Iterable[re.Pattern[str]]) -> bool:
    """Recommendation wording in a clause that names the brand as its target.

    "I recommend Segment over Aether" recommends Segment, not Aether.
    """
    patterns = list(patterns)
    for clause in _CLAUSE.split(sentence):
        if not clause or not _positive(clause):
            continue
        for p in patterns:
            if any(not _DEMOTED.search(clause[:m.start()]) for m in p.finditer(clause)):
                return True
    return False


def _first_match(patterns: Iterable[re.Pattern[str]], text: str) -> Optional[re.Match[str]]:
    hits = [m for p in patterns if (m := p.search(text))]
    return min(hits, key=lambda m: m.start()) if hits else None


def _sentence_around(text: str, start: int) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start))
    right_candidates = [i for i in (text.find(".", start), text.find("\n", start)) if i != -1]
    right = min(right_candidates) if right_candidates else len(text)
    return text[left + 1:right + 1].strip()[:280]


def classify_brand(text: str, brand: Brand, cited_domains: set[str]) -> BrandMention:
    patterns = [_name_pattern(n) for n in brand.names()]
    entries = _entries_with_lead_in(text)
    rank = None
    ranked_negative = False
    for i, (entry, lead_in) in enumerate(entries, start=1):
        if _first_match(patterns, entry):
            rank = i
            # A first place in a list of things to avoid, or an entry that warns
            # against the brand, is not a recommendation.
            ranked_negative = bool(_NEGATIVE.search(entry) or _NEGATIVE.search(lead_in))
            break
    hit = _first_match(patterns, text)
    if hit is None:
        if brand.domains and any(d == bd or d.endswith("." + bd) for d in cited_domains for bd in brand.domains):
            return BrandMention(brand.name, brand.own, "cited_only", "absent")
        return BrandMention(brand.name, brand.own, "absent", "absent")
    sentence = _sentence_around(text, hit.start())
    # Look at every sentence naming the brand, not just the first.
    sentences = [s for s in _SENTENCE.split(text) if _first_match(patterns, s)]
    joined = " ".join(sentences)
    negative_here = ranked_negative or bool(_NEGATIVE.search(sentence))
    if not negative_here and (rank == 1 or any(_recommends(s, patterns) for s in sentences)):
        kind = "recommended"
    elif ranked_negative or (_NEGATIVE.search(joined) and not _positive(joined)):
        kind = "negative"
    elif _COMPARE.search(joined):
        kind = "compared"
    else:
        kind = "mentioned"
    if rank == 1:
        position = "first"
    elif rank is not None and rank <= 3:
        position = "top_three"
    elif rank is not None:
        position = "listed"
    else:
        position = "body_only"
    return BrandMention(brand.name, brand.own, kind, position, rank, sentence)


_CONTRAST = re.compile(r";|\b(?:while|whereas|but|unlike|compared (?:to|with)|versus|vs\.?)\b", re.I)


def check_facts(text: str, facts: Iterable[BrandFact], own: Brand, citation_texts: Optional[dict[str, str]] = None,
                others: Iterable[Brand] = ()) -> list[ClaimCheck]:
    """Compare what the answer says about the tenant's product with the tenant's facts.

    Only sentences that name the tenant's brand are read, and within them a
    clause about another tracked brand is dropped, so a competitor's price is
    never judged against the tenant's. Each sentence is judged on its own: a
    correct statement elsewhere does not clear a wrong one.
    """
    own_patterns = [_name_pattern(n) for n in own.names()]
    other_patterns = [_name_pattern(n) for b in others if not b.own for n in b.names()]
    own_sentences = [s for s in _SENTENCE.split(text) if _first_match(own_patterns, s)]
    if not own_sentences:
        return []

    def own_part(sentence: str) -> str:
        if not other_patterns:
            return sentence
        clauses = [c for c in _CONTRAST.split(sentence) if c and c.strip()]
        return " ".join(c for c in clauses
                        if _first_match(own_patterns, c) or not _first_match(other_patterns, c)).strip()

    units = [u for u in (own_part(s) for s in own_sentences) if u]
    scope = " ".join(units)
    out: list[ClaimCheck] = []
    for fact in facts:
        subject = re.compile(re.escape(fact.subject), re.I)
        # Answers rarely name the plan ("Aether costs $49/month"), so a price is
        # judged on any sentence naming the brand; other facts need their subject.
        if fact.kind not in ("identity", "price") and not subject.search(scope):
            continue
        wrong = next(((u, m) for u in units for p in fact.wrong_patterns if (m := fact_search(p, u))
                      and not any(fact_search(q, u) for q in fact.patterns)), None)
        right = next((m for p in fact.patterns if (m := fact_search(p, scope))), None)
        if wrong:
            verdict = "confused_identity" if fact.kind == "identity" else ("outdated" if fact.kind in ("price", "limit") else "wrong")
            statement = _sentence_around(wrong[0], wrong[1].start())
            traced = tuple(sorted(url for url, body in (citation_texts or {}).items()
                                  if any(fact_search(p, body) for p in fact.wrong_patterns)))
            out.append(ClaimCheck(fact.fact_id, fact.kind, verdict, statement, fact.value, traced))
        elif right:
            out.append(ClaimCheck(fact.fact_id, fact.kind, "correct", _sentence_around(scope, right.start()), fact.value))
        elif fact.kind in ("price", "feature", "limit", "integration") and fact.patterns:
            # The subject is named but the stated value matches neither list: unsupported, not wrong.
            m = subject.search(scope)
            if m:
                out.append(ClaimCheck(fact.fact_id, fact.kind, "unsupported", _sentence_around(scope, m.start()),
                                      fact.value))
    return out


def discover_brands(text: str, tracked: Iterable[Brand]) -> list[str]:
    """Product-like names in ranked entries or bold text that no tracked brand covers.

    The post's "discover competitors you weren't even tracking". Candidates are
    proposals for a person to accept, never facts.
    """
    known = {n.lower() for b in tracked for n in b.names()}
    candidates: list[str] = []
    for chunk in [*_ranked_entries(text), *_BOLD.findall(text)]:
        head = re.split(r"[:\u2013\u2014(]| - ", chunk, maxsplit=1)[0].strip().strip("*").strip()
        m = _PROPER.match(head)
        if not m:
            continue
        name = m.group(1).strip()
        if name in _STOP or name.lower() in known or len(name) < 3 or name.isdigit():
            continue
        if any(name.lower() in k or k in name.lower() for k in known):
            continue
        if name not in candidates:
            candidates.append(name)
    return candidates[:20]


def analyse(answer: EngineAnswer, brands: Iterable[Brand], facts: Iterable[BrandFact],
            citation_texts: Optional[dict[str, str]] = None) -> AnswerAnalysis:
    brands = list(brands)
    cited = {c.domain for c in answer.citations}
    mentions = [classify_brand(answer.text, b, cited) for b in brands]
    own = next((b for b in brands if b.own), None)
    claims = check_facts(answer.text, facts, own, citation_texts, others=brands) if own else []
    # Identity confusion: the answer describes the tenant with a confusable company's words.
    if own is not None and own.confusable_with:
        for other in own.confusable_with:
            near = re.search(rf"{re.escape(own.name)}[^.\n]{{0,120}}{re.escape(other)}|"
                             rf"{re.escape(other)}[^.\n]{{0,120}}{re.escape(own.name)}", answer.text, re.I)
            if near and re.search(r"\b(formerly|also known as|same as|owned by|part of|aka)\b", near.group(0), re.I):
                claims.append(ClaimCheck("identity_" + other.lower(), "identity", "confused_identity",
                                         near.group(0)[:280], f"{own.name} is not {other}"))
    discovered = discover_brands(answer.text, brands)
    nobody = not any(m.kind == "recommended" for m in mentions) and not discovered
    return AnswerAnalysis(mentions=mentions, claims=claims, discovered_brands=discovered, nobody_recommended=nobody)


def citation_domains(answer: EngineAnswer) -> list[str]:
    return sorted({normalize_domain(c.url) for c in answer.citations})


__all__ = ["analyse", "check_facts", "citation_domains", "classify_brand", "discover_brands"]

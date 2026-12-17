"""Where engines get their answers (the post's "citations and sources").

* ``source_landscape`` — the dominant cited domains and why engines appear to
  trust them: how many engines and questions cite them, what kind of source
  they are, and (when a backlink source is connected) their authority.
* ``listicle_targets`` — cited "best X" / "top X" / "alternatives" pages that
  recommend competitors but not the tenant; outreach is only ever drafted.
* ``community_sources`` — Reddit, YouTube and other community pages engines lean on.
* ``third_party_freshness`` — review sites and code hosts (G2, Capterra,
  GitHub...) checked against the tenant's facts for outdated statements.
* ``trace_wrong_claims`` — fetch the pages cited next to a wrong claim and
  record which of them carry the same wrong statement.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Iterable, Optional

from .contracts import RECOMMENDING, Brand, BrandFact, domain_kind, normalize_domain
from .extraction import check_facts
from .site_health import Fetch, public_fetch, visible_text

_LISTICLE = re.compile(r"\b(best|top\s*\d*|alternatives?|vs\.?|versus|compared|comparison|review(s)?)\b", re.I)


def _recommended(row: dict[str, Any]) -> list[str]:
    return [m["brand"] for m in (row.get("analysis") or {}).get("mentions") or [] if m.get("kind") in RECOMMENDING]


def _own_recommended(row: dict[str, Any]) -> bool:
    return any(m.get("own") and m.get("kind") in RECOMMENDING for m in (row.get("analysis") or {}).get("mentions") or [])


def source_landscape(rows: list[dict[str, Any]], own_domains: set[str], competitor_domains: set[str], *,
                     authority: Optional[dict[str, float]] = None, limit: int = 30) -> list[dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    total = 0
    for r in rows:
        if r.get("status") != "answered":
            continue
        recommended = _recommended(r)
        for c in r.get("citations") or []:
            total += 1
            d = normalize_domain(c.get("domain") or c.get("url", ""))
            s = stats.setdefault(d, {"domain": d, "citations": 0, "engines": set(), "questions": set(),
                                     "countries": set(), "recommends": Counter(), "urls": Counter(),
                                     "top_position": 99})
            s["citations"] += 1
            s["engines"].add(r.get("engine"))
            s["questions"].add((r.get("question") or {}).get("question_id"))
            s["countries"].add(r.get("country"))
            s["recommends"].update(recommended)
            s["urls"][c.get("url")] += 1
            s["top_position"] = min(s["top_position"], int(c.get("position") or 99))
    out = []
    for s in sorted(stats.values(), key=lambda s: -s["citations"])[:limit]:
        kind = domain_kind(s["domain"], own_domains, competitor_domains)
        reasons = []
        if len(s["engines"]) > 1:
            reasons.append(f"cited by {len(s['engines'])} engines")
        if len(s["questions"]) >= 3:
            reasons.append(f"cited across {len(s['questions'])} questions")
        if kind in ("review_site", "community", "video", "code_host", "docs"):
            reasons.append(f"{kind.replace('_', ' ')} source")
        if s["top_position"] <= 2:
            reasons.append("often cited first")
        auth = (authority or {}).get(s["domain"])
        if auth is not None:
            reasons.append(f"authority {auth:g}")
        out.append({"domain": s["domain"], "kind": kind, "citations": s["citations"],
                    "share": round(s["citations"] / total, 4) if total else None,
                    "engines": sorted(e for e in s["engines"] if e), "questions": len(s["questions"]),
                    "countries": sorted(c for c in s["countries"] if c),
                    "recommends": [b for b, _ in s["recommends"].most_common(5)],
                    "top_urls": [u for u, _ in s["urls"].most_common(5)], "authority": auth,
                    "trust_reasons": reasons})
    return out


def listicle_targets(rows: list[dict[str, Any]], own: Brand, *, limit: int = 30) -> list[dict[str, Any]]:
    """Cited comparison pages where engines recommend others but not the tenant."""
    own_domains = {normalize_domain(d) for d in own.domains}
    pages: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r.get("status") != "answered" or _own_recommended(r):
            continue
        recommended = [b for b in _recommended(r) if b.lower() != own.name.lower()]
        if not recommended:
            continue
        for c in r.get("citations") or []:
            url = c.get("url", "")
            if domain_kind(c.get("domain", ""), own_domains, set()) == "own":
                continue
            if not _LISTICLE.search(f"{url} {c.get('title') or ''}"):
                continue
            p = pages.setdefault(url, {"url": url, "domain": c.get("domain"), "title": c.get("title"),
                                       "answers": 0, "engines": set(), "recommends": Counter(), "questions": set(),
                                       "question_ids": set()})
            p["answers"] += 1
            p["engines"].add(r.get("engine"))
            p["recommends"].update(recommended)
            p["questions"].add((r.get("question") or {}).get("text"))
            # Which questions contributed, so erasing one finds every copy of its text.
            p["question_ids"].add((r.get("question") or {}).get("question_id"))
    ranked = sorted(pages.values(), key=lambda p: (-p["answers"], -len(p["engines"])))[:limit]
    return [{**p, "engines": sorted(p["engines"]), "recommends": [b for b, _ in p["recommends"].most_common(5)],
             "questions": sorted(q for q in p["questions"] if q)[:5],
             "question_ids": sorted(q for q in p["question_ids"] if q)} for p in ranked]


def community_sources(rows: list[dict[str, Any]], *, kinds: Iterable[str] = ("community", "video"),
                      limit: int = 30) -> list[dict[str, Any]]:
    wanted = set(kinds)
    urls: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r.get("status") != "answered":
            continue
        for c in r.get("citations") or []:
            kind = domain_kind(c.get("domain", ""), set(), set())
            if kind not in wanted:
                continue
            u = urls.setdefault(c["url"], {"url": c["url"], "domain": c.get("domain"), "kind": kind,
                                           "answers": 0, "engines": set(), "own_recommended": 0})
            u["answers"] += 1
            u["engines"].add(r.get("engine"))
            u["own_recommended"] += int(_own_recommended(r))
    ranked = sorted(urls.values(), key=lambda u: -u["answers"])[:limit]
    return [{**u, "engines": sorted(u["engines"])} for u in ranked]


async def third_party_freshness(urls: Iterable[str], facts: Iterable[BrandFact], own: Brand, *,
                                fetch: Fetch = public_fetch) -> list[dict[str, Any]]:
    """Fetch the tenant's review-site and code-host listings and flag outdated or wrong statements."""
    facts = list(facts)
    out = []
    for url in dict.fromkeys(urls):
        kind = domain_kind(url, set(), set())
        page = await fetch(url, {"User-Agent": "Mozilla/5.0 (compatible; AetherSiteCheck/1.0)"})
        if page.status != 200:
            out.append({"url": url, "kind": kind, "status": page.status or page.error, "claims": [], "stale": False,
                        "unreadable": True})
            continue
        claims = [c.to_dict() for c in check_facts(visible_text(page.text), facts, own)]
        bad = [c for c in claims if c["verdict"] in ("wrong", "outdated", "confused_identity")]
        out.append({"url": url, "kind": kind, "status": 200, "claims": claims, "stale": bool(bad),
                    "unreadable": False, "wrong": bad})
    return out


async def trace_wrong_claims(rows: list[dict[str, Any]], facts: Iterable[BrandFact], own: Brand, *,
                             fetch: Fetch = public_fetch, max_pages: int = 40) -> dict[str, list[str]]:
    """``{fact_id: [cited urls that repeat the wrong statement]}`` for answers with wrong claims."""
    facts = list(facts)
    wanted: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        bad = {c["fact_id"] for c in (r.get("analysis") or {}).get("claims") or []
               if c.get("verdict") in ("wrong", "outdated")}
        if not bad:
            continue
        for c in r.get("citations") or []:
            for fid in bad:
                wanted[c["url"]].add(fid)
    texts: dict[str, str] = {}
    for url in list(wanted)[:max_pages]:
        page = await fetch(url, {"User-Agent": "Mozilla/5.0 (compatible; AetherSiteCheck/1.0)"})
        if page.status == 200:
            texts[url] = visible_text(page.text)
    traced: dict[str, set[str]] = defaultdict(set)
    for url, text in texts.items():
        for claim in check_facts(text, facts, own):
            if claim.verdict in ("wrong", "outdated") and claim.fact_id in wanted[url]:
                traced[claim.fact_id].add(url)
    return {fid: sorted(urls) for fid, urls in traced.items()}


__all__ = ["community_sources", "listicle_targets", "source_landscape", "third_party_freshness",
           "trace_wrong_claims"]

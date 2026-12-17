"""Turn analysed answers into the numbers the post asks for.

Each kept separate: mentions, citations and recommendations; where the brand
appears (position), not only whether; share of voice against every tracked
competitor; the discovery score, which leaves branded questions out; questions
where nobody is recommended; the domains engines cite; and what changed since
the previous run.

Rows are the stored answer records (``store.AnswerRepository``). Fixture
answers (surface ``fixture``) are scored only when ``include_fixtures`` is set,
so seeded data never reaches a production score.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Iterable, Optional

from .contracts import RECOMMENDING, VISIBLE, domain_kind

DIMENSIONS = ("engine", "country", "persona", "intent", "register", "surface")


def _ok(rows: Iterable[dict[str, Any]], include_fixtures: bool) -> list[dict[str, Any]]:
    return [r for r in rows if r.get("status") == "answered" and (include_fixtures or r.get("surface") != "fixture")]


def _own(row: dict[str, Any]) -> Optional[dict[str, Any]]:
    return next((m for m in (row.get("analysis") or {}).get("mentions") or [] if m.get("own")), None)


def _rate(num: float, den: float) -> Optional[float]:
    return round(num / den, 4) if den else None


def visibility(rows: list[dict[str, Any]], own_domains: set[str]) -> dict[str, Any]:
    """Discovery metrics over non-branded answers only."""
    unbranded = [r for r in rows if not (r.get("question") or {}).get("branded")]
    weight = sum(float((r.get("question") or {}).get("weight") or 1.0) for r in unbranded)
    rec = vis = cited = 0.0
    positions: Counter[str] = Counter()
    ranks: list[int] = []
    for r in unbranded:
        w = float((r.get("question") or {}).get("weight") or 1.0)
        m = _own(r) or {}
        kind = m.get("kind", "absent")
        if kind in RECOMMENDING:
            rec += w
        if kind in VISIBLE:
            vis += w
        if any(domain_kind(c.get("domain", ""), own_domains, set()) == "own" for c in r.get("citations") or []):
            cited += w
        positions[m.get("position", "absent")] += 1
        if m.get("rank"):
            ranks.append(int(m["rank"]))
    return {
        "answers": len(unbranded),
        "discovery_score": _rate(rec, weight),
        "mention_rate": _rate(vis, weight),
        "recommendation_rate": _rate(rec, weight),
        "citation_rate": _rate(cited, weight),
        "average_rank": round(sum(ranks) / len(ranks), 2) if ranks else None,
        "positions": dict(positions),
    }


def share_of_voice(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each brand's share of all recommendations (and of all mentions), weighted by question."""
    rec: dict[str, float] = defaultdict(float)
    vis: dict[str, float] = defaultdict(float)
    own_flag: dict[str, bool] = {}
    for r in rows:
        if (r.get("question") or {}).get("branded"):
            continue
        w = float((r.get("question") or {}).get("weight") or 1.0)
        for m in (r.get("analysis") or {}).get("mentions") or []:
            own_flag[m["brand"]] = bool(m.get("own"))
            if m.get("kind") in RECOMMENDING:
                rec[m["brand"]] += w
            if m.get("kind") in VISIBLE:
                vis[m["brand"]] += w
    total_rec, total_vis = sum(rec.values()), sum(vis.values())
    brands = sorted(set(own_flag), key=lambda b: (-rec[b], -vis[b], b))
    return [{"brand": b, "own": own_flag[b], "recommendation_share": _rate(rec[b], total_rec),
             "mention_share": _rate(vis[b], total_vis)} for b in brands]


def nobody_recommended(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Questions where no engine recommended anyone: open ground."""
    by_q: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_q[(r.get("question") or {}).get("question_id", "")].append(r)
    out = []
    for qid, answers in by_q.items():
        if answers and all((a.get("analysis") or {}).get("nobody_recommended") for a in answers):
            q = answers[0].get("question") or {}
            out.append({"question_id": qid, "text": q.get("text"), "intent": q.get("intent"),
                        "engines": sorted({a.get("engine") for a in answers})})
    return sorted(out, key=lambda x: x["text"] or "")


def discovered_competitors(rows: list[dict[str, Any]], *, min_answers: int = 2) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    engines: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        for name in (r.get("analysis") or {}).get("discovered_brands") or []:
            counts[name] += 1
            engines[name].add(r.get("engine"))
    return [{"brand": b, "answers": n, "engines": sorted(engines[b])}
            for b, n in counts.most_common() if n >= min_answers]


def citation_domains(rows: list[dict[str, Any]], own_domains: set[str], competitor_domains: set[str],
                     limit: int = 50) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    urls: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        for c in r.get("citations") or []:
            counts[c["domain"]] += 1
            urls[c["domain"]][c["url"]] += 1
    total = sum(counts.values())
    return [{"domain": d, "kind": domain_kind(d, own_domains, competitor_domains), "citations": n,
             "share": _rate(n, total), "top_urls": [u for u, _ in urls[d].most_common(5)]}
            for d, n in counts.most_common(limit)]


def cited_not_recommended(rows: list[dict[str, Any]], own_domains: set[str]) -> list[dict[str, Any]]:
    """The tenant's own pages that engines cite while recommending someone else."""
    pages: dict[str, dict[str, Any]] = {}
    for r in rows:
        m = _own(r) or {}
        if m.get("kind") in RECOMMENDING:
            continue
        recommended = [x["brand"] for x in (r.get("analysis") or {}).get("mentions") or []
                       if x.get("kind") in RECOMMENDING and not x.get("own")]
        for c in r.get("citations") or []:
            if domain_kind(c.get("domain", ""), own_domains, set()) != "own":
                continue
            page = pages.setdefault(c["url"], {"url": c["url"], "answers": 0, "recommended_instead": Counter()})
            page["answers"] += 1
            page["recommended_instead"].update(recommended)
    return sorted(({**p, "recommended_instead": [b for b, _ in p["recommended_instead"].most_common(5)]}
                   for p in pages.values()), key=lambda p: -p["answers"])


def claim_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    verdicts: Counter[str] = Counter()
    wrong: dict[str, dict[str, Any]] = {}
    for r in rows:
        for c in (r.get("analysis") or {}).get("claims") or []:
            verdicts[c["verdict"]] += 1
            if c["verdict"] in ("wrong", "outdated", "confused_identity"):
                item = wrong.setdefault(c["fact_id"], {"fact_id": c["fact_id"], "kind": c["kind"],
                                                       "expected": c["expected"], "answers": 0, "engines": set(),
                                                       "examples": [], "traced_to": set()})
                item["answers"] += 1
                item["engines"].add(r.get("engine"))
                if len(item["examples"]) < 3:
                    item["examples"].append(c["statement"])
                item["traced_to"].update(c.get("traced_to") or [])
    return {"verdicts": dict(verdicts),
            "wrong_facts": [{**w, "engines": sorted(w["engines"]), "traced_to": sorted(w["traced_to"])}
                            for w in sorted(wrong.values(), key=lambda w: -w["answers"])]}


def breakdown(rows: list[dict[str, Any]], own_domains: set[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for dim in DIMENSIONS:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            key = r.get(dim) if dim in ("engine", "country", "surface") else (r.get("question") or {}).get(dim)
            groups[str(key or "unspecified")].append(r)
        out[dim] = {k: visibility(v, own_domains) for k, v in sorted(groups.items())}
    return out


def score_run(rows: Iterable[dict[str, Any]], *, own_domains: set[str], competitor_domains: set[str],
              include_fixtures: bool = False) -> dict[str, Any]:
    ok = _ok(rows, include_fixtures)
    return {
        "answers": len(ok),
        "overall": visibility(ok, own_domains),
        "share_of_voice": share_of_voice(ok),
        "breakdown": breakdown(ok, own_domains),
        "nobody_recommended": nobody_recommended(ok),
        "discovered_competitors": discovered_competitors(ok),
        "citation_domains": citation_domains(ok, own_domains, competitor_domains),
        "cited_not_recommended": cited_not_recommended(ok, own_domains),
        "claims": claim_summary(ok),
        # API answers versus licensed consumer-surface answers, side by side.
        "surface_gap": breakdown(ok, own_domains)["surface"],
    }


def compare(previous: Iterable[dict[str, Any]], current: Iterable[dict[str, Any]], *,
            include_fixtures: bool = False) -> dict[str, Any]:
    """What changed since the last run, per question and engine (gained, lost, moved)."""

    def index(rows):
        out: dict[tuple[str, str, str], dict[str, Any]] = {}
        for r in _ok(rows, include_fixtures):
            key = ((r.get("question") or {}).get("question_id", ""), r.get("engine", ""), r.get("country", ""))
            # Repeats: keep the best outcome, so one unlucky sample is not a loss.
            m = _own(r) or {}
            prev = out.get(key)
            if prev is None or (m.get("kind") in RECOMMENDING and prev.get("kind") not in RECOMMENDING):
                out[key] = {"kind": m.get("kind", "absent"), "rank": m.get("rank"),
                            "text": (r.get("question") or {}).get("text")}
        return out

    before, after = index(previous), index(current)
    gained, lost, moved = [], [], []
    for key in sorted(set(before) & set(after)):
        b, a = before[key], after[key]
        item = {"question_id": key[0], "engine": key[1], "country": key[2], "text": a["text"],
                "before": b["kind"], "after": a["kind"], "rank_before": b["rank"], "rank_after": a["rank"]}
        if a["kind"] in RECOMMENDING and b["kind"] not in RECOMMENDING:
            gained.append(item)
        elif b["kind"] in RECOMMENDING and a["kind"] not in RECOMMENDING:
            lost.append(item)
        elif a["rank"] != b["rank"] and a["rank"] and b["rank"]:
            moved.append(item)
    return {"compared": len(set(before) & set(after)), "gained": gained, "lost": lost, "moved": moved,
            "new": len(set(after) - set(before)), "dropped": len(set(before) - set(after))}


__all__ = ["DIMENSIONS", "breakdown", "citation_domains", "cited_not_recommended", "claim_summary", "compare",
           "discovered_competitors", "nobody_recommended", "score_run", "share_of_voice", "visibility"]

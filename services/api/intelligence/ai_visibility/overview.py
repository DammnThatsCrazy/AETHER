"""Visibility 360: one read of how answer engines see the tenant.

Sections, each with the evidence it stands on:

* ``scores`` — discovery score, mention/recommendation/citation rates, share
  of voice, by engine, country, persona, intent, register and surface, for the
  newest completed run of each question set, plus what changed since the last;
* ``sources_cited`` — dominant cited domains and why engines trust them,
  listicles to get into, community pages, cited-not-recommended own pages;
* ``claims`` — wrong, outdated and confused statements, traced to sources;
* ``site`` — crawler access and site-health findings;
* ``referrals`` — AI-referred visitors, conversions and revenue (first party);
* ``agents`` — coding-agent install certification per agent;
* ``gaps`` — every gap priced by impact, with the fix drafted for it;
* ``readiness`` — engines and sources configured, entitlement, monthly budget.

A section with no evidence says so (``state: "no_data"``); nothing is invented.
"""
from __future__ import annotations

from typing import Any, Optional

from .citations import community_sources, listicle_targets, source_landscape
from .contracts import Brand, normalize_domain
from .engines import readiness as engine_readiness
from .fixes import find_gaps
from .harness import HarnessService
from .questions import QuestionSet
from .scoring import score_run
from .store import (
    AnswerRepository,
    FixRepository,
    HarnessRunRepository,
    ProbeRunRepository,
    QuestionSetRepository,
    SiteCheckRepository,
    latest_site_report,
    stored_listings,
)
from shared.common.all_rows import ALL_ROWS


def _section(data: Any, *, empty: bool) -> dict[str, Any]:
    return {"state": "no_data" if empty else "available", "data": data}


async def latest_run(tenant_id: str, set_id: str, runs: Optional[ProbeRunRepository] = None) -> Optional[dict[str, Any]]:
    runs = runs or ProbeRunRepository()
    done = [r for r in await runs.list(tenant_id, set_id=set_id, limit=200) if r.get("state") in ("completed", "partial")]
    return max(done, key=lambda r: str(r.get("finished_at") or ""), default=None)


async def visibility_360(tenant_id: str, *, set_id: Optional[str] = None, sources: Any = None,
                         probes: Any = None, referrals: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    sets_repo, answers_repo = QuestionSetRepository(), AnswerRepository()
    set_rows = await sets_repo.list(tenant_id, limit=100)
    if set_id:
        set_rows = [r for r in set_rows if r.get("set_id") == set_id]
    per_set = []
    all_rows: list[dict[str, Any]] = []
    own: Optional[Brand] = None
    competitor_domains: set[str] = set()
    for row in set_rows:
        qs = QuestionSet.from_dict(row)
        own = own or qs.own()
        competitor_domains |= {normalize_domain(d) for b in qs.competitors() for d in b.domains}
        run = await latest_run(tenant_id, qs.set_id)
        rows = await answers_repo.for_run(tenant_id, run["run_id"]) if run else []
        all_rows.extend(r for r in rows if run and (run.get("allow_fixtures") or r.get("surface") != "fixture"))
        per_set.append({"set_id": qs.set_id, "name": qs.name, "category": qs.category, "cadence": qs.cadence,
                        "questions": len(qs.questions), "engines": list(qs.engines),
                        "latest_run": {k: run.get(k) for k in ("run_id", "state", "finished_at", "answers_used",
                                                               "spend_usd", "errors", "trigger")} if run else None,
                        "scores": (run or {}).get("scores"), "changes": (run or {}).get("changes")})
    own_domains = {normalize_domain(d) for d in (own.domains if own else ())}
    site_rows = await SiteCheckRepository().list(tenant_id, limit=50)
    site_report = latest_site_report(site_rows)
    harness = await HarnessRunRepository().list(tenant_id, limit=200)
    # Gaps come from each agent and task's latest run: a later certified run
    # supersedes an earlier failure.
    latest_harness = await HarnessService().latest(tenant_id)
    fixes = await FixRepository().list(tenant_id, limit=ALL_ROWS)
    authority = await sources.authority(tenant_id) if sources is not None else {}
    landscape = source_landscape(all_rows, own_domains, competitor_domains, authority=authority)
    listicles = listicle_targets(all_rows, own) if own else []
    # With several sets, score the latest runs' answers together so score-based
    # gaps (wrong claims, cited-but-not-recommended pages) are not dropped.
    merged_scores = (per_set[0]["scores"] if len(per_set) == 1 else
                     score_run(all_rows, own_domains=own_domains, competitor_domains=competitor_domains,
                               include_fixtures=True) if all_rows else None)
    gaps = find_gaps(all_rows, own=own, scores=merged_scores, site=site_report,
                     third_party=stored_listings(site_rows), harness_runs=latest_harness, listicles=listicles,
                     value_per_visitor_usd=(referrals or {}).get("value_per_visitor_usd")) if own else []
    drafted = {f.get("gap_id"): f for f in fixes}
    claims = [s["scores"]["claims"] for s in per_set if s.get("scores")]
    budget = await probes.budget(tenant_id) if probes is not None else None
    entitled = None
    if probes is not None:
        try:
            entitled = await probes.entitled(tenant_id)
        except Exception:
            entitled = None
    return {
        "tenant_id": tenant_id,
        "own_brand": own.to_dict() if own else None,
        "question_sets": _section(per_set, empty=not per_set),
        "sources_cited": _section({"domains": landscape, "listicles": listicles,
                                   "community": community_sources(all_rows)}, empty=not all_rows),
        "claims": _section(claims, empty=not claims),
        "site": _section(site_report, empty=site_report is None),
        "referrals": _section(referrals, empty=not referrals or not (referrals.get("first_party") or {})
                              .get("totals", {}).get("visitors")),
        "agents": _section(harness, empty=not harness),
        "gaps": _section([{**g, "fix": {k: drafted[g["gap_id"]].get(k) for k in ("fix_id", "state", "title")}
                           if g["gap_id"] in drafted else None} for g in gaps[:100]], empty=not gaps),
        "fixes": _section(sorted(fixes, key=lambda f: str(f.get("drafted_at") or ""), reverse=True)[:100],
                          empty=not fixes),
        "readiness": {"engines": engine_readiness(),
                      "sources": await sources.status(tenant_id) if sources is not None else None,
                      "entitled": entitled, "budget": budget},
    }


__all__ = ["latest_run", "visibility_360"]

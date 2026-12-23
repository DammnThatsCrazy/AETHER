"""Ghost Market: the options agents could see and did not end up using.

A ghost is ``passed_over``, ``blocked`` (a rule stopped it) or ``tried`` (it failed, or
the agent left it for another). An option that no record shows the agent is not one.
What became of an option comes from ``decisions.tracked_options``, so this screen and
Choice 360 cannot disagree. Nothing here names a person or an amount, and nothing is stored.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Iterable, Optional

from intelligence.agent_behavior.decisions import project_decisions
from intelligence.agent_behavior.facts import AgentFact
from intelligence.agent_behavior.read_models import decision_parts
from intelligence.agent_choice.decisions import tracked_options
from shared.temporal.instant import MIN_INSTANT, coerce_utc_lenient

KINDS = ("passed_over", "blocked", "tried")
MAX_OPTIONS = 200
MAX_TASKS = 20          # shown for each reason
_FAILED = frozenset({"failed", "aborted", "cancelled", "canceled", "timed_out", "timeout", "error"})
_WORKED = frozenset({"succeeded", "settled", "completed", "finished"})
#: Reasons with words on the screens. Any other text is the agent's own and is not repeated.
_REASONS = frozenset({"cost", "failed", "instructed", "missing_capability", "not_permitted", "quality", "slow"})
_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}")


def _at(moment: Optional[str]) -> Any:
    return coerce_utc_lenient(moment) or MIN_INSTANT


def _category(text: Any) -> Optional[str]:
    if not text or text == "unspecified":
        return None
    return text if text in _REASONS else "other"


def _rule(stopped: Iterable[str], by_id: dict[str, AgentFact]) -> dict[str, Any]:
    rules = [by_id[ref] for ref in stopped]
    named = [f.policy_id for f in rules if f.policy_id and _CODE.fullmatch(f.policy_id)]
    return {"policy": named[0] if named else None,
            "codes": sorted({code for f in rules for code in f.policy_reason_codes if _CODE.fullmatch(code)})}


def _read(envelope: dict[str, Any], by_id: dict[str, AgentFact]) -> Optional[dict[str, Any]]:
    """One decision: which options were used, and what became of the others. None when it lists no option."""
    group = [by_id[ref] for ref in envelope["evidence"]]
    seen = tracked_options({"envelope": envelope, **decision_parts(group)})
    if not seen.options:
        return None
    blocked = envelope["opportunity"]["blocked"]
    rejected = {item["candidate"]: item["rejected"]["value"] for item in envelope["candidates"]["candidates"] if item["rejected"]}
    last = seen.picks[-1] if seen.picks else None
    used, dropped = [], []
    for option in seen.options:
        name = option["name"]
        state = seen.results.get(name)
        stopped = [*blocked.get(name, ()), *blocked.get("*", ())]
        reason = None
        if state in _WORKED:
            used.append(name)
            continue
        if state in _FAILED:
            kind, reason = "tried", "failed"
        elif stopped:
            kind = "blocked"
        elif name == last and "replaced_by" not in option:
            used.append(name)
            continue
        elif name in seen.picks or name in seen.results:
            kind = "tried"
        elif name in rejected:
            kind, reason = "passed_over", _category(rejected[name])
        elif seen.picks:
            kind = "passed_over"
        else:
            continue                # the agent has not decided
        dropped.append({"option": name, "kind": kind, "reason": reason, "rule": _rule(stopped, by_id) if kind == "blocked" else None,
                        "evidence": option["evidence"]})
    scope = envelope["scope"]
    return {
        "decision_ref": envelope["decision_id"], "agent": envelope["decision_actor"].get("value"), "run": scope["run_id"],
        "at": envelope["opened_at"], "options": [option["name"] for option in seen.options], "used": used, "dropped": dropped,
        "winner": used[-1] if used else None, "settled": bool(used) or len(dropped) == len(seen.options),
        "worked": any(state in _WORKED for state in seen.results.values()),
        "tasks": sorted({(f.agent_ref or "", f.run_id or "", f.task_ref) for f in group if f.task_ref}),
    }


def _empty_ground(facts: list[AgentFact], read: list[dict[str, Any]]) -> dict[str, Any]:
    """Tasks that no option on record completed, by the reason where one was recorded."""
    ends = {(f.agent_ref or "", f.run_id or "", f.task_ref): f.event_type for f in facts
            if f.event_type in ("agent_task_completed", "agent_task_failed") and f.task_ref}
    tasks: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for item in read:
        for task in item["tasks"]:
            tasks[task].append(item)
    groups: dict[Optional[str], list[dict[str, Any]]] = defaultdict(list)
    for (agent, run, ref), made in tasks.items():
        end = ends.get((agent, run, ref))
        if end == "agent_task_completed" or end is None and any(item["worked"] for item in made):
            continue
        lacking = any(ghost["reason"] == "missing_capability" for item in made for ghost in item["dropped"])
        groups["missing_capability" if lacking else None].append({
            "task": ref, "agent": agent or None, "run": run or None, "at": made[0]["at"], "state": "failed" if end else "no_result",
            "options": list(dict.fromkeys(name for item in made for name in item["options"])), "decision_ref": made[-1]["decision_ref"]})
    answer = []
    for reason, found in sorted(groups.items(), key=lambda item: item[0] is None):
        count = Counter(task["state"] for task in found)
        answer.append({"reason": reason, "failed": count["failed"], "no_result": count["no_result"],
                       "tasks": sorted(found, key=lambda task: _at(task["at"]), reverse=True)[:MAX_TASKS]})
    return {"failed": sum(group["failed"] for group in answer), "no_result": sum(group["no_result"] for group in answer), "groups": answer}


def market(facts: list[AgentFact], start: Optional[str], end: Optional[str], *, option: Optional[str] = None, kind: Optional[str] = None,
           agent: Optional[str] = None, limit: int = 50, truncated: bool = False) -> dict[str, Any]:
    """Every settled decision that began in the window, its dropped options and the ground nothing covered."""
    by_id = {f.event_id: f for f in facts}
    first, last = _at(start), _at(end)
    read = [item for envelope in project_decisions(facts)["decisions"]
            if first <= _at(envelope["opened_at"]) <= last and (item := _read(envelope, by_id))]
    agents = sorted({item["agent"] for item in read if item["agent"]})
    read = [item for item in read if agent is None or item["agent"] == agent]
    if option is not None:
        read = [item for item in read if option in item["options"]]
    counts: dict[str, Counter] = defaultdict(Counter)
    ghosts = []
    for item in sorted(read, key=lambda item: _at(item["at"]), reverse=True):
        for name in item["used"]:
            counts[name]["used"] += 1
        for ghost in item["dropped"]:
            counts[ghost["option"]][ghost["kind"]] += 1
            if (option is None or ghost["option"] == option) and (kind is None or ghost["kind"] == kind):
                ghosts.append({**{key: item[key] for key in ("decision_ref", "agent", "run", "at", "winner")}, **ghost})
    rows = [{"name": name, "used": count["used"], **{each: count[each] for each in KINDS}} for name, count in counts.items()
            if option is None or name == option]
    rows.sort(key=lambda row: (-sum(row[each] for each in ("used", *KINDS)), row["name"]))
    settled = sum(item["settled"] for item in read)
    state = "observed" if read else "unknown" if truncated else "not_observed"
    return {
        "asked": {"option": option, "state": state, "decisions": len(read)} if option is not None else None,
        "decisions": {"read": len(read), "settled": settled, "not_settled": len(read) - settled},
        "agents": agents, "options": rows[:MAX_OPTIONS], "options_total": len(rows),
        "ghosts": ghosts[:limit], "ghosts_total": len(ghosts), "empty_ground": _empty_ground(facts, read),
    }


_SESSION_KINDS = {"failed": "tried", "no_result": "tried", "not_permitted": "blocked", "not_attempted": "passed_over"}


def session_ghosts(runs: Iterable[dict[str, Any]], *, more: bool = False) -> dict[str, Any]:
    """The same question for imported sessions. What only the agent said is ``claimed`` and counted apart."""
    ghosts, gaps, sessions = [], Counter(), 0
    for run in runs:
        sessions += 1
        for gap in run["gaps"]:
            gaps[gap["kind"]] += gap["count"]
        for decision in run["decisions"]:
            chosen = decision["facts"]["selected"]["options"]
            for option in decision["options"]:
                kind = _SESSION_KINDS.get(option["result"])
                if kind is None or option["name"] in chosen and option["result"] == "no_result":
                    continue
                winner = next((name for name in chosen if name != option["name"]), None)
                ghosts.append({"decision_ref": decision["decision_ref"], "at": decision["decided_at"], "option": option["name"],
                               "kind": kind, "known": option["known"], "winner": winner,
                               "reason": (decision["reason"] or {}).get("category")})
    ghosts.sort(key=lambda ghost: _at(ghost["at"]), reverse=True)
    return {"sessions": sessions, "more": more, "ghosts": ghosts[:MAX_OPTIONS], "ghosts_total": len(ghosts),
            "recorded": sum(ghost["known"] == "observed" for ghost in ghosts),
            "claimed": sum(ghost["known"] != "observed" for ghost in ghosts),
            "gaps": [{"kind": kind, "count": count} for kind, count in sorted(gaps.items())]}

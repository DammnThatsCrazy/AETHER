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
MAX_NAMES = 5           # options named for each task
#: Reasons with words on the screens. Any other text is the agent's own and is not repeated.
_REASONS = frozenset({"cost", "failed", "instructed", "missing_capability", "not_permitted", "quality", "slow"})
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}")


def moment(at: Optional[str]) -> Any:
    return coerce_utc_lenient(at) or MIN_INSTANT


def _category(text: Any) -> Optional[str]:
    if not text or text == "unspecified":
        return None
    return text if isinstance(text, str) and text in _REASONS else "other"


def _rule(stopped: Iterable[str], by_id: dict[str, AgentFact]) -> dict[str, Any]:
    rules = [by_id[ref] for ref in stopped]
    named = [f.policy_id for f in rules if f.policy_id and CODE.fullmatch(f.policy_id)]
    return {"policy": named[0] if named else None,
            "codes": sorted({code for f in rules for code in f.policy_reason_codes if CODE.fullmatch(code)})}


def read_decision(envelope: dict[str, Any], by_id: dict[str, AgentFact]) -> Optional[dict[str, Any]]:
    """One decision: which options were used, and what became of the others. None when it lists no option.

    The order of events decides: a rule does not stop what ran after it, and an option that the agent went
    back to was not left. How a run ended is what its own event says, never the free text of an outcome."""
    group = [by_id[ref] for ref in envelope["evidence"]]
    seen = tracked_options({"envelope": envelope, **decision_parts(group)})
    if not seen.options:
        return None
    place = {ref: n for n, ref in enumerate(envelope["evidence"])}
    stops, listed = envelope["opportunity"]["blocked"], envelope["candidates"]["candidates"]
    # A refusal of something that is not on the list says nothing about what is.
    whole = [ref for ref in stops.get("*", ()) if not by_id[ref].object_ref]
    rejected = {item["candidate"]: item["rejected"] for item in listed if item["rejected"]}
    chosen = {name: at for at, name in seen.chosen}
    if seen.pick:
        chosen.setdefault(seen.pick, place[envelope["selected_action"]["evidence"][0]])
    left: dict[str, int] = {}
    for switch in seen.switches:                # leaving one is choosing the other
        at = place[switch["evidence"]]
        left[switch["from"]] = max(at, left.get(switch["from"], -1))
        chosen[switch["to"]] = max(at, chosen.get(switch["to"], -1))
    ended: dict[str, tuple[int, bool]] = {}     # the last end of each option, and whether it was a success
    ran: dict[str, int] = {}
    worked = False
    for run in seen.runs:
        name, at, kind = run["option"], place[run["evidence"]], by_id[run["evidence"]].event_type
        success = kind.endswith(("_succeeded", "_settled"))
        worked = worked or success
        if name is None:
            continue
        ran[name] = max(at, ran.get(name, -1))
        if success or kind.endswith(("_failed", "_aborted")):
            ended[name] = max((at, success), ended.get(name, (-1, False)))
    last_choice = max(chosen.values(), default=-1)
    used, dropped = [], []
    for option in seen.options:
        name = option["name"]
        stopped = [*stops.get(name, ()), *whole]
        stopped_at = max((place[ref] for ref in stopped), default=-1)
        end_at, success = ended.get(name, (-1, False))
        taken = max(chosen.get(name, -1), ran.get(name, -1))
        refused = rejected.get(name)
        reason = None
        if success:
            used.append((end_at, name))
            continue
        if end_at >= 0 and end_at == taken:
            kind, reason = "tried", "failed"
        elif stopped_at > ran.get(name, -1):
            kind = "blocked"
        elif taken < 0 and refused:
            kind, reason = "passed_over", _category(refused["value"])
        elif taken < 0 and name in left:
            kind = "tried"
        elif taken < 0 and (chosen or ran):
            kind = "passed_over"
        elif taken < 0:
            continue                # the agent has not decided
        elif refused and place[refused["evidence"][0]] > taken:
            kind, reason = "tried", _category(refused["value"])
        elif left.get(name, -1) > taken or last_choice > taken:
            kind = "tried"
        else:
            used.append((taken, name))      # in use: nothing says that it ended
            continue
        dropped.append({"option": name, "kind": kind, "reason": reason, "rule": _rule(stopped, by_id) if kind == "blocked" else None,
                        "evidence": option["evidence"]})
    scope = envelope["scope"]
    return {
        "decision_ref": envelope["decision_id"], "agent": envelope["decision_actor"].get("value"), "run": scope["run_id"],
        "at": envelope["opened_at"], "options": [option["name"] for option in seen.options], "used": [name for _, name in sorted(used)],
        "used_at": by_id[envelope["evidence"][max(used)[0]]].occurred_at if used else None,
        "dropped": dropped, "winner": max(used)[1] if used else None, "settled": bool(used) or len(dropped) == len(seen.options),
        "worked": worked, "lacking": any(f.event_type == "agent_candidate_rejected" and f.attr("reason", "rejectionReason") == "missing_capability"
                                         for f in group),
        "tasks": sorted({(f.agent_ref or "", f.run_id or "", f.task_ref) for f in group if f.task_ref}),
        "keys": {(f.agent_ref, f.run_id, ref) for f in group for ref in (f.decision_ref, None if f.decision_ref else f.task_ref) if ref},
    }


def _empty_ground(facts: list[AgentFact], read: list[dict[str, Any]], option: Optional[str], agent: Optional[str]) -> dict[str, Any]:
    """Tasks that no option on record completed, by the reason where one was recorded. One that a later run completed was.

    ``read`` is every decision: what completed a task may be an option, or an agent, that was not asked about."""
    ends = {(f.agent_ref or "", f.run_id or "", f.task_ref): f for f in facts
            if f.event_type in ("agent_task_completed", "agent_task_failed") and f.task_ref}
    completed: dict[str, Any] = {}              # when each task was last completed, by any run
    for (_, _, ref), end in ends.items():
        if end.event_type == "agent_task_completed":
            completed[ref] = max(moment(end.occurred_at), completed.get(ref, MIN_INSTANT))
    tasks: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for item in read:
        for task in item["tasks"]:
            tasks[task].append(item)
    groups: dict[Optional[str], list[dict[str, Any]]] = defaultdict(list)
    for (by, run, ref), made in tasks.items():
        end = ends.get((by, run, ref))
        if end is None and any(item["worked"] for item in made):
            continue
        if ref in completed and completed[ref] >= moment(end.occurred_at if end else made[-1]["at"]):
            continue
        names = list(dict.fromkeys(name for item in made for name in item["options"]))
        if option is not None and option not in names or agent not in (None, by):
            continue
        groups["missing_capability" if any(item["lacking"] for item in made) else None].append({
            "task": ref, "agent": by or None, "run": run or None, "at": made[0]["at"], "state": "failed" if end else "no_result",
            "options": names[:MAX_NAMES], "options_total": len(names), "decision_ref": made[-1]["decision_ref"]})
    answer = []
    for reason, found in sorted(groups.items(), key=lambda item: item[0] is None):
        count = Counter(task["state"] for task in found)
        answer.append({"reason": reason, "failed": count["failed"], "no_result": count["no_result"],
                       "tasks": sorted(found, key=lambda task: moment(task["at"]), reverse=True)[:MAX_TASKS]})
    return {"failed": sum(group["failed"] for group in answer), "no_result": sum(group["no_result"] for group in answer), "groups": answer}


def market(facts: list[AgentFact], start: Optional[str], end: Optional[str], *, option: Optional[str] = None, kind: Optional[str] = None,
           agent: Optional[str] = None, limit: int = 50, truncated: bool = False,
           earlier: frozenset = frozenset()) -> dict[str, Any]:
    """Every settled decision that began in the window, its dropped options and the ground nothing covered.

    ``earlier`` holds the agent, run and reference of work with facts older than ``facts``. Its start was not
    read, so it is neither new nor whole, and it is left out."""
    by_id = {f.event_id: f for f in facts}
    first, last = moment(start), moment(end)
    read = [item for envelope in project_decisions(facts)["decisions"]
            if first <= moment(envelope["opened_at"]) <= last and (item := read_decision(envelope, by_id)) and not item["keys"] & earlier]
    ground = _empty_ground(facts, read, option, agent)
    agents = sorted({item["agent"] for item in read if item["agent"]})
    read = [item for item in read if agent is None or item["agent"] == agent]
    if option is not None:
        read = [item for item in read if option in item["options"]]
    counts: dict[str, Counter] = defaultdict(Counter)
    ghosts = []
    for item in sorted(read, key=lambda item: moment(item["at"]), reverse=True):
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
        "asked": {"option": option, "agent": agent, "state": state, "decisions": len(read)} if option is not None else None,
        "decisions": {"read": len(read), "settled": settled, "not_settled": len(read) - settled},
        "agents": agents, "options": rows[:MAX_OPTIONS], "options_total": len(rows),
        "ghosts": ghosts[:limit], "ghosts_total": len(ghosts), "empty_ground": ground,
    }


_SESSION_KINDS = {"failed": "tried", "no_result": "tried", "not_permitted": "blocked", "not_attempted": "passed_over"}


def session_ghosts(runs: Iterable[dict[str, Any]], *, more: bool = False) -> dict[str, Any]:
    """The same question for imported sessions. What only the agent said is ``claimed`` and counted apart."""
    ghosts: list[dict[str, Any]] = []
    gaps, sessions = Counter(), 0
    for run in runs:
        sessions += 1
        for gap in run["gaps"]:
            gaps[gap["kind"]] += gap["count"]
        once: dict[tuple, dict[str, Any]] = {}      # a call that ends one decision often starts the next
        for decision in run["decisions"]:
            chosen = decision["facts"]["selected"]["options"]
            became = {option["name"]: option["result"] for option in decision["options"]}
            for option in decision["options"]:
                kind = _SESSION_KINDS.get(option["result"])
                if kind is None or option["name"] in chosen and option["result"] == "no_result":
                    continue
                winner = next((name for name in chosen if name != option["name"] and became.get(name) not in _SESSION_KINDS), None)
                key = (option["name"], option["known"], *option["evidence"])
                if key in once and winner is None:
                    continue
                left = option["name"] in decision["facts"]["replaced"]["options"]
                once[key] = {"decision_ref": decision["decision_ref"], "at": decision["decided_at"], "option": option["name"],
                               "kind": kind, "known": option["known"], "winner": winner,
                             "reason": (decision["reason"] or {}).get("category") if left else None}
        ghosts += once.values()
    ghosts.sort(key=lambda ghost: moment(ghost["at"]), reverse=True)
    return {"sessions": sessions, "more": more, "ghosts": ghosts[:MAX_OPTIONS], "ghosts_total": len(ghosts),
            "recorded": sum(ghost["known"] == "observed" for ghost in ghosts),
            "claimed": sum(ghost["known"] != "observed" for ghost in ghosts),
            "gaps": [{"kind": kind, "count": count} for kind, count in sorted(gaps.items())]}

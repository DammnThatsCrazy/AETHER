"""One agent decision in one shape, whichever source it came from.

``session_decision`` reads an imported session's run (``runs.read_run``). It is
pure and never fills a gap: seven facts are kept apart, and one never stands in
for another.

* What a session shows as available is always ``partial``: the file does not
  list every tool the agent could see.
* A tool the agent only says it considered is ``claimed``, never available.
* A different tool after a failure is the next attempt. Only the agent's own
  report makes it a replacement, and then it is a claim. A report does not say
  what the agent switched to, so ``replaced_by`` is given only when the next call
  is one of the tools that the report names.
* A stated reason is ``contradicted`` only when nothing recorded before the
  report, by any agent of the session, could be what it meant.

``tracked_decision`` maps the behavior engine's decision envelope into the same
shape and recomputes nothing the envelope decided. A run belongs to the option that
it names, and never to another.

``evidence`` lists event numbers of a session, or event ids of a tracked agent.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from intelligence.agent_behavior.contracts import ABSENT_BASES, OBSERVED
from intelligence.agent_choice.runs import MAIN, UNKNOWN, unclear

FACTS = ("available", "permitted", "recommended", "selected", "attempted", "replaced", "fulfilled")
FINGERPRINT_VERSION = 1
#: Facts, who asked, and whether the work held.
_EXPECTED = len(FACTS) + 2
#: Reasons a session file can check, as the state of a call.
_CHECKABLE = ("failed", "not_permitted")
#: Gaps in which any step may have been lost.
_LOST_STEPS = frozenset({"recorder_error", "events_not_exported", "permission_without_call", "gaps_at_that_time_not_kept"})
#: Where the main agent's work on a request breaks off. A helper's ends when the helper does.
_BREAKS = ("turn_finished", "session_ended", "request_received")
#: Why the agent above a tracked agent is not named, when there may be none.
_NOBODY_ABOVE = frozenset({"no delegation or spawn into this agent observed", "no lineage observed above this agent",
                           "action fact carries no agent reference"})
#: Gaps with no place in the run that still limit what any decision shows.
_ALWAYS_RELEVANT = frozenset({"built_in_tools_not_recorded", "acceptance_not_recorded", "reopening_not_recorded",
                              "recorder_error", "gaps_at_that_time_not_kept"})


def _fact(state: str, options: Optional[list[str]] = None, evidence: Optional[list[Any]] = None) -> dict[str, Any]:
    return {"state": state, "options": options or [], "evidence": sorted(set(evidence or ()))}


def _name(attempt: dict[str, Any]) -> str:
    programs = ", ".join(attempt["programs"])
    return attempt["tool"] + (f": {programs}" if programs else "")


def _nameless(call: dict[str, Any]) -> bool:
    """A private tool is recorded only as ``other``."""
    return call["tool"] == "other" or call["tool"].startswith("mcp__") and call["tool"].endswith("__other")


def _same(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether two calls used the same option. One that was not read, or recorded without its name, matches nothing."""
    return _name(one) == _name(other) and not any(unclear(call) or _nameless(call) for call in (one, other))


def _uses(attempt: dict[str, Any]) -> set[str]:
    return {attempt["tool"], *attempt["programs"]}


def _calls_before(run: dict[str, Any], lane: str, seq: int) -> list[dict[str, Any]]:
    """An agent's calls that started before an event, without the command that is reporting it."""
    calls = [a for a in run["attempts"] if a["lane"] == lane and a["start_seq"] < seq]
    if calls and _open_at(calls[-1], seq) and any(p.startswith("python") for p in calls[-1]["programs"]):
        calls.pop()
    return calls


def _open_at(attempt: dict[str, Any], seq: int) -> bool:
    return attempt["end_seq"] is None or attempt["end_seq"] > seq


def _steps_lost(run: dict[str, Any]) -> bool:
    return any(gap["kind"] in _LOST_STEPS for gap in run["gaps"])


def _verdict(run: dict[str, Any], lane: str, report: dict[str, Any]) -> tuple[str, list[int]]:
    """Whether the record bears out a stated reason, and the events that say so."""
    reason, seq = report["reason"], report["seq"]
    calls = _calls_before(run, lane, seq)
    if reason not in _CHECKABLE or lane == UNKNOWN or not calls:
        return "unproven", [seq]
    last = calls[-1]
    if last["state"] == reason and not _open_at(last, seq):
        return "supported", [last["start_seq"], last["end_seq"], seq]
    failed_tests = [m["seq"] for m in run["marks"] if m["kind"] == "test_result" and m["seq"] < seq
                    and m["call_ref"] and m["call_ref"] == last["call_ref"] and m["label"].endswith(" failed")]
    if reason == "failed" and failed_tests:
        return "supported", [last["start_seq"], *failed_tests, seq]
    # Something else may be what the agent meant, also in a helper's work: a step that did not simply finish,
    # a call that had not ended, or one that was not recorded.
    others = [a for a in run["attempts"] if a["lane"] != lane and a["start_seq"] < seq]
    before = [m for m in run["marks"] if m["seq"] < seq]
    if (_steps_lost(run) or any(_open_at(call, seq) for call in [*calls, *others])
            or any(m["state"] in _CHECKABLE or m["kind"].startswith("permission_") for m in before)
            or reason == "failed" and any(m["kind"] == "test_result" and not m["label"].endswith(" passed") for m in before)):
        return "unproven", [seq]
    return "contradicted", [last["start_seq"], last["end_seq"], seq]


def _asked_by(run: dict[str, Any], lane: str) -> list[dict[str, Any]]:
    # A request is recorded without who made it, and also when a helper reports back.
    chain = [{"kind": "person", "ref": None, "state": "unknown"}]
    if lane == UNKNOWN:
        return [*chain, {"kind": "agent", "ref": None, "state": "unknown"}]
    chain.append({"kind": "agent", "ref": run["agent_product"], "state": "known"})
    if lane != MAIN:
        label = next(item["label"] for item in run["lanes"] if item["lane"] == lane)
        chain.append({"kind": "child_agent", "ref": label, "state": "known"})
    return chain


def _breaks(run: dict[str, Any], lane: str) -> list[int]:
    kinds = _BREAKS if lane == MAIN else ("subagent_finished",)
    return [m["seq"] for m in run["marks"] if m["lane"] == lane and m["kind"] in kinds]


def _led_to(one: dict[str, Any], other: dict[str, Any], breaks: list[int]) -> bool:
    """Calls that ran at the same time, or for different requests, are not tries of one another."""
    return (one["end_seq"] is not None and one["end_seq"] < other["start_seq"]
            and not any(one["start_seq"] < seq < other["start_seq"] for seq in breaks))


def _path(calls: list[dict[str, Any]], first: Optional[dict[str, Any]], following: Optional[dict[str, Any]],
          breaks: list[int]) -> list[dict]:
    """What the agent tried, in order: the option before, every try of the first option, and what came next."""
    tried: list[dict[str, Any]] = []
    if first is not None:
        index = calls.index(first)
        begin = index
        while begin and _same(calls[begin - 1], first) and _led_to(calls[begin - 1], calls[begin], breaks):
            begin -= 1
        # The option before matters only when the agent then went back to it.
        if (begin and following is not None and _same(calls[begin - 1], following)
                and _led_to(calls[begin - 1], calls[begin], breaks)):
            begin -= 1
        tried = calls[begin:index + 1]
    if following is not None:
        tried = [*tried, following]
    return [{"option": _name(call), "state": call["state"], "seq": call["start_seq"],
             "repeat": n > 0 and _same(tried[n - 1], call)} for n, call in enumerate(tried)]


def _evidence_count(facts: dict[str, Any], asked_by: list[dict[str, Any]]) -> dict[str, int]:
    """How many of the nine things a full explanation needs were observed. A claim is not evidence."""
    return {"present": sum(fact["state"] == "observed" for fact in facts.values())
            + all(link["state"] == "known" for link in asked_by), "expected": _EXPECTED}


def fingerprint(decision: dict[str, Any]) -> dict[str, int]:
    """The shape of a decision. Names never enter it, and it is never computed for a person."""
    path = decision["path"]
    names = [step["option"] for step in path if not step["repeat"]]
    return {
        "version": FINGERPRINT_VERSION,
        "options": len(decision["options"]),
        "retries": sum(step["repeat"] for step in path),
        "switches": len(decision["facts"]["replaced"]["options"]),
        "reversals": sum(names[n] == names[n - 2] != names[n - 1] for n in range(2, len(names))),
    }


def _replaced(first: Optional[dict], following: Optional[dict], report: Optional[dict],
              same_work: list[dict[str, Any]]) -> dict[str, Any]:
    """``same_work``: this agent's calls before the report, since its work last broke off."""
    if following is None:
        return _fact("not_recorded")
    if first is None:       # it says that it switched, but not from what
        switched = report is not None and report["action"] == "switched"
        return _fact("claimed", [], [report["seq"], following["start_seq"]]) if switched else _fact("unknown")
    seqs = [first["start_seq"], following["start_seq"]]
    if report is None or report["action"] != "switched":
        return _fact("observed", [], seqs) if _same(first, following) else _fact("unknown")
    if _same(first, following):
        return _fact("unknown", [], [*seqs, report["seq"]])
    # A report that names only other tools does not say that this one was replaced.
    # Nor does one made after it had already used two of the tools it names: it may have switched to this one.
    # That doubt is gone when this one had just failed and the next call is another that it names.
    others = set(report["considered"]) - _uses(first)
    clear = first["state"] in _CHECKABLE and bool(_uses(following) & others)
    named = (not report["considered"] or bool(_uses(first) & set(report["considered"]))) and not (
        others and not clear and any(call is not first and (unclear(call) or _uses(call) & others) for call in same_work))
    return _fact("claimed", [_name(first)] if named else [], [*seqs, report["seq"]])


def _options(tried: list[dict[str, Any]], calls: list[dict[str, Any]], replaced: dict[str, Any],
             report: Optional[dict[str, Any]], *, all_known: bool) -> list[dict]:
    """What the agent used, then what it says it considered. ``all_known``: no step of this agent can be missing."""
    options: dict[str, dict[str, Any]] = {}
    for call in tried:
        name = _name(call)
        seen = options.setdefault(name, {"name": name, "known": "observed", "result": "", "evidence": []})
        seen["result"] = call["state"]                      # the latest try
        seen["evidence"] = [*seen["evidence"], call["start_seq"]]
    if report and tried and _uses(tried[-1]) & set(report["considered"]):
        for name in replaced["options"]:
            options[name]["replaced_by"] = _name(tried[-1])
    used = set().union(*(_uses(call) for call in tried))
    for name in report["considered"] if report else ():
        if name not in used:
            uses = [call["start_seq"] for call in calls if name in _uses(call)]
            before, after = [seq for seq in uses if seq < report["seq"]][-1:], [seq for seq in uses if seq > report["seq"]][:1]
            result = ("tried_earlier" if before else "tried_later" if after else
                      "not_attempted" if all_known and not any(unclear(call) or _nameless(call) for call in calls) else "unknown")
            options.setdefault(name, {"name": name, "known": "claimed", "evidence": sorted([*(before or after), report["seq"]]),
                                      "result": result})
    return list(options.values())


def session_decision(run: dict[str, Any], decision_ref: str) -> Optional[dict[str, Any]]:
    """One decision of an imported session, or None when this run does not hold it."""
    found = next((d for d in run["decisions"] if d["decision_ref"] == decision_ref), None)
    if found is None:
        return None
    lane, seq = found["lane"], found["seq"]
    report = next((r for r in run["reports"] if r["decision_ref"] == decision_ref), None)
    mark = next(m for m in run["marks"] if m["seq"] == seq)
    calls = [a for a in run["attempts"] if a["lane"] == lane]
    if mark["kind"] == "fork_reported":
        # Its last call belongs to this decision only when the agent says it considered that tool.
        first = next((a for a in _calls_before(run, lane, seq)[-1:] if _uses(a) & set(report["considered"])), None)
    else:
        first = next((a for a in calls if a["call_ref"] and a["call_ref"] == mark["call_ref"]), None)
    following = next((a for a in calls if a["start_seq"] == found["next_seq"]), None)
    if lane == UNKNOWN:
        first = following = None        # which agent decided is not known, so neither is what it tried
    tried = [call for call in (first, following) if call is not None]
    missing = "unknown" if lane == UNKNOWN else "not_recorded"

    def of(chosen: list[dict[str, Any]], state: str) -> dict[str, Any]:
        names = list(dict.fromkeys(_name(call) for call in chosen))
        return _fact(state, names, [call["start_seq"] for call in chosen]) if chosen else _fact(missing)

    work_began = max([at for at in _breaks(run, lane) if at < seq], default=0)
    same_work = [call for call in _calls_before(run, lane, report["seq"] if report else seq) if call["start_seq"] > work_began]
    ran = [call for call in tried if call["state"] in ("finished", "failed")]
    replaced = _replaced(first, following, report, same_work) if lane != UNKNOWN else _fact("unknown")
    facts = {
        "available": of(tried, "partial"),
        "permitted": of(ran, "partial"),
        "recommended": _fact("not_recorded"),
        "selected": of([following] if following else [], "observed"),
        "attempted": of(tried, "observed"),
        "replaced": replaced,
        "fulfilled": _fact("not_recorded"),
    }
    reason = None
    if report is not None:
        verdict, evidence = _verdict(run, lane, report)
        reason = {"category": report["reason"], "verdict": verdict, "evidence": sorted(set(evidence))}

    def made_by_next(kind: str) -> list[str]:
        ref = following["call_ref"] if following else None
        return [m["label"] for m in run["marks"] if m["kind"] == kind and ref and m["call_ref"] == ref]

    # The command that makes a report is not a use of anything.
    theirs = [] if lane == UNKNOWN else [
        *_calls_before(run, lane, report["seq"] if report else seq),
        *(a for a in calls if a["start_seq"] > (report["seq"] if report else seq))]
    begin = min([seq, *(call["start_seq"] for call in tried)])
    finish = max([seq, *(call["end_seq"] or call["start_seq"] for call in tried)])
    asked_by = _asked_by(run, lane)
    decision = {
        "decision_ref": decision_ref, "source": "session", "state": "available",
        "decided_at": mark["at"], "trigger": found["trigger"],
        "asked_by": asked_by,
        "facts": facts,
        "selection": None,                  # nor who made each choice
        "free_choice": "not_shown",         # the file does not list every tool the agent could see
        "options": _options(tried, theirs, replaced, report,
                            all_known=lane != UNKNOWN and not _steps_lost(run)),
        "path": _path(calls, first, following, _breaks(run, lane)),
        "reason": reason,
        "result": {
            "state": following["state"] if following else missing,
            "tests": made_by_next("test_result"),
            "pull_request": next(iter(made_by_next("pull_request")[-1:]), None),
            "held": "not_recorded",
            "later": [],
        },
        "permission": None,                 # a session file holds no grant to check against
        "grant": "not_recorded",
        "on_behalf_of": {"ref": None, "state": "unknown"}, "purpose": None,
        "gaps": [gap for gap in run["gaps"] if gap["kind"] in _ALWAYS_RELEVANT or (
            gap["from_seq"] is not None and gap["from_seq"] <= finish and (gap["to_seq"] or gap["from_seq"]) >= begin)],
        "evidence_count": _evidence_count(facts, asked_by),
    }
    return {**decision, "fingerprint": fingerprint(decision)}


# ── Tracked agents ───────────────────────────────────────────────────────────

def _seen(claim: Optional[dict[str, Any]]) -> bool:
    return bool(claim) and claim["basis"] not in ABSENT_BASES


def _tracked_chain(envelope: dict[str, Any], assignment: dict[str, Any], roles: dict[str, Any],
                   show_people: bool) -> list[dict[str, Any]]:
    """The person the work was for, then each agent from the top down to the one that decided."""
    state = {"bound": "known", "ambiguous": "ambiguous"}.get(assignment["state"], "unknown")
    if state != "unknown" and not show_people:
        state = "withheld"          # also for several people: how many there are says something about them
    chain = [{"kind": "person", "ref": assignment["person"]["value"] if state == "known" else None, "state": state}]
    above = (roles.get("instruction_source"), roles.get("initiating_actor"))
    if any(claim and not _seen(claim) and claim.get("reason") not in _NOBODY_ABOVE for claim in above):
        chain.append({"kind": "agent", "ref": None, "state": "unknown"})        # somebody, but not known who
    claims = (roles.get("initiating_actor"), roles.get("instruction_source"), envelope["decision_actor"])
    agents = list(dict.fromkeys(claim["value"] for claim in claims if _seen(claim)))
    if not _seen(envelope["decision_actor"]):
        return [*chain, {"kind": "agent", "ref": None, "state": "unknown"}]
    return chain + [{"kind": "child_agent" if n else "agent", "ref": ref, "state": "known"}
                    for n, ref in enumerate(agents, len(chain) - 1)]


def _tracked_runs(envelope: dict[str, Any], picks: list[str], named: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Each execution with the option it ran: the one it names, or the only one chosen. Otherwise None."""
    execution, listed = envelope["execution"], envelope["opportunity"]["available"]
    runs = []
    for item, ref in zip(execution["value"] or (), execution["evidence"]) if _seen(execution) else ():
        name = named[ref]
        option = name["object"] if name["object"] in listed or name["object"] in picks else name["candidate"]
        ended = item["type"].endswith(("_succeeded", "_settled", "_failed", "_aborted"))
        runs.append({"option": option or (picks[0] if len(picks) == 1 else None), "evidence": ref,
                     "state": str(item["status"] or "unknown") if ended else "unknown"})
    return runs


def _tracked_options(envelope: dict[str, Any], picks: list[str], results: dict[str, str]) -> list[dict[str, Any]]:
    blocked = envelope["opportunity"]["blocked"]
    options = []
    for item in envelope["candidates"]["candidates"]:
        name = item["candidate"]
        claims = [item[key] for key in ("considered", "rejected", "selected", "discovered_by") if item[key]]
        stopped = [*blocked.get(name, ()), *blocked.get("*", ())]
        if name in results:
            outcome = results[name]
        elif name in picks:
            outcome = "unknown"         # chosen, and nothing says that it ran
        elif stopped:
            outcome = "not_permitted"
        elif item["rejected"]:
            outcome = "passed_over"
        else:
            outcome = "not_chosen" if picks else "unknown"
        evidence = [ref for claim in claims for ref in claim["evidence"]] + stopped
        options.append({"name": name, "known": "observed", "result": outcome, "evidence": sorted(set(evidence))})
    for name in dict.fromkeys([*picks, *results]):
        if name not in [option["name"] for option in options]:
            options.append({"name": name, "known": "observed", "result": results.get(name, "unknown"),
                            "evidence": list(envelope["selected_action" if name in picks else "execution"]["evidence"])})
    return options


def _cleared(envelope: dict[str, Any], passed: list[str], named: dict[str, dict[str, Any]]) -> list[str]:
    """Options a recorded check allowed: by name, or all that nothing blocked when a check named no option."""
    listed = envelope["opportunity"]["available"]
    about = [named[ref]["object"] if named[ref]["object"] in listed else named[ref]["candidate"] for ref in passed]
    return [name for name in envelope["opportunity"]["permitted"] if None in about or name in about]


@dataclass(frozen=True)
class TrackedOptions:
    """``picks`` in the order they were chosen; ``results`` has the latest report of each option that ran."""

    pick: Optional[str]
    picks: list[str]
    chosen: list[tuple[int, str]]       # the place of each choice in the evidence, and its option
    runs: list[dict[str, Any]]
    results: dict[str, str]
    options: list[dict[str, Any]]
    switches: list[dict[str, Any]]


def tracked_options(detail: dict[str, Any]) -> TrackedOptions:
    """Every option of a tracked decision and what became of it. ``detail`` needs the envelope and ``decision_parts``."""
    envelope, named = detail["envelope"], detail["named_options"]
    selected, outcome = envelope["selected_action"], envelope["outcome"]
    selection = selected["value"] if _seen(selected) else None
    pick = (selection["candidate"] or selection["action"]) if selection else None
    order = {ref: n for n, ref in enumerate(envelope["evidence"])}
    chosen = sorted((order[item["selected"]["evidence"][0]], item["candidate"])
                    for item in envelope["candidates"]["candidates"] if item["selected"])
    picks = [name for _, name in chosen if name != pick] + ([pick] if pick else [])     # the last one chosen comes last
    runs = _tracked_runs(envelope, picks, named)
    ran = [run for run in runs if run["option"]]
    results = {run["option"]: run["state"] for run in ran}              # the latest report of each option
    # The outcome is of the decision. It is the chosen option's only when nothing else ran.
    # What people did later is not how the work ended.
    afterwards = {ref for item in detail["later"] for ref in item["evidence"]}
    if ran and len(ran) == len(runs) and set(results) == {pick} and _seen(outcome) and not afterwards & set(outcome["evidence"]):
        results[pick] = str(outcome["value"])
    switches = [item for item in detail["switches"]
                if item["from"] != item["to"] and {item["from"], item["to"]} <= set(envelope["opportunity"]["available"])]
    options = _tracked_options(envelope, picks, results)
    replaced_by = {item["from"]: item["to"] for item in switches}
    for item in options:
        if item["name"] in replaced_by:
            item["replaced_by"] = replaced_by[item["name"]]
    return TrackedOptions(pick, picks, chosen, runs, results, options, switches)


def tracked_decision(detail: dict[str, Any], *, show_people: bool) -> dict[str, Any]:
    """A tracked agent's decision, from ``agent_behavior.read_models.decision_detail``.

    An id used by several runs, or a read that was cut short, explains nothing.
    Without ``show_people`` the person is withheld before anything is counted."""
    envelope = detail["envelope"]
    if envelope is None:
        return {"decision_ref": detail["decision_id"], "source": "tracked_agent", "state": detail["state"],
                "reason": detail.get("reason"), "candidates": detail.get("candidates", [])}
    opportunity, selected = envelope["opportunity"], envelope["selected_action"]
    named, later = detail["named_options"], detail["later"]
    seen_options = tracked_options(detail)
    pick, picks, runs, results = seen_options.pick, seen_options.picks, seen_options.runs, seen_options.results
    options, switches, chosen = seen_options.options, seen_options.switches, seen_options.chosen
    picked = [pick] if pick else []
    ran = [run for run in runs if run["option"]]
    result = results.get(pick, "unknown") if pick else "unknown"

    selection = detail["selection"]
    # The envelope's "permitted" is what nothing blocked. Without a recorded check that is not a permission.
    recorded = [item for item in envelope["constraints"] if item["basis"] == OBSERVED]
    checks = [ref for item in recorded for ref in item["evidence"]]
    cleared = _cleared(envelope, [ref for item in recorded if item["status"] == "satisfied" for ref in item["evidence"]], named)
    seen = [ref for item in envelope["candidates"]["candidates"] for key in ("considered", "discovered_by")
            if item[key] for ref in item[key]["evidence"]]
    advice = [ref for factor in detail["attribution"]["factors"] if factor["factor"] == "recommendation"
              for ref in factor["evidence"]]
    facts = {
        "available": _fact({"complete": "observed", "partial": "partial"}.get(opportunity["completeness"], "unknown"),
                           list(opportunity["available"]), seen),
        "permitted": _fact("partial", cleared, checks) if checks else _fact("unknown"),
        "recommended": _fact("claimed", picked, advice) if advice else _fact("not_recorded"),
        "selected": _fact("observed", picks, [*selected["evidence"], *(envelope["evidence"][n] for n, _ in chosen)])
                    if _seen(selected) else _fact("unknown"),
        "attempted": _fact("observed", list(results), [run["evidence"] for run in ran]) if ran
                     else _fact("unknown", [], [run["evidence"] for run in runs]),
        "replaced": _fact("claimed", list(dict.fromkeys(item["from"] for item in switches)),
                          [item["evidence"] for item in switches]) if switches else _fact("not_recorded"),
        # An execution that succeeded does not say that what was asked for was delivered. Somebody else's check of it does.
        "fulfilled": _fact("observed", list(selection["fulfilled"]), [ref for refs in selection["fulfilled"].values() for ref in refs])
                     if selection["fulfilled"] else _fact("unknown"),
    }
    asked_by = _tracked_chain(envelope, detail["assignment"], detail["responsibility"] or {}, show_people)
    represented = detail["assignment"]["represented"]
    decision = {
        "decision_ref": envelope["decision_id"], "source": "tracked_agent", "state": "available",
        "decided_at": envelope["opened_at"], "trigger": envelope["disposition"]["disposition"],
        "asked_by": asked_by,
        "facts": facts,
        "selection": {key: value for key, value in selection.items() if key != "fulfilled"},
        "free_choice": "shown" if selection["excluded"] is None and selection["first"] else "possible" if len(cleared) > 1 and opportunity["preference_inference"] == "allowed" else "not_shown",
        "options": options,
        "path": [{"option": name, "state": state, "seq": None, "repeat": False} for name, state in results.items()],
        "reason": detail["stated_reason"],
        "result": {"state": result, "tests": [], "pull_request": None, "later": later,
                   "held": "reopened" if any(item["outcome"] == "reopened" for item in later) else "not_recorded"},
        "permission": detail["permission"],
        "grant": detail["assignment"]["grant"]["state"],
        # Withheld whether or not the grant says anything: that it does is itself about the person.
        "on_behalf_of": {"ref": represented["value"], "state": "known" if represented["value"] else "unknown"}
                        if show_people else {"ref": None, "state": "withheld"},
        "purpose": detail["assignment"]["purpose"]["value"] if show_people else None,
        "gaps": [{"kind": f"{name}_not_recorded", "count": 1, "from_seq": None, "to_seq": None}
                 for name in [*envelope["missing"], *(["executed_option"] if len(ran) < len(runs) else [])]],
        "evidence_count": _evidence_count(facts, asked_by),
    }
    return {**decision, "fingerprint": fingerprint(decision)}

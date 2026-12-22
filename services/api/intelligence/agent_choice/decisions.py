"""One agent decision in one shape, whichever source it came from.

``session_decision`` reads an imported session's run (``runs.read_run``). It is
pure and never fills a gap: seven facts are kept apart, and one never stands in
for another.

* What a session shows as available is always ``partial``: the file does not
  list every tool the agent could see.
* A tool the agent only says it considered is ``claimed``, never available.
* A different tool after a failure is the next attempt. Only the agent's own
  report makes it a replacement, and then it is a claim.
* A stated reason is ``contradicted`` only when nothing in that agent's run
  before the report could be what it meant.

``tracked_decision`` maps the behavior engine's decision envelope into the same
shape and recomputes nothing the envelope decided.

``evidence`` lists event numbers of a session, or event ids of a tracked agent.
"""
from __future__ import annotations

from typing import Any, Optional

from intelligence.agent_behavior.contracts import ABSENT_BASES, OBSERVED
from intelligence.agent_choice.runs import MAIN, UNKNOWN

FACTS = ("available", "permitted", "recommended", "selected", "attempted", "replaced", "fulfilled")
FINGERPRINT_VERSION = 1
#: Facts, who asked, and whether the work held.
_EXPECTED = len(FACTS) + 2
#: Reasons a session file can check, as the state of a call.
_CHECKABLE = ("failed", "not_permitted")
#: Gaps with no place in the run that still limit what any decision shows.
_ALWAYS_RELEVANT = frozenset({"built_in_tools_not_recorded", "acceptance_not_recorded", "reopening_not_recorded",
                              "recorder_error", "gaps_at_that_time_not_kept"})


def _fact(state: str, options: Optional[list[str]] = None, evidence: Optional[list[Any]] = None) -> dict[str, Any]:
    return {"state": state, "options": options or [], "evidence": sorted(set(evidence or ()))}


def _name(attempt: dict[str, Any]) -> str:
    programs = ", ".join(attempt["programs"])
    return attempt["tool"] + (f": {programs}" if programs else "")


def _same(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether two calls used the same option. A command whose program was not read matches nothing."""
    return _name(one) == _name(other) and (one["tool"] != "Bash" or bool(one["programs"]))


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
    # Another call may be what the agent meant: one that did not simply finish, or whose end is not recorded.
    if any(_open_at(call, seq) or call["state"] != "finished" for call in calls):
        return "unproven", [seq]
    if reason == "failed" and any(m["kind"] == "test_result" and m["seq"] < seq and m["lane"] in (lane, UNKNOWN)
                                  and not m["label"].endswith(" passed") for m in run["marks"]):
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


def _ended_before(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Calls that ran at the same time are not tries of one another."""
    return one["end_seq"] is not None and one["end_seq"] < other["start_seq"]


def _path(calls: list[dict[str, Any]], first: Optional[dict[str, Any]], following: Optional[dict[str, Any]]) -> list[dict]:
    """What the agent tried, in order: the option before, every try of the first option, and what came next."""
    tried: list[dict[str, Any]] = []
    if first is not None:
        index = calls.index(first)
        begin = index
        while begin and _same(calls[begin - 1], first) and _ended_before(calls[begin - 1], calls[begin]):
            begin -= 1
        # The option before matters only when the agent then went back to it.
        if (begin and following is not None and _same(calls[begin - 1], following)
                and _ended_before(calls[begin - 1], calls[begin])):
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


def _replaced(first: Optional[dict], following: Optional[dict], report: Optional[dict]) -> dict[str, Any]:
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
    named = not report["considered"] or bool(_uses(first) & set(report["considered"]))
    return _fact("claimed", [_name(first)] if named else [], [*seqs, report["seq"]])


def _options(tried: list[dict[str, Any]], earlier: list[dict[str, Any]], replaced: dict[str, Any],
             report: Optional[dict[str, Any]]) -> list[dict]:
    options: dict[str, dict[str, Any]] = {}
    for call in tried:
        name = _name(call)
        seen = options.setdefault(name, {"name": name, "known": "observed", "result": "", "evidence": []})
        seen["result"] = call["state"]                      # the latest try
        seen["evidence"] = [*seen["evidence"], call["start_seq"]]
    for name in replaced["options"]:
        options[name]["replaced_by"] = _name(tried[-1])
    used = set().union(*(_uses(call) for call in tried))
    for name in report["considered"] if report else ():
        if name not in used:
            before = [call["start_seq"] for call in earlier if name in _uses(call)][-1:]
            options.setdefault(name, {"name": name, "known": "claimed", "evidence": [*before, report["seq"]],
                                      "result": "tried_earlier" if before else "not_attempted"})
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

    ran = [call for call in tried if call["state"] in ("finished", "failed")]
    replaced = _replaced(first, following, report) if lane != UNKNOWN else _fact("unknown")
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

    begin = min([seq, *(call["start_seq"] for call in tried)])
    finish = max([seq, *(call["end_seq"] or call["start_seq"] for call in tried)])
    asked_by = _asked_by(run, lane)
    decision = {
        "decision_ref": decision_ref, "source": "session", "state": "available",
        "decided_at": mark["at"], "trigger": found["trigger"],
        "asked_by": asked_by,
        "facts": facts,
        "free_choice": "not_shown",         # the file does not list every tool the agent could see
        "options": _options(tried, _calls_before(run, lane, seq), replaced, report),
        "path": _path(calls, first, following),
        "reason": reason,
        "result": {
            "state": following["state"] if following else missing,
            "tests": made_by_next("test_result"),
            "pull_request": next(iter(made_by_next("pull_request")[-1:]), None),
            "held": "not_recorded",
        },
        "gaps": [gap for gap in run["gaps"] if gap["kind"] in _ALWAYS_RELEVANT or (
            gap["from_seq"] is not None and gap["from_seq"] <= finish and (gap["to_seq"] or gap["from_seq"]) >= begin)],
        "evidence_count": _evidence_count(facts, asked_by),
    }
    return {**decision, "fingerprint": fingerprint(decision)}


# ── Tracked agents ───────────────────────────────────────────────────────────

def _seen(claim: Optional[dict[str, Any]]) -> bool:
    return bool(claim) and claim["basis"] not in ABSENT_BASES


def _tracked_chain(envelope: dict[str, Any], roles: dict[str, Any], show_people: bool) -> list[dict[str, Any]]:
    """The person the work was for, then each agent from the top down to the one that decided."""
    person = roles.get("beneficiary_actor")
    if not _seen(person):
        chain = [{"kind": "person", "ref": None, "state": "unknown"}]
    elif show_people:
        chain = [{"kind": "person", "ref": person["value"], "state": "known"}]
    else:
        chain = [{"kind": "person", "ref": None, "state": "withheld"}]
    claims = (roles.get("initiating_actor"), roles.get("instruction_source"), envelope["decision_actor"])
    agents = list(dict.fromkeys(claim["value"] for claim in claims if _seen(claim)))
    if not _seen(envelope["decision_actor"]):
        return [*chain, {"kind": "agent", "ref": None, "state": "unknown"}]
    return chain + [{"kind": "child_agent" if n else "agent", "ref": ref, "state": "known"} for n, ref in enumerate(agents)]


def _tracked_options(envelope: dict[str, Any], pick: Optional[str], result: str) -> list[dict[str, Any]]:
    blocked = envelope["opportunity"]["blocked"]
    options = []
    for item in envelope["candidates"]["candidates"]:
        name = item["candidate"]
        claims = [item[key] for key in ("considered", "rejected", "selected", "discovered_by") if item[key]]
        stopped = [*blocked.get(name, ()), *blocked.get("*", ())]
        if name == pick:
            outcome = result
        elif stopped:
            outcome = "not_permitted"
        elif item["rejected"]:
            outcome = "passed_over"
        else:
            outcome = "not_chosen" if pick else "unknown"
        evidence = [ref for claim in claims for ref in claim["evidence"]] + stopped
        options.append({"name": name, "known": "observed", "result": outcome, "evidence": sorted(set(evidence))})
    if pick and pick not in [option["name"] for option in options]:
        options.append({"name": pick, "known": "observed", "result": result,
                        "evidence": list(envelope["selected_action"]["evidence"])})
    return options


def _cleared(envelope: dict[str, Any], passed: list[dict[str, Any]]) -> list[str]:
    """Options a recorded check allowed: by name, or all that nothing blocked when the check named no option."""
    named = {check["applies_to"] for check in passed}
    everything = bool(named - set(envelope["opportunity"]["available"]))
    return [name for name in envelope["opportunity"]["permitted"] if everything or name in named]


def tracked_decision(detail: dict[str, Any], *, show_people: bool) -> dict[str, Any]:
    """A tracked agent's decision, from ``agent_behavior.read_models.decision_detail``.

    An id used by several runs, or a read that was cut short, explains nothing.
    Without ``show_people`` the person is withheld before anything is counted."""
    envelope = detail["envelope"]
    if envelope is None:
        return {"decision_ref": detail["decision_id"], "source": "tracked_agent", "state": detail["state"],
                "reason": detail.get("reason"), "candidates": detail.get("candidates", [])}
    opportunity, selected, execution, outcome = (
        envelope[key] for key in ("opportunity", "selected_action", "execution", "outcome"))
    selection = selected["value"] if _seen(selected) else None
    pick = (selection["candidate"] or selection["action"]) if selection else None
    picked = [pick] if pick else []
    result = str(outcome["value"]) if _seen(outcome) else "unknown"

    # The envelope's "permitted" is what nothing blocked. Without a recorded check that is not a permission.
    recorded = [item for item in envelope["constraints"] if item["basis"] == OBSERVED]
    checks = [ref for item in recorded for ref in item["evidence"]]
    cleared = _cleared(envelope, [item for item in recorded if item["status"] == "satisfied"])
    seen = [ref for item in envelope["candidates"]["candidates"] for key in ("considered", "discovered_by")
            if item[key] for ref in item[key]["evidence"]]
    advice = [ref for factor in detail["attribution"]["factors"] if factor["factor"] == "recommendation"
              for ref in factor["evidence"]]
    facts = {
        "available": _fact({"complete": "observed", "partial": "partial"}.get(opportunity["completeness"], "unknown"),
                           list(opportunity["available"]), seen),
        "permitted": _fact("partial", cleared, checks) if checks else _fact("unknown"),
        "recommended": _fact("claimed", picked, advice) if advice else _fact("not_recorded"),
        "selected": _fact("observed", picked, list(selected["evidence"])) if selection else _fact("unknown"),
        "attempted": _fact("observed", picked, list(execution["evidence"])) if _seen(execution) else _fact("unknown"),
        "replaced": _fact("not_recorded"),
        # An execution that succeeded does not say that what was asked for was delivered.
        "fulfilled": _fact("unknown"),
    }
    asked_by = _tracked_chain(envelope, detail["responsibility"] or {}, show_people)
    decision = {
        "decision_ref": envelope["decision_id"], "source": "tracked_agent", "state": "available",
        "decided_at": envelope["opened_at"], "trigger": envelope["disposition"]["disposition"],
        "asked_by": asked_by,
        "facts": facts,
        "free_choice": "possible" if len(cleared) > 1 and opportunity["preference_inference"] == "allowed" else "not_shown",
        "options": _tracked_options(envelope, pick, result),
        "path": [{"option": pick, "state": result, "seq": None, "repeat": False}] if pick and _seen(execution) else [],
        "reason": None,
        "result": {"state": result, "tests": [], "pull_request": None, "held": "not_recorded"},
        "gaps": [{"kind": f"{name}_not_recorded", "count": 1, "from_seq": None, "to_seq": None}
                 for name in envelope["missing"]],
        "evidence_count": _evidence_count(facts, asked_by),
    }
    return {**decision, "fingerprint": fingerprint(decision)}

#!/usr/bin/env python3
"""Print agent decisions as pairs: what Choice 360 says, and the raw events it read.

    python scripts/agent_sessions/trust_check.py session.json [more.json ...]
        [--count 30] [--seen earlier-answer.md] [--examples made-up.json ...]

A person compares the two halves of each pair. One wrong claim fails the check.
The kinds most likely to be wrong come first. ``--seen`` takes any text that names
decisions already checked, such as an earlier answer. ``--examples`` adds made-up
sessions, labelled, for kinds that the real ones do not hold.

Each pair holds every statement that the page makes about a decision. Decisions of
tracked agents are not covered: they have no session file to compare with.

It reads the files with the same code as Aether. It stores and sends nothing.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "api"))

from actions.agent_sessions.contract import RecordRefused, parse_record  # noqa: E402
from intelligence.agent_choice.decisions import FACTS, session_decision  # noqa: E402
from intelligence.agent_choice.runs import read_run  # noqa: E402

MOST_EVENTS = 40        # raw events shown for one decision
_REF = re.compile(r"\b[0-9a-f]{32}-\d+\b")

_FACTS = {"available": "Available", "permitted": "Allowed", "recommended": "Recommended", "selected": "Chosen",
          "attempted": "Tried", "replaced": "Replaced", "fulfilled": "Request fulfilled"}
_KNOWN = {"observed": "recorded", "partial": "partly recorded", "claimed": "claimed by the agent",
          "unknown": "unknown", "not_recorded": "not recorded"}
_TRIGGERS = {"switched": "The agent said that it switched", "gave_up": "The agent said that it gave up",
             "failed": "A tool call failed", "not_permitted": "A tool call was not permitted"}
_VERDICTS = {"supported": "The record supports this.", "contradicted": "The record contradicts this.",
             "unproven": "Unproven: the record does not show whether this is true."}


_RESULTS = {"no_result": "no result recorded", "not_attempted": "not tried", "unknown": "unknown whether it was tried"}
_GAPS = {
    "built_in_tools_not_recorded": "which built-in tools were available",
    "acceptance_not_recorded": "whether anyone accepted the work",
    "reopening_not_recorded": "whether the work was reopened",
}


def _words(value: str) -> str:
    return value.replace("_", " ")


def _kinds(decision: dict[str, Any], events: list[dict[str, Any]]) -> list[str]:
    """The hard kinds a decision belongs to, hardest first. An easy one has none."""
    reason, asked_by = decision["reason"], decision["asked_by"]
    path = [step["seq"] for step in decision["path"]]
    states = {step["state"] for step in decision["path"]}
    kinds = {
        "contradicted reason": reason is not None and reason["verdict"] == "contradicted",
        "claimed switch": decision["facts"]["replaced"]["state"] == "claimed",
        "refused": decision["trigger"] == "not_permitted" or "not_permitted" in states,
        "helper": asked_by[-1]["kind"] == "child_agent" or asked_by[-1]["state"] != "known",
        "cut off": "no_result" in states or not decision["facts"]["selected"]["options"],
        "other agents at the same time": bool(path) and len({event.get("agent_ref") for event in events[path[0]:path[-1]]
                                                             if event["kind"].startswith("tool_")}) > 1,
        "used again": decision["fingerprint"]["retries"] > 0,
    }
    return [kind for kind, holds in kinds.items() if holds]


def _read(path: Path) -> Iterator[dict[str, Any]]:
    record = parse_record(path.read_bytes(), now=datetime.now(timezone.utc)).as_dict()
    row = {"session_ref": record["session_ref"], "record": record,
           "arrivals": [{"at": record["last_event_at"], "events": len(record["events"])}]}
    run = read_run(row)
    for found in run["decisions"]:
        decision = session_decision(run, found["decision_ref"])
        assert decision is not None
        yield {"decision": decision, "kinds": _kinds(decision, record["events"]), "events": record["events"], "seq": found["seq"]}


def _hardest_first(pairs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One of each hard kind in turn, then the next of each, so that no kind fills the list. Easy ones follow."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for pair in pairs:
        groups.setdefault(pair["kinds"][0] if pair["kinds"] else "", []).append(pair)
    rank = ["contradicted reason", "claimed switch", "refused", "helper", "cut off", "other agents at the same time", "used again"]
    ordered = []
    hard = [groups[kind] for kind in rank if kind in groups]
    while any(hard):
        ordered += [group.pop(0) for group in hard if group]
    return ordered + groups.get("", [])


def _says(decision: dict[str, Any]) -> list[str]:
    who = []
    for link in decision["asked_by"]:
        name = link["ref"] if link["state"] == "known" else "not recorded"
        who.append(f"{_words(link['kind'])}: {name}")
    lines = [_TRIGGERS.get(decision["trigger"], _words(decision["trigger"])) + ".", "Asked by: " + " → ".join(who)]
    for name in FACTS:
        fact = decision["facts"][name]
        options = "; ".join(fact["options"])
        if name == "replaced" and not options and fact["state"] == "observed":
            options = "nothing, the next call used the same option"
        elif name == "replaced" and not options and fact["state"] == "claimed":
            options = "it did not say which"
        elif name == "selected" and options:
            lines.append(f"Chosen: {options} (recorded as its next call)")
            continue
        lines.append(f"{_FACTS[name]}: " + (f"{options} ({_KNOWN[fact['state']]})" if options else _KNOWN[fact["state"]]))
    for option in decision["options"]:
        if "replaced_by" in option:
            lines.append(f"{option['name']} was replaced by {option['replaced_by']} (claimed by the agent)")
    if decision["facts"]["replaced"]["options"] and not any("replaced_by" in option for option in decision["options"]):
        lines.append("The agent did not say what it switched to")
    steps = [f"{step['option']} {_words(step['state'])} (event {step['seq']})" for step in decision["path"]]
    lines.append("In order: " + ("; then ".join(steps) or "nothing recorded"))
    repeats = [str(step["seq"]) for step in decision["path"] if step["repeat"]]
    if repeats:
        lines.append("Used the same option as the call before it: event " + ", ".join(repeats))
    considered = [o for o in decision["options"] if o["known"] == "claimed"]
    if considered:
        lines.append("The agent says it also considered: "
                     + ", ".join(f"{o['name']} ({_RESULTS.get(o['result'], _words(o['result']))})" for o in considered))
    reason, result = decision["reason"], decision["result"]
    lines.append(f"The agent said: {_words(reason['category'])}. {_VERDICTS[reason['verdict']]}" if reason
                 else "The agent gave no reason.")
    lines.append("Result: " + ", ".join(filter(None, [_words(result["state"]), *result["tests"], result["pull_request"]])))
    shape, count = decision["fingerprint"], decision["evidence_count"]
    lines.append("The record does not show that the agent had a free choice" if decision["free_choice"] == "not_shown"
                 else "The agent may have had a choice")
    lines.append(f"Shape: {shape['options']} options, {shape['retries']} repeats, {shape['switches']} switches, "
                 f"{shape['reversals']} returns. {count['present']} of {count['expected']} things observed")
    missing = [_GAPS.get(gap["kind"], _words(gap["kind"]) + (f" ({gap['count']})" if gap["count"] > 1 else ""))
               for gap in decision["gaps"]]
    lines.append("Not recorded: " + "; ".join([*dict.fromkeys(missing), "whether the result held later"]))
    return lines


def _raw(pair: dict[str, Any]) -> list[str]:
    """Every event from the first that the decision used to the one after the last."""
    decision, events = pair["decision"], pair["events"]
    used = {pair["seq"], *(step["seq"] for step in decision["path"]),
            *(ref for fact in decision["facts"].values() for ref in fact["evidence"]),
            *(ref for option in decision["options"] for ref in option["evidence"]),
            *((decision["reason"] or {}).get("evidence") or ())}
    calls = {events[seq - 1].get("call_ref") for seq in used} - {None}
    used |= {event["seq"] for event in events if event.get("call_ref") in calls}
    stretch = events[max(min(used) - 2, 0):max(used) + 1]
    shown = stretch
    if len(stretch) > MOST_EVENTS:
        # The ones the decision used, and the ones around them, up to the limit.
        near = {seq + step for seq in used for step in (-1, 0, 1)}
        chosen = [event for event in stretch if event["seq"] in near]
        shown = chosen if len(chosen) <= MOST_EVENTS else [*chosen[:MOST_EVENTS // 2], *chosen[-MOST_EVENTS // 2:]]
    lines, before = [], shown[0]["seq"] - 1
    for event in shown:
        if event["seq"] != before + 1:
            lines.append(f"      ... {event['seq'] - before - 1} events not shown here")
        before = event["seq"]
        fields = " ".join(f"{key}={','.join(value) if isinstance(value, list) else str(value)[:8 if key.endswith('_ref') else 80]}"
                          for key, value in event.items() if key not in ("seq", "at", "kind", "model", "duration_ms"))
        lines.append(f"{'*' if event['seq'] in used else ' '} {event['seq']:>5} {event['at'][11:19]} {event['kind']} {fields}")
    return lines


def _plural(count: int, what: str) -> str:
    return f"{count} {what}{'' if count == 1 else 's'}"


def render(pairs: list[dict[str, Any]], examples: list[dict[str, Any]], count: int) -> str:
    chosen = _hardest_first(pairs)[:count]
    added = _hardest_first(examples)[:count - len(chosen)]
    out = ["# Does Choice 360 say what the record shows?", "",
           "Compare the two halves of each decision. One wrong claim fails the check. "
           "`*` marks an event that the decision used.", ""]
    if len(chosen) < count:
        kind = "real decision" if examples else "decision"
        out.append(f"Only {_plural(len(chosen), kind)} to check, not {count}."
                   + (f" {_plural(len(added), 'made-up example')} follow{'s' if len(added) == 1 else ''}." if added else ""))
        out.append("")
    for number, (pair, made_up) in enumerate([*((p, False) for p in chosen), *((p, True) for p in added)], 1):
        label = ", ".join(pair["kinds"]) or "plain"
        out += [f"## {number}. {'Made-up example: ' if made_up else ''}{label}", "",
                f"Decision `{pair['decision']['decision_ref']}`", "", "**What Choice 360 says**", "",
                *(f"- {line}" for line in _says(pair["decision"])), "",
                "**The raw events**", "", "```", *_raw(pair), "```", ""]
    return "\n".join(out)


def main(arguments: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("files", nargs="+", type=Path, help="session files that the recorder exported")
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--seen", type=Path, help="text that names decisions already checked")
    parser.add_argument("--examples", nargs="+", type=Path, default=[], help="made-up session files")
    options = parser.parse_args(arguments)
    seen = set(_REF.findall(options.seen.read_text(encoding="utf-8"))) if options.seen else set()

    def unseen(paths: list[Path]) -> list[dict[str, Any]]:
        found = []
        for path in paths:
            try:
                found += [pair for pair in _read(path) if pair["decision"]["decision_ref"] not in seen]
            except (OSError, RecordRefused) as error:
                raise SystemExit(f"{path}: {getattr(error, 'code', None) or error}") from None
        return found

    try:
        print(render(unseen(options.files), unseen(options.examples), options.count))
    except SystemExit as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

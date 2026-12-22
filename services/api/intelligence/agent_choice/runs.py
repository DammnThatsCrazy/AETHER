"""One imported session as a run: its steps in file order, and every part that is missing.

``read_run`` is pure. It takes a stored row (``actions/agent_sessions/store.py``)
and returns marks, attempts, decisions and gaps. File order is the order of
events, even where the recording computer's clock moved back.

* A lane is one agent: ``main``, then each helper in order of appearance. Helpers
  of which only the end was recorded share one lane, and so do steps that do not
  say which agent took them.
* A decision is a reported switch or giving up, a failed call or a refusal, with
  the next call *the same agent* made. Its reference is the position of the event
  that opened it, so a longer file of the same session never changes it.
* An agent answers a failure only while it is still at work on it. ``no_next``
  says why a decision has no next step: the agent ``stopped``, or a
  ``new_request`` came in, which is what its next step answers.
* A report keeps the agent's reason and the tools it says it considered.
* What only the agent said is ``claimed``; everything else is ``observed``.
* A refusal is ``not_permitted``. The file cannot say who or what refused.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

MAIN = "main"
UNKNOWN = "unknown"       # steps that do not say which agent took them
UNSEEN = "unseen"         # helpers of which only the end was recorded
#: Recorded after the session ends, so a session file can never hold them.
_NEVER_RECORDED = ("acceptance_not_recorded", "reopening_not_recorded")
#: Hooks that run at the same time can be written slightly out of step.
_CLOCK_TOLERANCE = timedelta(seconds=1)
#: Seen in what a command did. Any agent could have run the command.
_FROM_A_COMMAND = ("test_result", "pull_request", "fork_reported")
_ENDINGS = {"tool_finished": "finished", "tool_failed": "failed", "permission_denied": "not_permitted"}


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _gap(kind: str, count: int = 1, start: Optional[int] = None, end: Optional[int] = None) -> dict[str, Any]:
    return {"kind": kind, "count": count, "from_seq": start, "to_seq": end}


def unclear(call: dict[str, Any]) -> bool:
    """A command whose programs were not all read: it may have run anything."""
    return call["tool"] == "Bash" and (call["unread"] or not call["programs"])


def _label(event: dict[str, Any]) -> str:
    """The recorded words of an event. Empty where its kind says everything."""
    kind = event["kind"]
    if kind == "fork_reported":
        considered = ", ".join(event["considered"])
        return f"{event['action']}, {event['reason']}" + (f"; considered {considered}" if considered else "")
    if kind == "test_result":
        return f"{event['program']} {event['result']}"
    if kind == "pull_request":
        return f"#{event['number']} {event['action']}" if event.get("number") else event["action"]
    if kind.startswith("subagent_"):
        return event["agent_type"]
    programs = ", ".join(event.get("programs") or ())
    return event.get("tool", "") + (f": {programs}" if programs else "")


class _Reader:
    """One pass over the events, keeping what each lane is doing."""

    def __init__(self, session_ref: str) -> None:
        self.session_ref = session_ref
        self.lanes: dict[str, str] = {}
        self.marks: list[dict[str, Any]] = []
        self.attempts: list[dict[str, Any]] = []
        self.decisions: list[dict[str, Any]] = []
        self.reports: list[dict[str, Any]] = []
        self.gaps: list[dict[str, Any]] = []
        self.unseen_helpers = 0
        self._helpers = 0
        self._open: dict[str, tuple[dict, dict]] = {}       # call -> its attempt and starting mark
        self._refused: set[str] = set()                     # calls that already opened a decision
        self._waiting: dict[str, list[dict]] = {}           # lane -> decisions with no next step yet
        self._answered: dict[str, list[dict]] = {}          # lane -> decisions its latest call answered
        self._stopped: dict[str, tuple[int, str]] = {}      # lane -> where its work last broke off, and why
        self._idle: set[str] = set()                        # lanes that stopped and made no call since

    def read(self, event: dict[str, Any]) -> None:
        kind, seq = event["kind"], event["seq"]
        reporter = self._reporting_call() if kind == "fork_reported" else None
        lane = self._lane_of(event, reporter)
        mark = {
            "seq": seq, "at": event["at"], "lane": lane, "kind": kind,
            "basis": "claimed" if kind == "fork_reported" else "observed",
            "call_ref": event.get("call_ref"), "label": _label(event), "end_seq": None, "state": None,
        }
        self.marks.append(mark)
        if kind == "tool_started":
            self._start(event, mark)
        elif kind in _ENDINGS:
            self._end(event, mark)
        elif kind == "fork_reported":
            decision = self._report(event, lane, certain=reporter is not None or set(self.lanes) <= {MAIN})
            self.reports.append({"seq": seq, "decision_ref": decision["decision_ref"], "action": event["action"],
                                 "reason": event["reason"], "considered": list(event["considered"])})
        elif kind in ("turn_finished", "session_ended"):
            self._stop(MAIN, seq, "stopped")
        elif kind == "request_received":
            self._stop(MAIN, seq, "new_request")        # an interrupted turn records no end
            self._idle.discard(MAIN)
        elif kind == "subagent_finished":
            self._stop(lane, seq, "stopped")
        if kind.startswith("permission_") and mark["call_ref"] is None:
            self.gaps.append(_gap("permission_without_call", 1, seq, seq))

    # ── Lanes ────────────────────────────────────────────────────────────────

    def _lane_of(self, event: dict[str, Any], reporter: Optional[dict]) -> str:
        opened = self._open.get(event.get("call_ref") or "")
        lane = event.get("agent_ref") or (opened[0]["lane"] if opened else None) or (
            reporter["lane"] if reporter else None) or self._unnamed_lane(event)
        if event["kind"] == "subagent_finished" and lane not in self.lanes:
            lane = UNSEEN
            self.unseen_helpers += 1
        if lane not in self.lanes:
            if lane == MAIN:
                self.lanes[lane] = "Main agent"
            elif lane == UNSEEN:
                self.lanes[lane] = "Helpers with no recorded start"
            elif lane == UNKNOWN:
                self.lanes[lane] = "Agent not known"
            else:
                self._helpers += 1
                self.lanes[lane] = f"Helper {self._helpers}"
        named = event.get("agent_type")
        if event["kind"] == "subagent_started" and named not in (None, "custom") and event.get("agent_ref"):
            self.lanes[lane] = f"{self.lanes[lane].partition(' (')[0]} ({named})"
        return lane

    def _unnamed_lane(self, event: dict[str, Any]) -> str:
        """The lane of an event that names neither its agent nor its call."""
        kind = event["kind"]
        if set(self.lanes) <= {MAIN} or kind not in _FROM_A_COMMAND:
            return MAIN
        if kind == "fork_reported":
            return UNKNOWN
        # The recorder writes these with the end of their command, at the same moment.
        for mark in reversed(self.marks):
            if mark["at"] != event["at"]:
                break
            if mark["kind"] in _ENDINGS:
                return mark["lane"]
            if mark["kind"] not in _FROM_A_COMMAND:
                break
        self.gaps.append(_gap("step_without_agent", 1, event["seq"], event["seq"]))
        return UNKNOWN

    def _reporting_call(self) -> Optional[dict]:
        """The running command that made a report, when only one agent could have made it."""
        # A command that was not read whole could be the one that reports.
        running = [attempt for attempt, _ in self._open.values() if attempt["state"] == "no_result"
                   and (unclear(attempt) or any(p.startswith("python") for p in attempt["programs"]))]
        return running[-1] if len({attempt["lane"] for attempt in running}) == 1 else None

    # ── Calls ────────────────────────────────────────────────────────────────

    def _start(self, event: dict[str, Any], mark: dict[str, Any]) -> None:
        attempt = {
            "call_ref": event.get("call_ref"), "lane": mark["lane"], "tool": event["tool"],
            "programs": list(event.get("programs") or ()), "unread": bool(event.get("unread")), "start_seq": event["seq"], "end_seq": None,
            "state": "no_result", "duration_ms": None,
        }
        mark["state"] = "no_result"
        self.attempts.append(attempt)
        if attempt["call_ref"]:
            self._open[attempt["call_ref"]] = (attempt, mark)
        self._idle.discard(mark["lane"])
        answered = self._waiting.pop(mark["lane"], [])
        for decision in answered:
            decision["next_seq"] = event["seq"]
        self._answered[mark["lane"]] = answered

    def _end(self, event: dict[str, Any], mark: dict[str, Any]) -> None:
        state, ref = _ENDINGS[event["kind"]], mark["call_ref"]
        if state == "failed" and ref in self._refused:
            state = "not_permitted"                 # the refusal is why it failed
        mark["state"] = state
        opened = self._open.get(ref or "")
        if opened:
            attempt, start = opened
            attempt.update(end_seq=event["seq"], state=state, duration_ms=event.get("duration_ms"))
            start.update(end_seq=event["seq"], state=state)
        if state != "finished" and (ref is None or ref not in self._refused):
            self._decide(event["seq"], mark["lane"], state, no_next=self._broken_off(mark["lane"], opened))
            if ref and state == "not_permitted":
                self._refused.add(ref)

    # ── Decisions ────────────────────────────────────────────────────────────

    def _stop(self, lane: str, seq: int, why: str) -> None:
        """An agent's work broke off here. What it does later answers something else."""
        for decision in self._waiting.pop(lane, []):
            decision["no_next"] = why
        self._answered.pop(lane, None)
        self._stopped[lane] = (seq, why)
        self._idle.add(lane)

    def _broken_off(self, lane: str, opened: Optional[tuple[dict, dict]]) -> Optional[str]:
        """Why a call that ended only now has no next step: the work it was part of was already over."""
        seq, why = self._stopped.get(lane, (0, ""))
        return why if lane in self._idle or (opened and opened[0]["start_seq"] < seq) else None

    def _decide(self, seq: int, lane: str, trigger: str, *, waits: bool = True,
                no_next: Optional[str] = None) -> dict[str, Any]:
        decision = {"decision_ref": f"{self.session_ref}-{seq}", "seq": seq, "lane": lane, "trigger": trigger,
                    "next_seq": None, "no_next": no_next}
        self.decisions.append(decision)
        if waits and not no_next:
            self._waiting.setdefault(lane, []).append(decision)
        return decision

    def _report(self, event: dict[str, Any], lane: str, *, certain: bool) -> dict[str, Any]:
        """The decision a report belongs to: the failure it follows, or one of its own."""
        if not certain:
            self.gaps.append(_gap("report_without_agent", 1, event["seq"], event["seq"]))
            return self._decide(event["seq"], lane, event["action"], waits=False)
        # The command that makes the report is not the next step, so what it answered waits again.
        reopened = self._answered.pop(lane, [])
        for decision in reopened:
            decision["next_seq"] = None
        waiting = reopened + self._waiting.pop(lane, [])
        if waiting:
            self._waiting[lane] = waiting
        if waiting and waiting[-1]["trigger"] in ("failed", "not_permitted"):
            waiting[-1]["trigger"] = event["action"]
            return waiting[-1]
        return self._decide(event["seq"], lane, event["action"])

    # ── What is missing ──────────────────────────────────────────────────────

    def unfinished_calls(self) -> list[dict[str, Any]]:
        """One gap per call with no result, from its start to the same agent's next step."""
        following: dict[int, int] = {}
        last: dict[str, int] = {}
        for mark in self.marks:
            if mark["lane"] in last:
                following[last[mark["lane"]]] = mark["seq"]
            last[mark["lane"]] = mark["seq"]
        return [_gap("call_without_result", 1, a["start_seq"], following.get(a["start_seq"], a["start_seq"]))
                for a in self.attempts if a["state"] == "no_result"]


def _clock_gaps(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each stretch from a step back in time to where the clock caught up again."""
    found: list[dict[str, Any]] = []
    latest: Optional[datetime] = None
    before: Optional[int] = None        # the last event ahead of the open stretch
    for event in events:
        at = _time(event["at"])
        if before is not None and latest is not None and at >= latest:
            found.append(_gap("clock_moved_back", 1, before, event["seq"]))
            before = None
        elif before is None and latest is not None and at < latest - _CLOCK_TOLERANCE:
            before = event["seq"] - 1
        latest = at if latest is None else max(latest, at)
    if before is not None:
        found.append(_gap("clock_moved_back", 1, before, events[-1]["seq"]))
    return found


def _stored_gaps(stored: list[dict[str, Any]], placed: list[dict[str, Any]], last_seq: int) -> list[dict[str, Any]]:
    """The file's own gaps, less those already shown at their place."""
    shown = Counter(gap["kind"] for gap in placed)
    left = [(gap["kind"], gap["count"] - shown[gap["kind"]]) for gap in stored]
    return [_gap(kind, count, last_seq, last_seq) if kind == "events_not_exported" else _gap(kind, count)
            for kind, count in left if count > 0]


def _known_events(arrivals: list[dict[str, Any]], as_of: Optional[datetime], total: int) -> int:
    if as_of is None:
        return total
    return max((arrival["events"] for arrival in arrivals if _time(arrival["at"]) <= as_of), default=0)


def read_run(row: dict[str, Any], *, as_of: Optional[datetime] = None) -> dict[str, Any]:
    """The stored session as one run, or what Aether knew of it at ``as_of``."""
    record, arrivals = row["record"], row["arrivals"]
    total = len(record["events"])
    events = record["events"][:_known_events(arrivals, as_of, total)]
    reader = _Reader(record["session_ref"])
    for event in events:
        reader.read(event)
    gaps = [*reader.gaps, *reader.unfinished_calls(), *_clock_gaps(events)]
    if reader.unseen_helpers:
        gaps.append(_gap("helper_start_not_recorded", reader.unseen_helpers))
    if as_of is None or (arrivals and _time(arrivals[-1]["at"]) <= as_of):
        gaps += _stored_gaps(record["gaps"], gaps, total)
    elif events:
        gaps.append(_gap("gaps_at_that_time_not_kept"))
    gaps += [_gap(kind) for kind in _NEVER_RECORDED]
    return {
        **{field: record[field] for field in ("session_ref", "repository", "agent_product", "environment")},
        "started_at": events[0]["at"] if events else None,
        "last_event_at": max(event["at"] for event in events) if events else None,
        "ended": bool(events) and events[-1]["kind"] == "session_ended",
        "lanes": [{"lane": lane, "label": label} for lane, label in reader.lanes.items()],
        "marks": reader.marks,
        "attempts": reader.attempts,
        "decisions": reader.decisions,
        "reports": reader.reports,
        "gaps": gaps,
        "knowledge": {
            "as_of": _stamp(as_of) if as_of else None, "arrivals": arrivals,
            "known_events": len(events), "total_events": total,
        },
    }

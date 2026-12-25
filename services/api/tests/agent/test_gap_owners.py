"""Whatever an agent answer leaves open names who can close it (WO-56)."""
from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from shared.agents.gap_owners import GAPS, NEXT_STEP, OPEN_ENDED, owner_of, with_owners

API = Path(__file__).resolve().parents[2]
#: The modules whose answers say what is missing, withheld or not proven about agents' work.
ANSWERS = ("intelligence/agent_choice/*.py", "intelligence/propagation/*.py", "intelligence/work_evidence/*.py", "actions/origin/resolver.py",
           "intelligence/agent_behavior/selection.py", "actions/agent/work_lookup.py", "journeys/campaign/attribution_proof.py",
           "journeys/campaign/attribution_reader.py", "journeys/campaign/attribution_graph.py", "journeys/campaign/attribution_focus.py")
CODE = re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)+")
HOLDS = re.compile(r"(gaps?|reasons?|withheld|not_logged)$")
#: Codes in the same positions that are results or states of a check, and leave nothing open.
NOT_GAPS = {"refund_links_charge", "already_metered"}


def _name(node: ast.AST) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _codes(node: ast.AST | None) -> Iterator[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and CODE.fullmatch(node.value):
        yield node.value
    elif isinstance(node, ast.IfExp):
        yield from [*_codes(node.body), *_codes(node.orelse)]
    elif isinstance(node, (ast.BoolOp, ast.List, ast.Tuple, ast.Set)):
        for part in (node.values if isinstance(node, ast.BoolOp) else node.elts):
            yield from _codes(part)


def codes_in(source: str) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            called = node.func
            if _name(called).strip("_") == "gap" or (
                    isinstance(called, ast.Attribute) and called.attr in ("append", "add") and HOLDS.search(_name(called.value))):
                found |= {code for arg in node.args[:1] for code in _codes(arg)}
            found |= {code for word in node.keywords if word.arg and (HOLDS.search(word.arg) or word.arg == "nothing") for code in _codes(word.value)}
        elif isinstance(node, ast.Dict):
            found |= {code for key, value in zip(node.keys, node.values)
                      if isinstance(key, ast.Constant) and HOLDS.search(str(key.value)) for code in _codes(value)}
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Subscript) and HOLDS.search(_name(target.value)):
                    found |= set(_codes(target.slice))
                if HOLDS.search(_name(target)):
                    found |= set(_codes(node.value))
    return found


def test_every_code_an_answer_can_leave_open_has_an_owner():
    missing = {path.relative_to(API).as_posix(): sorted(codes) for pattern in ANSWERS for path in sorted(API.glob(pattern))
               if (codes := {c for c in codes_in(path.read_text()) - NOT_GAPS if owner_of(c) is None})}
    assert missing == {}


def test_every_gap_of_an_attribution_proof_says_what_to_do():
    from journeys.campaign.attribution_proof import GAP_DETAIL, _gap

    assert all(_gap(code)["remedy"] for code in GAP_DETAIL)
    assert "Stripe" in _gap("no_account_binding", "stripe")["remedy"] or "stripe" in _gap("no_account_binding", "stripe")["remedy"]


def test_the_reader_of_the_code_finds_a_new_gap():
    assert codes_in('gaps.append("new_gap")\nx = rate(1, 0, withheld="cut_off" if a else None)\n') == {"new_gap", "cut_off"}
    assert codes_in('{"reason": "not_said", "state": "is_fine"}\ngaps["left_out"] = 1') == {"not_said", "left_out"}


def test_each_owner_has_a_next_step_and_each_code_one_owner():
    assert set(GAPS) <= set(NEXT_STEP) and set(OPEN_ENDED.values()) <= set(NEXT_STEP)
    named = [code for codes in GAPS.values() for code in codes]
    assert len(named) == len(set(named))


@pytest.mark.parametrize("code, owner", [
    ("person_not_recorded", "agent_team"), ("policy_ref_not_recorded", "agent_team"), ("no_account_binding", "workspace_admin"),
    ("graph_read_failed", "aether"), ("too_few", "time"), ("runs_not_read_whole", "caller"), ("something_else", None)])
def test_who_can_close_it(code, owner):
    assert owner_of(code) == owner


def test_an_answer_lists_the_owners_of_what_it_leaves_open_and_nothing_else():
    answer = {"runs": [{"gaps": ["person_not_recorded"], "purpose": "too_few"}], "gaps": [{"kind": "runs_not_read_whole", "count": 1}],
              "share": {"rate": None, "withheld": "too_few"}, "excluded": {"basis_not_recorded": 2, "nothing_seen_not_recorded": 0},
              "links": [{"reason": "matched_time_window"}]}
    found = with_owners(answer)
    assert {code: said["owner"] for code, said in found["owners"].items()} == {
        "person_not_recorded": "agent_team", "runs_not_read_whole": "caller", "too_few": "time", "basis_not_recorded": "agent_team"}
    assert all(said["next_step"] == NEXT_STEP[said["owner"]] for said in found["owners"].values())
    assert {k: v for k, v in found.items() if k != "owners"} == answer and with_owners({"gaps": []})["owners"] == {}

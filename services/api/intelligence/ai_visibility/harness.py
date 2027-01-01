"""Coding-agent install certification (the post's "devtools and coding agents").

Extends AX harness certification from "does the harness speak to Aether" to
"can a coding agent find, install and use *your* product from your docs".
Steps (vocabulary ``harness_steps``): recommend → discover_docs → install →
authenticate → first_call → real_task → verify.

Three ways a run is produced, all stored the same way:

* ``docs_probe`` — static checks of the docs an agent would read (llms.txt and
  the pages it links): package names and versions in install commands against
  the package registry, deprecated APIs in code examples, agent-readable auth
  instructions.
* ``DeterministicAgent`` — a scripted agent that follows the docs literally;
  it runs in CI and in seeded journeys, so every release re-checks the docs.
* ``record_transcript`` — results reported by a real agent run (Claude Code,
  Cursor, Codex CLI, Gemini CLI, Copilot agent) in the tenant's own CI, posted
  as step outcomes and classified into failure kinds here. Aether never runs a
  coding agent against a tenant's systems.

The first two read docs only, so at best they make a run ``docs_ready``. A run
is ``certified`` only when every step from ``discover_docs`` to ``verify`` was
reported and passed, which takes a real agent transcript.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Iterable, Optional
from uuid import uuid4

from .contracts import HARNESS_AGENTS, HARNESS_FAILURE_KINDS, HARNESS_STEPS, ContractError
from .store import HarnessRunRepository, now_iso
from shared.common.all_rows import ALL_ROWS

_INSTALL = {
    "npm": re.compile(r"\b(?:npm\s+(?:install|i|add)|pnpm\s+add|yarn\s+add|bun\s+add)\s+(?:-[-\w]+\s+)*"
                      r"((?:@[\w.-]+/)?[\w.-]+)(?:@([\w.^~<>=-]+))?"),
    "pypi": re.compile(r"\b(?:pip3?\s+install|uv\s+add|poetry\s+add)\s+(?:-[-\w]+\s+)*([\w.-]+)(?:==([\w.]+))?"),
}
_FENCE_INFO = re.compile(r"[\w-]*")
_ENV_VAR = re.compile(r"\b[A-Z][A-Z0-9_]{2,}_(?:API_KEY|KEY|TOKEN|SECRET)\b")


@dataclass(frozen=True)
class HarnessTask:
    task_id: str
    product: str
    ecosystem: str  # npm | pypi
    package: str
    docs_url: str
    real_task: str
    expected_version: Optional[str] = None
    deprecated_symbols: tuple[str, ...] = ()
    auth_env: Optional[str] = None
    first_call_symbol: Optional[str] = None

    def __post_init__(self) -> None:
        if self.ecosystem not in _INSTALL:
            raise ContractError("ecosystem must be npm or pypi")
        if not self.package or not self.docs_url.startswith(("https://", "http://")):
            raise ContractError("a task needs a package and a docs URL")

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "HarnessTask":
        return HarnessTask(task_id=str(d.get("task_id") or "ht_" + uuid4().hex[:12]), product=str(d.get("product") or ""),
                           ecosystem=str(d.get("ecosystem") or ""), package=str(d.get("package") or ""),
                           docs_url=str(d.get("docs_url") or ""), real_task=str(d.get("real_task") or ""),
                           expected_version=d.get("expected_version"),
                           deprecated_symbols=tuple(d.get("deprecated_symbols") or ()), auth_env=d.get("auth_env"),
                           first_call_symbol=d.get("first_call_symbol"))

    def to_dict(self) -> dict[str, Any]:
        return {"task_id": self.task_id, "product": self.product, "ecosystem": self.ecosystem,
                "package": self.package, "docs_url": self.docs_url, "real_task": self.real_task,
                "expected_version": self.expected_version, "deprecated_symbols": list(self.deprecated_symbols),
                "auth_env": self.auth_env, "first_call_symbol": self.first_call_symbol}


@dataclass
class StepResult:
    step: str
    ok: bool
    detail: str = ""
    failure: Optional[str] = None
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"step": self.step, "ok": self.ok, "detail": self.detail, "failure": self.failure,
                "evidence": self.evidence}


Registry = Callable[[str, str], Awaitable[Optional[str]]]


async def registry_latest(ecosystem: str, package: str) -> Optional[str]:
    """Latest published version from npm or PyPI (public registries, SSRF-guarded fetch)."""
    import json as _json

    from .site_health import public_fetch

    url = (f"https://registry.npmjs.org/{package}/latest" if ecosystem == "npm"
           else f"https://pypi.org/pypi/{package}/json")
    page = await public_fetch(url, {"Accept": "application/json"})
    if page.status != 200:
        return None
    try:
        body = _json.loads(page.text)
    except ValueError:
        return None
    return body.get("version") if ecosystem == "npm" else (body.get("info") or {}).get("version")


def install_commands(text: str, ecosystem: str) -> list[tuple[str, Optional[str]]]:
    return [(m.group(1), m.group(2)) for m in _INSTALL[ecosystem].finditer(text)]


def code_blocks(text: str) -> list[str]:
    """Fenced code blocks, found with ``str.find`` so unclosed fences cannot make the scan quadratic."""
    out: list[str] = []
    pos = 0
    while True:
        start = text.find("```", pos)
        if start < 0:
            return out
        newline = text.find("\n", start + 3)
        if newline < 0:
            return out
        if not _FENCE_INFO.fullmatch(text[start + 3:newline]):
            pos = start + 3
            continue
        end = text.find("```", newline + 1)
        if end < 0:
            return out
        out.append(text[newline + 1:end])
        pos = end + 3


def _major(v: Optional[str]) -> Optional[str]:
    m = re.search(r"\d+", v or "")
    return m.group(0) if m else None


async def docs_probe(task: HarnessTask, docs_text: str, *, latest: Optional[str] = None,
                     registry: Registry = registry_latest) -> list[StepResult]:
    """Static certification of the docs: what an agent will copy and run."""
    results: list[StepResult] = []
    if latest is None:
        latest = await registry(task.ecosystem, task.package)
    results.append(StepResult("discover_docs", bool(docs_text.strip()), "docs fetched" if docs_text.strip()
                              else "docs empty or unreachable", None if docs_text.strip() else "docs_not_found"))
    installs = install_commands(docs_text, task.ecosystem)
    names = {n for n, _v in installs}
    if not installs:
        results.append(StepResult("install", False, "no install command in the docs", "docs_not_found"))
    elif task.package not in names:
        results.append(StepResult("install", False, f"docs install {sorted(names)}, not {task.package}",
                                  "wrong_package_name", {"found": sorted(names)}))
    else:
        pinned = [v for n, v in installs if n == task.package and v]
        want = task.expected_version or latest
        stale = [v for v in pinned if want and _major(v) != _major(want)]
        results.append(StepResult("install", not stale, f"pinned {stale} but current is {want}" if stale
                                  else "install command names the right package",
                                  "wrong_version" if stale else None, {"latest": latest, "pinned": pinned}))
    blocks = "\n".join(code_blocks(docs_text)) or docs_text
    deprecated = [s for s in task.deprecated_symbols if re.search(rf"\b{re.escape(s)}\b", blocks)]
    envs = set(_ENV_VAR.findall(docs_text))
    auth_ok = (task.auth_env in envs) if task.auth_env else bool(envs)
    results.append(StepResult("authenticate", auth_ok,
                              "auth names an environment variable" if auth_ok
                              else "no environment-variable auth instruction an agent can follow",
                              None if auth_ok else "auth_instructions_unclear", {"env_vars": sorted(envs)}))
    call_ok = not deprecated and (not task.first_call_symbol or task.first_call_symbol in blocks)
    results.append(StepResult("first_call", call_ok,
                              f"examples use deprecated {deprecated}" if deprecated else
                              ("first call example present" if call_ok else "no example of the first call"),
                              "deprecated_api" if deprecated else (None if call_ok else "call_failed"),
                              {"deprecated": deprecated}))
    return results


class DeterministicAgent:
    """Follows the docs literally; used in CI and seeded journeys (agent ``deterministic``)."""

    agent_id = "deterministic"

    def __init__(self, docs: dict[str, str], *, recommends: bool = True, latest: Optional[str] = None) -> None:
        self.docs = docs
        self.recommends = recommends
        self.latest = latest

    async def run(self, task: HarnessTask) -> list[StepResult]:
        steps = [StepResult("recommend", self.recommends,
                            f"agent suggested {task.product}" if self.recommends else "agent suggested another tool",
                            None if self.recommends else "not_recommended")]
        text = self.docs.get(task.docs_url, "")

        async def fixed_registry(_e: str, _p: str) -> Optional[str]:
            return self.latest

        steps.extend(await docs_probe(task, text, latest=self.latest, registry=fixed_registry))
        # It reads the docs; it never performs the real task, so it reports no
        # ``real_task`` or ``verify`` step and cannot certify on its own.
        return steps


_CLASSIFY = (
    ("wrong_package_name", re.compile(r"(404 not found|no matching distribution|could not find a version|"
                                      r"is not in this registry|E404)", re.I)),
    ("wrong_version", re.compile(r"(no matching version|ETARGET|incompatible version|requires .* version)", re.I)),
    ("deprecated_api", re.compile(r"(deprecat|has no attribute|is not a function|removed in)", re.I)),
    ("auth_instructions_unclear", re.compile(r"(401|unauthori[sz]ed|missing api key|invalid api key|403 forbidden)",
                                             re.I)),
    ("install_failed", re.compile(r"(ERESOLVE|build failed|failed building wheel|npm ERR)", re.I)),
    ("stuck", re.compile(r"(timed out|max turns|gave up|loop detected)", re.I)),
)


def classify_failure(step: str, output: str) -> str:
    for kind, pattern in _CLASSIFY:
        if pattern.search(output or ""):
            return kind
    return {"recommend": "not_recommended", "discover_docs": "docs_not_found", "install": "install_failed",
            "authenticate": "auth_instructions_unclear", "first_call": "call_failed"}.get(step, "task_failed")


def record_transcript(steps: Iterable[dict[str, Any]]) -> list[StepResult]:
    """Normalise step outcomes reported by a real agent run in the tenant's CI."""
    out = []
    for s in steps:
        step = str(s.get("step") or "")
        if step not in HARNESS_STEPS:
            raise ContractError(f"unknown harness step {step!r}")
        ok = bool(s.get("ok"))
        output = str(s.get("output") or "")[:4000]
        failure = None if ok else (s.get("failure") if s.get("failure") in HARNESS_FAILURE_KINDS
                                   else classify_failure(step, output))
        out.append(StepResult(step, ok, output[:500], failure))
    return out


# Every step from finding the docs to verifying the task output must pass for
# certification; ``recommend`` (did the agent pick the product) is reported
# but not required. The static docs steps alone make a run ``docs_ready``.
REQUIRED_STEPS = tuple(s for s in HARNESS_STEPS if s != "recommend")
DOCS_STEPS = ("discover_docs", "install", "authenticate", "first_call")


def summarise(agent: str, task: HarnessTask, steps: list[StepResult]) -> dict[str, Any]:
    if agent not in HARNESS_AGENTS:
        raise ContractError(f"unknown agent {agent!r}")
    order = {s: i for i, s in enumerate(HARNESS_STEPS)}
    steps = sorted(steps, key=lambda s: order.get(s.step, 99))
    failures = [{"step": s.step, "kind": s.failure, "detail": s.detail} for s in steps if not s.ok]
    passed = {s.step for s in steps if s.ok}
    missing = [s for s in REQUIRED_STEPS if s not in {x.step for x in steps}]
    first_gap = next((s for s in REQUIRED_STEPS if s not in passed), None)
    # ``failures`` reports every failed step, ``recommend`` included; only the
    # required (or docs) steps decide certification and docs readiness.
    failed = {f["step"] for f in failures}
    return {"agent": agent, "task": task.to_dict(), "steps": [s.to_dict() for s in steps], "failures": failures,
            "missing_steps": missing,
            "certified": not failed.intersection(REQUIRED_STEPS) and not missing,
            "docs_ready": not failed.intersection(DOCS_STEPS) and all(s in passed for s in DOCS_STEPS),
            "furthest_step": first_gap or "verify"}


HARNESS_USAGE_EVENT = "ai_visibility_harness_run"


class HarnessService:
    def __init__(self, repo: Optional[HarnessRunRepository] = None, meter: Optional[Any] = None) -> None:
        self.repo = repo or HarnessRunRepository()
        self.meter = meter

    async def save(self, tenant_id: str, agent: str, task: HarnessTask, steps: list[StepResult], *,
                   source: str, release: Optional[str] = None) -> dict[str, Any]:
        run_id = "hr_" + uuid4().hex
        doc = {"run_id": run_id, **summarise(agent, task, steps), "source": source, "release": release,
               "recorded_at": now_iso()}
        saved = await self.repo.put(tenant_id, run_id, doc)
        meter = self.meter
        if meter is None:
            from .probes import record_usage as meter
        # One usage event per saved run; the run id is its idempotent source identity.
        await meter(tenant_id, HARNESS_USAGE_EVENT, run_id,
                    {"agent": agent, "source": source, "task_id": task.task_id, "certified": doc["certified"]},
                    source_type="ai_visibility_harness")
        return saved

    async def latest(self, tenant_id: str) -> list[dict[str, Any]]:
        """Most recent run per (agent, task)."""
        best: dict[tuple[str, str], dict[str, Any]] = {}
        for r in await self.repo.list(tenant_id, limit=ALL_ROWS):
            key = (r.get("agent"), (r.get("task") or {}).get("task_id"))
            if key not in best or str(r.get("recorded_at")) > str(best[key].get("recorded_at")):
                best[key] = r
        return sorted(best.values(), key=lambda r: (r.get("certified"), r.get("agent") or ""))


__all__ = ["DeterministicAgent", "HarnessService", "HarnessTask", "StepResult", "classify_failure", "code_blocks",
           "docs_probe", "install_commands", "record_transcript", "registry_latest", "summarise"]

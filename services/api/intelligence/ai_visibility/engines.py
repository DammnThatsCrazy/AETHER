"""Answer engines: ask one question, get the answer text and the URLs it cites.

Every live engine is asked through its developer API with web grounding on,
because grounded answers are what buyers see in the apps. Consumer-surface
answers come only from a licensed vendor (Google AI Overviews through
DataForSEO). Aether never scrapes chat apps (WO-16 decision).

Credentials are Aether's own, from the environment, because probe runs are an
entitled, metered Aether service. They are read when a call is made and never
logged or stored. The ``deterministic`` engine answers from fixtures for tests
and seeded journeys; its answers are never mixed into production scores.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional, Protocol

import httpx

from .contracts import ENGINES, Citation, ContractError, EngineAnswer, normalize_domain

TIMEOUT = httpx.Timeout(60.0, connect=10.0)
SYSTEM_PROMPT = ("Answer the user's question as you normally would for a member of the public. "
                 "Use web search when it helps and name specific products where relevant.")

DEFAULT_MODELS = {
    "openai": "gpt-5-mini",
    "anthropic": "claude-sonnet-5-5",
    "gemini": "gemini-2.5-flash",
    "perplexity": "sonar",
    "google_ai_overview": "google_serp_advanced",
    "deterministic": "fixture-1",
}

# Estimated cost of one answer in USD, used for the dry-run estimate and the spend cap.
# Operators override per engine with AI_VISIBILITY_COST_<ENGINE>_USD.
DEFAULT_COST_USD = {
    "openai": 0.030,
    "anthropic": 0.035,
    "gemini": 0.040,
    "perplexity": 0.010,
    "google_ai_overview": 0.006,
    "deterministic": 0.0,
}

COUNTRY_NAMES = {
    "US": "United States", "GB": "United Kingdom", "CA": "Canada", "AU": "Australia", "DE": "Germany",
    "FR": "France", "ES": "Spain", "IT": "Italy", "NL": "Netherlands", "SE": "Sweden", "IN": "India",
    "JP": "Japan", "BR": "Brazil", "MX": "Mexico", "SG": "Singapore", "IE": "Ireland", "NZ": "New Zealand",
    "ZA": "South Africa", "AE": "United Arab Emirates", "PL": "Poland", "CH": "Switzerland",
}


class EngineError(Exception):
    """An engine could not answer. ``code`` is safe to store; it never holds a secret."""

    def __init__(self, code: str, *, retryable: bool = False, status: Optional[int] = None) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.status = status


def model_for(engine: str) -> str:
    return os.getenv(f"AI_VISIBILITY_{engine.upper()}_MODEL", "") or DEFAULT_MODELS[engine]


def cost_for(engine: str) -> float:
    raw = os.getenv(f"AI_VISIBILITY_COST_{engine.upper()}_USD", "")
    try:
        return float(raw) if raw else DEFAULT_COST_USD[engine]
    except ValueError:
        return DEFAULT_COST_USD[engine]


def configured(engine: str) -> bool:
    spec = ENGINES.get(engine)
    if spec is None:
        return False
    return all(os.getenv(var) for var in spec["credential_env"])


def readiness() -> dict[str, dict[str, Any]]:
    """Per engine: configured or the variables it waits on. Never a value."""
    out: dict[str, dict[str, Any]] = {}
    for engine, spec in ENGINES.items():
        missing = [v for v in spec["credential_env"] if not os.getenv(v)]
        out[engine] = {"surface": spec["surface"], "configured": not missing, "waiting_on": missing,
                       "model": model_for(engine), "estimated_cost_usd": cost_for(engine)}
    return out


def _citations(pairs: list[tuple[str, Optional[str]]]) -> tuple[Citation, ...]:
    seen: set[str] = set()
    out: list[Citation] = []
    for url, title in pairs:
        if not url or not str(url).startswith(("http://", "https://")):
            continue
        u = str(url)
        if u in seen:
            continue
        seen.add(u)
        out.append(Citation(url=u, domain=normalize_domain(u), title=(title or None), position=len(out) + 1))
    return tuple(out)


def _raise_for(resp: httpx.Response) -> None:
    if resp.status_code == 429:
        raise EngineError("rate_limited", retryable=True, status=429)
    if resp.status_code in (401, 403):
        raise EngineError("credential_rejected", status=resp.status_code)
    if resp.status_code >= 500:
        raise EngineError("engine_unavailable", retryable=True, status=resp.status_code)
    if resp.status_code >= 400:
        raise EngineError("request_rejected", status=resp.status_code)


class Engine(Protocol):
    engine_id: str

    async def answer(self, question: str, *, country: str, language: str) -> EngineAnswer: ...


@dataclass
class _HttpEngine:
    engine_id: str
    client_factory: Callable[[], httpx.AsyncClient] = lambda: httpx.AsyncClient(timeout=TIMEOUT)

    def _key(self, var: str) -> str:
        value = os.getenv(var, "")
        if not value:
            raise EngineError("not_configured")
        return value


class OpenAIEngine(_HttpEngine):
    def __init__(self, client_factory: Optional[Callable[[], httpx.AsyncClient]] = None) -> None:
        super().__init__(engine_id="openai", client_factory=client_factory or (lambda: httpx.AsyncClient(timeout=TIMEOUT)))

    async def answer(self, question: str, *, country: str, language: str) -> EngineAnswer:
        key = self._key("OPENAI_API_KEY")
        body = {"model": model_for("openai"), "instructions": SYSTEM_PROMPT, "input": question,
                "tools": [{"type": "web_search", "user_location": {"type": "approximate", "country": country}}]}
        start = time.perf_counter()
        async with self.client_factory() as client:
            resp = await client.post("https://api.openai.com/v1/responses", json=body,
                                     headers={"Authorization": f"Bearer {key}"})
        _raise_for(resp)
        data = resp.json()
        texts: list[str] = []
        pairs: list[tuple[str, Optional[str]]] = []
        for item in data.get("output") or []:
            if item.get("type") != "message":
                continue
            for part in item.get("content") or []:
                if part.get("type") == "output_text":
                    texts.append(part.get("text") or "")
                    for ann in part.get("annotations") or []:
                        if ann.get("type") == "url_citation":
                            pairs.append((ann.get("url"), ann.get("title")))
        usage = data.get("usage") or {}
        return EngineAnswer("openai", "api", str(data.get("model") or model_for("openai")), "\n".join(texts).strip(),
                            _citations(pairs), country, (time.perf_counter() - start) * 1000,
                            int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0))


class AnthropicEngine(_HttpEngine):
    def __init__(self, client_factory: Optional[Callable[[], httpx.AsyncClient]] = None) -> None:
        super().__init__(engine_id="anthropic", client_factory=client_factory or (lambda: httpx.AsyncClient(timeout=TIMEOUT)))

    async def answer(self, question: str, *, country: str, language: str) -> EngineAnswer:
        key = self._key("ANTHROPIC_API_KEY")
        body = {"model": model_for("anthropic"), "max_tokens": 2048, "system": SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": question}],
                "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5,
                           "user_location": {"type": "approximate", "country": country}}]}
        start = time.perf_counter()
        async with self.client_factory() as client:
            resp = await client.post("https://api.anthropic.com/v1/messages", json=body,
                                     headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        _raise_for(resp)
        data = resp.json()
        texts: list[str] = []
        cited: list[tuple[str, Optional[str]]] = []
        searched: list[tuple[str, Optional[str]]] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                texts.append(block.get("text") or "")
                for c in block.get("citations") or []:
                    cited.append((c.get("url"), c.get("title")))
            elif block.get("type") == "web_search_tool_result":
                for r in block.get("content") or []:
                    if isinstance(r, dict) and r.get("type") == "web_search_result":
                        searched.append((r.get("url"), r.get("title")))
        usage = data.get("usage") or {}
        # Inline citations first: those are the sources the answer actually leans on.
        return EngineAnswer("anthropic", "api", str(data.get("model") or model_for("anthropic")),
                            "".join(texts).strip(), _citations(cited or searched), country,
                            (time.perf_counter() - start) * 1000, int(usage.get("input_tokens") or 0),
                            int(usage.get("output_tokens") or 0))


class GeminiEngine(_HttpEngine):
    def __init__(self, client_factory: Optional[Callable[[], httpx.AsyncClient]] = None) -> None:
        super().__init__(engine_id="gemini", client_factory=client_factory or (lambda: httpx.AsyncClient(timeout=TIMEOUT)))

    async def answer(self, question: str, *, country: str, language: str) -> EngineAnswer:
        key = self._key("GEMINI_API_KEY")
        model = model_for("gemini")
        body = {"system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": question}]}],
                "tools": [{"google_search": {}}]}
        start = time.perf_counter()
        async with self.client_factory() as client:
            resp = await client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                json=body, headers={"x-goog-api-key": key})
        _raise_for(resp)
        data = resp.json()
        cand = (data.get("candidates") or [{}])[0]
        texts = [p.get("text") or "" for p in (cand.get("content") or {}).get("parts") or [] if "text" in p]
        chunks = (cand.get("groundingMetadata") or {}).get("groundingChunks") or []
        pairs = [((c.get("web") or {}).get("uri"), (c.get("web") or {}).get("title")) for c in chunks]
        usage = data.get("usageMetadata") or {}
        # The Gemini API takes no location parameter; the country is recorded, not applied.
        return EngineAnswer("gemini", "api", model, "".join(texts).strip(), _citations(pairs), country,
                            (time.perf_counter() - start) * 1000, int(usage.get("promptTokenCount") or 0),
                            int(usage.get("candidatesTokenCount") or 0))


class PerplexityEngine(_HttpEngine):
    def __init__(self, client_factory: Optional[Callable[[], httpx.AsyncClient]] = None) -> None:
        super().__init__(engine_id="perplexity", client_factory=client_factory or (lambda: httpx.AsyncClient(timeout=TIMEOUT)))

    async def answer(self, question: str, *, country: str, language: str) -> EngineAnswer:
        key = self._key("PERPLEXITY_API_KEY")
        body = {"model": model_for("perplexity"),
                "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}],
                "web_search_options": {"user_location": {"country": country}}}
        start = time.perf_counter()
        async with self.client_factory() as client:
            resp = await client.post("https://api.perplexity.ai/chat/completions", json=body,
                                     headers={"Authorization": f"Bearer {key}"})
        _raise_for(resp)
        data = resp.json()
        text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        results = data.get("search_results") or []
        pairs = [(r.get("url"), r.get("title")) for r in results] or [(u, None) for u in data.get("citations") or []]
        usage = data.get("usage") or {}
        return EngineAnswer("perplexity", "api", str(data.get("model") or model_for("perplexity")), text,
                            _citations(pairs), country, (time.perf_counter() - start) * 1000,
                            int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))


class GoogleAIOverviewEngine(_HttpEngine):
    """Google AI Overviews as a buyer sees them, from DataForSEO's licensed SERP API."""

    def __init__(self, client_factory: Optional[Callable[[], httpx.AsyncClient]] = None) -> None:
        super().__init__(engine_id="google_ai_overview", client_factory=client_factory or (lambda: httpx.AsyncClient(timeout=TIMEOUT)))
        self.last_people_also_ask: list[str] = []

    async def answer(self, question: str, *, country: str, language: str) -> EngineAnswer:
        login, password = self._key("DATAFORSEO_LOGIN"), self._key("DATAFORSEO_PASSWORD")
        task = [{"keyword": question, "location_name": COUNTRY_NAMES.get(country, "United States"),
                 "language_code": language.split("-")[0], "device": "desktop",
                 "load_async_ai_overview": True, "people_also_ask_click_depth": 1}]
        start = time.perf_counter()
        async with self.client_factory() as client:
            resp = await client.post("https://api.dataforseo.com/v3/serp/google/organic/live/advanced",
                                     json=task, auth=(login, password))
        _raise_for(resp)
        data = resp.json()
        tasks = data.get("tasks") or [{}]
        if tasks[0].get("status_code") not in (None, 20000):
            raise EngineError("vendor_task_failed", retryable=False, status=tasks[0].get("status_code"))
        items = ((tasks[0].get("result") or [{}])[0] or {}).get("items") or []
        texts: list[str] = []
        pairs: list[tuple[str, Optional[str]]] = []
        paa: list[str] = []
        for item in items:
            if item.get("type") == "ai_overview":
                for el in item.get("items") or []:
                    if el.get("text"):
                        texts.append(el.get("title") and f"{el['title']}\n{el['text']}" or el["text"])
                for ref in item.get("references") or []:
                    pairs.append((ref.get("url"), ref.get("title")))
            elif item.get("type") == "people_also_ask":
                paa.extend(str(q.get("title")) for q in item.get("items") or [] if q.get("title"))
        self.last_people_also_ask = paa
        return EngineAnswer("google_ai_overview", "consumer_licensed", "google_serp_advanced",
                            "\n".join(texts).strip(), _citations(pairs), country,
                            (time.perf_counter() - start) * 1000)


class DeterministicEngine:
    """Answers from fixtures keyed by question text (tests, seeded journeys)."""

    engine_id = "deterministic"

    def __init__(self, answers: Optional[dict[str, tuple[str, list[str]]]] = None,
                 default: tuple[str, list[str]] = ("I don't have a specific recommendation.", [])) -> None:
        self.answers = {k.lower(): v for k, v in (answers or {}).items()}
        self.default = default
        self.calls = 0

    async def answer(self, question: str, *, country: str, language: str) -> EngineAnswer:
        self.calls += 1
        text, urls = self.answers.get(question.lower(), self.answers.get(f"{country}:{question}".lower(), self.default))
        return EngineAnswer("deterministic", "fixture", "fixture-1", text,
                            _citations([(u, None) for u in urls]), country)


_FACTORIES: dict[str, Callable[[], Any]] = {
    "openai": OpenAIEngine,
    "anthropic": AnthropicEngine,
    "gemini": GeminiEngine,
    "perplexity": PerplexityEngine,
    "google_ai_overview": GoogleAIOverviewEngine,
    "deterministic": DeterministicEngine,
}


def build(engine: str) -> Engine:
    if engine not in _FACTORIES:
        raise ContractError(f"unknown engine {engine!r}")
    return _FACTORIES[engine]()


__all__ = ["AnthropicEngine", "COUNTRY_NAMES", "DEFAULT_COST_USD", "DEFAULT_MODELS", "DeterministicEngine",
           "Engine", "EngineError", "GeminiEngine", "GoogleAIOverviewEngine", "OpenAIEngine", "PerplexityEngine",
           "build", "configured", "cost_for", "model_for", "readiness"]

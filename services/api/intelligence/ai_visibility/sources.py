"""Data sources for AI visibility (the post's "tools needed").

Tenant-owned sources — the tenant's own accounts, read-only:

* Google Search Console (service account): queries, pages, URL inspection
  (index verdict, Google's canonical vs the declared one, robots state).
* Bing Webmaster Tools (API key): query stats and crawl issues (Bing feeds Copilot).
* Google Analytics 4 (service account): sessions and key events from AI referrers.
* PostHog (personal API key): AI-referred visitors, signups and demos (HogQL).
* Ahrefs / Semrush (API key): authority and referring domains of cited sites.

Aether-owned licensed data (operator credentials from the environment, metered):

* DataForSEO: backlinks summary (the AI Overview + People Also Ask feed is the
  ``google_ai_overview`` engine).
* SerpAPI: Google AI Overview and related questions, as an alternative vendor.

Tenant secrets go only to the credential broker under
``provider:{tenant}:ai_visibility:{source}``; the stored connection row holds
the non-secret configuration (site URL, property id, project id, host).
"""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import re
import time
import urllib.parse
from datetime import date, timedelta
from typing import Any, Callable, Optional

import httpx

from .contracts import SOURCES, normalize_domain
from .engines import EngineError
from .store import SourceSnapshotRepository, now_iso

TIMEOUT = httpx.Timeout(30.0, connect=10.0)
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
GOOGLE_TOKEN_URIS = frozenset({GOOGLE_TOKEN_URI, "https://accounts.google.com/o/oauth2/token"})
SCOPES = {"google_search_console": "https://www.googleapis.com/auth/webmasters.readonly",
          "ga4": "https://www.googleapis.com/auth/analytics.readonly"}
# Referrer hosts that mean "a person came from an AI answer".
AI_REFERRER_HOSTS = ("chatgpt.com", "chat.openai.com", "perplexity.ai", "claude.ai", "gemini.google.com",
                     "copilot.microsoft.com", "you.com", "phind.com", "poe.com", "meta.ai", "grok.com",
                     "chat.deepseek.com", "chat.mistral.ai")
REQUIRED_CONFIG = {"google_search_console": ("site_url",), "bing_webmaster": ("site_url",), "ga4": ("property_id",),
                   "posthog": ("project_id",), "ahrefs": (), "semrush": (), "dataforseo": (), "serpapi": ()}


class SourceError(EngineError):
    pass


def _raise(resp: httpx.Response) -> None:
    if resp.status_code in (401, 403):
        raise SourceError("source_auth_failed", status=resp.status_code)
    if resp.status_code == 429:
        raise SourceError("source_rate_limited", retryable=True, status=429)
    if resp.status_code >= 500:
        raise SourceError("source_unavailable", retryable=True, status=resp.status_code)
    if resp.status_code >= 400:
        raise SourceError("source_rejected", status=resp.status_code)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def google_assertion(account: dict[str, Any], scope: str, now: Optional[int] = None) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(now if now is not None else time.time())
    header = {"alg": "RS256", "typ": "JWT", **({"kid": account["private_key_id"]} if account.get("private_key_id") else {})}
    claims = {"iss": account["client_email"], "scope": scope, "aud": GOOGLE_TOKEN_URI,
              "iat": now, "exp": now + 3600}
    signing_input = (f"{_b64url(json.dumps(header, separators=(',', ':')).encode())}."
                     f"{_b64url(json.dumps(claims, separators=(',', ':')).encode())}")
    key = serialization.load_pem_private_key(account["private_key"].encode(), password=None)
    signature = key.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())  # type: ignore[union-attr]
    return f"{signing_input}.{_b64url(signature)}"


ClientFactory = Callable[[], httpx.AsyncClient]


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT)


class SourceClient:
    source_id = ""

    def __init__(self, secret: dict[str, str], config: dict[str, Any], *,
                 client_factory: ClientFactory = _client) -> None:
        self.secret = secret
        self.config = config
        self.client_factory = client_factory

    async def test(self) -> dict[str, Any]:
        raise NotImplementedError

    async def pull(self, **params: Any) -> dict[str, Any]:
        raise NotImplementedError


class _GoogleClient(SourceClient):
    async def _token(self, client: httpx.AsyncClient) -> str:
        try:
            account = json.loads(self.secret["service_account_json"])
            assertion = google_assertion(account, SCOPES[self.source_id])
        except (ValueError, KeyError, TypeError) as exc:
            raise SourceError("service_account_invalid") from exc
        # Always Google's own token endpoint: the key file's ``token_uri`` is
        # tenant-supplied and never chooses where a signed assertion is sent.
        resp = await client.post(GOOGLE_TOKEN_URI,
                                 data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                       "assertion": assertion})
        _raise(resp)
        token = resp.json().get("access_token")
        if not token:
            raise SourceError("source_auth_failed")
        return token


def _window(days: int) -> tuple[str, str]:
    end = date.today() - timedelta(days=2)  # Search data settles after ~2 days.
    return (end - timedelta(days=days - 1)).isoformat(), end.isoformat()


class SearchConsoleClient(_GoogleClient):
    source_id = "google_search_console"
    BASE = "https://searchconsole.googleapis.com"

    def _site(self) -> str:
        return urllib.parse.quote(self.config["site_url"], safe="")

    async def test(self) -> dict[str, Any]:
        async with self.client_factory() as client:
            token = await self._token(client)
            resp = await client.get(f"{self.BASE}/webmasters/v3/sites/{self._site()}",
                                    headers={"Authorization": f"Bearer {token}"})
            _raise(resp)
            return {"ok": True, "permission": resp.json().get("permissionLevel")}

    async def pull(self, *, days: int = 28, inspect_urls: tuple[str, ...] = (), row_limit: int = 500,
                   **_: Any) -> dict[str, Any]:
        start, end = _window(days)
        async with self.client_factory() as client:
            token = await self._token(client)
            auth = {"Authorization": f"Bearer {token}"}
            resp = await client.post(f"{self.BASE}/webmasters/v3/sites/{self._site()}/searchAnalytics/query",
                                     headers=auth, json={"startDate": start, "endDate": end,
                                                         "dimensions": ["query", "page"], "rowLimit": row_limit})
            _raise(resp)
            rows = [{"query": r["keys"][0], "page": r["keys"][1], "clicks": r.get("clicks", 0),
                     "impressions": r.get("impressions", 0), "position": r.get("position")}
                    for r in resp.json().get("rows") or []]
            inspections = []
            for url in inspect_urls[:20]:
                ir = await client.post(f"{self.BASE}/v1/urlInspection/index:inspect", headers=auth,
                                       json={"inspectionUrl": url, "siteUrl": self.config["site_url"]})
                _raise(ir)
                st = (ir.json().get("inspectionResult") or {}).get("indexStatusResult") or {}
                inspections.append({"url": url, "verdict": st.get("verdict"), "coverage": st.get("coverageState"),
                                    "google_canonical": st.get("googleCanonical"),
                                    "user_canonical": st.get("userCanonical"),
                                    "robots": st.get("robotsTxtState"), "fetch": st.get("pageFetchState"),
                                    "canonical_mismatch": bool(st.get("googleCanonical") and st.get("userCanonical")
                                                               and st["googleCanonical"] != st["userCanonical"])})
        return {"window": [start, end], "queries": rows, "inspections": inspections}


class BingWebmasterClient(SourceClient):
    source_id = "bing_webmaster"
    BASE = "https://ssl.bing.com/webmaster/api.svc/json"

    async def _get(self, client: httpx.AsyncClient, method: str) -> list[dict[str, Any]]:
        resp = await client.get(f"{self.BASE}/{method}", params={"siteUrl": self.config["site_url"],
                                                                 "apikey": self.secret["api_key"]})
        _raise(resp)
        return resp.json().get("d") or []

    async def test(self) -> dict[str, Any]:
        async with self.client_factory() as client:
            sites = await self._get(client, "GetUserSites")
        return {"ok": True, "sites": len(sites)}

    async def pull(self, **_: Any) -> dict[str, Any]:
        async with self.client_factory() as client:
            queries = await self._get(client, "GetQueryStats")
            issues = await self._get(client, "GetCrawlIssues")
        return {"queries": [{"query": q.get("Query"), "clicks": q.get("Clicks"), "impressions": q.get("Impressions"),
                             "position": q.get("AvgImpressionPosition")} for q in queries[:500]],
                "crawl_issues": [{"url": i.get("Url"), "issues": i.get("Issues"), "http": i.get("HttpCode")}
                                 for i in issues[:500]]}


class GA4Client(_GoogleClient):
    source_id = "ga4"
    BASE = "https://analyticsdata.googleapis.com/v1beta"

    async def _report(self, client: httpx.AsyncClient, token: str, body: dict[str, Any]) -> dict[str, Any]:
        resp = await client.post(f"{self.BASE}/properties/{self.config['property_id']}:runReport",
                                 headers={"Authorization": f"Bearer {token}"}, json=body)
        _raise(resp)
        return resp.json()

    async def test(self) -> dict[str, Any]:
        async with self.client_factory() as client:
            token = await self._token(client)
            await self._report(client, token, {"dateRanges": [{"startDate": "7daysAgo", "endDate": "today"}],
                                               "metrics": [{"name": "sessions"}], "limit": 1})
        return {"ok": True}

    async def pull(self, *, days: int = 28, **_: Any) -> dict[str, Any]:
        regex = "|".join(h.replace(".", r"\.") for h in AI_REFERRER_HOSTS)
        async with self.client_factory() as client:
            token = await self._token(client)
            body = await self._report(client, token, {
                "dateRanges": [{"startDate": f"{days}daysAgo", "endDate": "today"}],
                "dimensions": [{"name": "sessionSource"}, {"name": "landingPage"}],
                "metrics": [{"name": "sessions"}, {"name": "keyEvents"}, {"name": "totalRevenue"}],
                "dimensionFilter": {"filter": {"fieldName": "sessionSource",
                                               "stringFilter": {"matchType": "FULL_REGEXP", "value": f".*({regex}).*"}}},
                "limit": 1000})
        rows = []
        for r in body.get("rows") or []:
            dims = [d.get("value") for d in r.get("dimensionValues") or []]
            mets = [float(m.get("value") or 0) for m in r.get("metricValues") or []]
            rows.append({"source": dims[0], "landing_page": dims[1], "sessions": mets[0], "key_events": mets[1],
                         "revenue": mets[2]})
        return {"days": days, "rows": rows}


POSTHOG_HOSTS = frozenset({"us.posthog.com", "eu.posthog.com", "app.posthog.com"})
_POSTHOG_PROJECT = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class PostHogClient(SourceClient):
    source_id = "posthog"

    def _host(self) -> str:
        """PostHog Cloud only: a tenant-supplied host is never dialled.

        The API key is sent to this host, and the request leaves from inside
        the API, so an arbitrary host would be both a credential leak and an
        SSRF path into internal services.
        """
        raw = str(self.config.get("host") or "https://us.posthog.com").strip().rstrip("/")
        parsed = urllib.parse.urlparse(raw)
        if parsed.scheme != "https" or parsed.hostname not in POSTHOG_HOSTS or parsed.port not in (None, 443) \
                or parsed.path or parsed.query or parsed.username or parsed.password:
            raise SourceError("posthog_host_not_allowed")
        return f"https://{parsed.hostname}"

    def _project(self) -> str:
        project = str(self.config.get("project_id") or "")
        if not _POSTHOG_PROJECT.match(project):
            raise SourceError("posthog_project_id_invalid")
        return project

    async def _query(self, client: httpx.AsyncClient, hogql: str) -> dict[str, Any]:
        resp = await client.post(f"{self._host()}/api/projects/{self._project()}/query/",
                                 headers={"Authorization": f"Bearer {self.secret['api_key']}"},
                                 json={"query": {"kind": "HogQLQuery", "query": hogql}})
        _raise(resp)
        return resp.json()

    async def test(self) -> dict[str, Any]:
        async with self.client_factory() as client:
            await self._query(client, "SELECT 1")
        return {"ok": True}

    async def pull(self, *, days: int = 28, **_: Any) -> dict[str, Any]:
        days = max(1, min(365, int(days)))
        signup = _hogql_str(self.config.get("signup_event") or "signed_up")
        demo = _hogql_str(self.config.get("demo_event") or "demo_requested")
        hosts = ", ".join(_hogql_str(h) for h in AI_REFERRER_HOSTS)
        hogql = (
            "SELECT properties.$referring_domain AS ref, count(DISTINCT person_id) AS visitors, "
            f"countIf(event = {signup}) AS signups, countIf(event = {demo}) AS demos "
            f"FROM events WHERE timestamp > now() - INTERVAL {days} DAY "
            f"AND properties.$referring_domain IN ({hosts}) GROUP BY ref ORDER BY visitors DESC LIMIT 100")
        async with self.client_factory() as client:
            body = await self._query(client, hogql)
        return {"days": days, "rows": [{"referrer": r[0], "visitors": r[1], "signups": r[2], "demos": r[3]}
                                       for r in body.get("results") or []]}


def _hogql_str(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


class AhrefsClient(SourceClient):
    source_id = "ahrefs"
    BASE = "https://api.ahrefs.com/v3/site-explorer"

    async def _get(self, client: httpx.AsyncClient, path: str, target: str) -> dict[str, Any]:
        resp = await client.get(f"{self.BASE}/{path}", headers={"Authorization": f"Bearer {self.secret['api_key']}"},
                                params={"target": target, "date": date.today().isoformat(), "mode": "domain"})
        _raise(resp)
        return resp.json()

    async def test(self) -> dict[str, Any]:
        async with self.client_factory() as client:
            await self._get(client, "domain-rating", "ahrefs.com")
        return {"ok": True}

    async def pull(self, *, domains: tuple[str, ...] = (), **_: Any) -> dict[str, Any]:
        out = {}
        async with self.client_factory() as client:
            for d in domains[:50]:
                dr = (await self._get(client, "domain-rating", d)).get("domain_rating") or {}
                bl = (await self._get(client, "backlinks-stats", d)).get("metrics") or {}
                out[normalize_domain(d)] = {"authority": dr.get("domain_rating"), "backlinks": bl.get("live"),
                                            "referring_domains": bl.get("live_refdomains")}
        return {"domains": out}


class SemrushClient(SourceClient):
    source_id = "semrush"
    BASE = "https://api.semrush.com/analytics/v1/"

    async def _overview(self, client: httpx.AsyncClient, target: str) -> dict[str, Any]:
        resp = await client.get(self.BASE, params={"key": self.secret["api_key"], "type": "backlinks_overview",
                                                   "target": target, "target_type": "root_domain",
                                                   "export_columns": "ascore,total,domains_num"})
        _raise(resp)
        if resp.text.startswith("ERROR"):
            raise SourceError("source_rejected")
        rows = list(csv.DictReader(io.StringIO(resp.text), delimiter=";"))
        return rows[0] if rows else {}

    async def test(self) -> dict[str, Any]:
        async with self.client_factory() as client:
            await self._overview(client, "semrush.com")
        return {"ok": True}

    async def pull(self, *, domains: tuple[str, ...] = (), **_: Any) -> dict[str, Any]:
        out = {}
        async with self.client_factory() as client:
            for d in domains[:50]:
                row = await self._overview(client, d)
                out[normalize_domain(d)] = {"authority": _num(row.get("ascore")), "backlinks": _num(row.get("total")),
                                            "referring_domains": _num(row.get("domains_num"))}
        return {"domains": out}


def _num(v: Any) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class DataForSEOClient(SourceClient):
    source_id = "dataforseo"
    BASE = "https://api.dataforseo.com/v3"

    def _auth(self) -> tuple[str, str]:
        return self.secret["username"], self.secret["token"]

    async def test(self) -> dict[str, Any]:
        async with self.client_factory() as client:
            resp = await client.get(f"{self.BASE}/appendix/user_data", auth=self._auth())
            _raise(resp)
        return {"ok": True}

    async def pull(self, *, domains: tuple[str, ...] = (), **_: Any) -> dict[str, Any]:
        out = {}
        async with self.client_factory() as client:
            for d in domains[:50]:
                resp = await client.post(f"{self.BASE}/backlinks/summary/live", auth=self._auth(),
                                         json=[{"target": normalize_domain(d)}])
                _raise(resp)
                result = (((resp.json().get("tasks") or [{}])[0].get("result")) or [{}])[0] or {}
                out[normalize_domain(d)] = {"authority": result.get("rank"), "backlinks": result.get("backlinks"),
                                            "referring_domains": result.get("referring_domains")}
        return {"domains": out}


class SerpApiClient(SourceClient):
    source_id = "serpapi"

    async def test(self) -> dict[str, Any]:
        async with self.client_factory() as client:
            resp = await client.get("https://serpapi.com/account.json", params={"api_key": self.secret["api_key"]})
            _raise(resp)
        return {"ok": True}

    async def pull(self, *, questions: tuple[str, ...] = (), country: str = "US", **_: Any) -> dict[str, Any]:
        out = []
        async with self.client_factory() as client:
            for q in questions[:50]:
                resp = await client.get("https://serpapi.com/search.json", params={
                    "engine": "google", "q": q, "gl": country.lower(), "hl": "en", "api_key": self.secret["api_key"]})
                _raise(resp)
                body = resp.json()
                ov = body.get("ai_overview") or {}
                text = " ".join(" ".join([b.get("snippet") or "", *(i.get("snippet") or "" for i in b.get("list") or [])])
                                for b in ov.get("text_blocks") or []).strip()
                out.append({"question": q, "country": country, "ai_overview": text,
                            "references": [{"url": r.get("link"), "title": r.get("title")}
                                           for r in ov.get("references") or []],
                            "related_questions": [r.get("question") for r in body.get("related_questions") or []]})
        return {"results": out}


CLIENTS: dict[str, type[SourceClient]] = {c.source_id: c for c in (
    SearchConsoleClient, BingWebmasterClient, GA4Client, PostHogClient, AhrefsClient, SemrushClient,
    DataForSEOClient, SerpApiClient)}
assert set(CLIENTS) == set(SOURCES), "every vocabulary source needs a client"


# ---------------------------------------------------------------- credentials

def _identity(source: str) -> str:
    return f"ai_visibility:{source}"


def operator_secret(source: str) -> Optional[dict[str, str]]:
    """Aether-owned licensed sources read operator credentials from the environment."""
    if source == "dataforseo":
        login, password = os.getenv("DATAFORSEO_LOGIN", ""), os.getenv("DATAFORSEO_PASSWORD", "")
        return {"username": login, "token": password} if login and password else None
    if source == "serpapi":
        key = os.getenv("SERPAPI_API_KEY", "")
        return {"api_key": key} if key else None
    return None


def _to_credential(source: str, secret: dict[str, str]):
    from shared.credentials.types import ApiKeyCredential, ServiceAccountCredential, UsernameTokenCredential

    kind = SOURCES[source]["credential_type"]
    if kind == "service_account":
        try:
            account = json.loads(secret.get("service_account_json") or "")
        except ValueError as exc:
            raise SourceError("service_account_invalid") from exc
        if not isinstance(account, dict) or not account.get("client_email") or not account.get("private_key"):
            raise SourceError("service_account_invalid")
        if account.get("token_uri") and account["token_uri"] not in GOOGLE_TOKEN_URIS:
            raise SourceError("service_account_token_uri_not_allowed")
        return ServiceAccountCredential(service_account_json=secret["service_account_json"],
                                        client_email=account["client_email"])
    if kind == "username_token":
        return UsernameTokenCredential(username=secret["username"], token=secret["token"])
    if not secret.get("api_key"):
        raise SourceError("api_key_required")
    return ApiKeyCredential(api_key=secret["api_key"])


def _from_credential(cred: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in ("api_key", "service_account_json", "token"):
        value = getattr(cred, name, None)
        if value is not None:
            out[name] = value.get_secret_value()
    if getattr(cred, "username", None):
        out["username"] = cred.username
    return out


class SourceService:
    """Connect, test, pull and disconnect sources for one tenant."""

    def __init__(self, *, broker: Any = None, repo: Optional[SourceSnapshotRepository] = None,
                 client_factory: ClientFactory = _client) -> None:
        if broker is None:
            from connectors.provider_runtime.credential_broker import credential_broker as broker
        self.broker = broker
        self.repo = repo or SourceSnapshotRepository()
        self.client_factory = client_factory

    def _row_id(self, source: str) -> str:
        return f"src_{source}"

    async def status(self, tenant_id: str) -> list[dict[str, Any]]:
        rows = {r.get("source"): r for r in await self.repo.list(tenant_id, limit=50)}
        out = []
        for sid, spec in SOURCES.items():
            row = rows.get(sid) or {}
            connected = bool(operator_secret(sid)) if spec["owner"] == "aether" else bool(row.get("connected"))
            out.append({"source": sid, "label": spec["label"], "owner": spec["owner"], "purpose": spec["purpose"],
                        "connected": connected, "config": row.get("config") or {}, "last_pull": row.get("pulled_at"),
                        "last_error": row.get("last_error")})
        return out

    async def connect(self, tenant_id: str, source: str, secret: dict[str, str], config: dict[str, Any]) -> dict[str, Any]:
        spec = SOURCES.get(source)
        if spec is None:
            raise SourceError("unknown_source")
        if spec["owner"] != "tenant":
            raise SourceError("operator_source_not_connectable")
        missing = [k for k in REQUIRED_CONFIG[source] if not str(config.get(k) or "").strip()]
        if missing:
            raise SourceError("config_missing:" + ",".join(missing))
        cred = _to_credential(source, secret)
        client = CLIENTS[source](_from_credential(cred), config, client_factory=self.client_factory)
        test = await client.test()  # never store a credential that does not work
        ref = self.broker.provider_ref(tenant_id, _identity(source))
        await self.broker.store(tenant_id, ref, cred)
        safe_config = {k: v for k, v in config.items() if k in (*REQUIRED_CONFIG[source], "host", "signup_event",
                                                                 "demo_event")}
        return await self.repo.put(tenant_id, self._row_id(source), {
            "source": source, "connected": True, "config": safe_config, "connected_at": now_iso(), "test": test})

    async def disconnect(self, tenant_id: str, source: str) -> bool:
        if source not in SOURCES or SOURCES[source]["owner"] != "tenant":
            raise SourceError("unknown_source")
        await self.broker.delete(tenant_id, self.broker.provider_ref(tenant_id, _identity(source)))
        row = await self.repo.get(tenant_id, self._row_id(source))
        if row is None:
            return False
        await self.repo.put(tenant_id, self._row_id(source), {"source": source, "connected": False,
                                                              "disconnected_at": now_iso()})
        return True

    async def client_for(self, tenant_id: str, source: str) -> SourceClient:
        spec = SOURCES.get(source)
        if spec is None:
            raise SourceError("unknown_source")
        if spec["owner"] == "aether":
            secret = operator_secret(source)
            if not secret:
                raise SourceError("source_not_configured")
            return CLIENTS[source](secret, {}, client_factory=self.client_factory)
        row = await self.repo.get(tenant_id, self._row_id(source))
        if not row or not row.get("connected"):
            raise SourceError("source_not_connected")
        cred = await self.broker.reveal(tenant_id, self.broker.provider_ref(tenant_id, _identity(source)))
        if cred is None:
            raise SourceError("source_not_connected")
        return CLIENTS[source](_from_credential(cred), row.get("config") or {}, client_factory=self.client_factory)

    async def pull(self, tenant_id: str, source: str, **params: Any) -> dict[str, Any]:
        client = await self.client_for(tenant_id, source)
        row = await self.repo.get(tenant_id, self._row_id(source)) or {"source": source,
                                                                        "connected": SOURCES[source]["owner"] == "aether"}
        try:
            data = await client.pull(**params)
        except EngineError as exc:
            await self.repo.put(tenant_id, self._row_id(source), {**row, "last_error": exc.code})
            raise
        saved = await self.repo.put(tenant_id, self._row_id(source), {**row, "snapshot": data, "pulled_at": now_iso(),
                                                                      "last_error": None})
        return saved

    async def snapshot(self, tenant_id: str, source: str) -> Optional[dict[str, Any]]:
        row = await self.repo.get(tenant_id, self._row_id(source))
        return (row or {}).get("snapshot")

    async def authority(self, tenant_id: str) -> dict[str, float]:
        """Best-known authority per domain from whichever backlink source has data."""
        out: dict[str, float] = {}
        for source in ("ahrefs", "semrush", "dataforseo"):
            snap = await self.snapshot(tenant_id, source) or {}
            for domain, m in (snap.get("domains") or {}).items():
                if m.get("authority") is not None and domain not in out:
                    out[domain] = float(m["authority"])
        return out


__all__ = ["AI_REFERRER_HOSTS", "CLIENTS", "SourceClient", "SourceError", "SourceService", "google_assertion",
           "operator_secret"]

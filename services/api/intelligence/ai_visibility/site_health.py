"""Can answer engines read the tenant's site? (the post's "site checks").

Reads only public pages of a site the tenant registered, through the SSRF-safe
``send_public_request`` (public addresses only, every redirect hop
re-validated). Checks:

* ``robots.txt`` rules for every AI crawler in the vocabulary, per key path;
* edge blocking: the same page fetched as a browser and as each AI crawler
  user agent (403/429/503 or a challenge page only for the crawler);
* content without JavaScript: the raw HTML must carry the page's words and the
  tenant's facts (price, limits), not an empty app shell;
* canonical, ``noindex``, dead URLs and redirect chains on key paths;
* ``sitemap.xml`` and ``llms.txt``;
* machine-readable pricing (JSON-LD ``Offer`` with a price) on the pricing page.

The crawler user-agent fetch says who it is in its own user agent; it is a
measurement, never an attempt to evade the site's controls.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Iterable, Optional

from .contracts import AI_CRAWLERS, BrandFact, fact_search, normalize_domain

BROWSER_UA = "Mozilla/5.0 (compatible; AetherSiteCheck/1.0; +https://aether.dev/site-check)"
MAX_HOPS = 5
MAX_BODY = 2_000_000
MIN_TEXT_CHARS = 400
# The crawlers that decide whether a page can be cited at answer time.
EDGE_PROBE_TOKENS = ("GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-User",
                     "PerplexityBot", "Perplexity-User", "Google-Extended")


@dataclass
class Fetched:
    url: str
    status: int
    headers: dict[str, str]
    text: str
    hops: list[str] = field(default_factory=list)
    error: Optional[str] = None


Fetch = Callable[[str, dict[str, str]], Awaitable[Fetched]]


async def public_fetch(url: str, headers: dict[str, str]) -> Fetched:
    """Follow redirects by hand (to count hops); every hop goes through the SSRF guard."""
    from shared.security.ssrf import UnsafeDestinationError, send_public_request

    hops: list[str] = []
    current = url
    for _ in range(MAX_HOPS + 1):
        try:
            resp = await send_public_request("GET", current, headers={"Accept-Encoding": "identity", **headers},
                                             timeout=15.0, max_redirects=0, max_body_bytes=MAX_BODY)
        except UnsafeDestinationError as exc:
            return Fetched(current, 0, {}, "", hops, error=f"unsafe_destination:{type(exc).__name__}")
        except Exception as exc:  # network errors are findings, not crashes
            return Fetched(current, 0, {}, "", hops, error=f"fetch_failed:{type(exc).__name__}")
        location = resp.headers.get("location")
        if resp.status_code in (301, 302, 303, 307, 308) and location:
            hops.append(current)
            current = urllib.parse.urljoin(current, location)
            continue
        return Fetched(current, resp.status_code, {k.lower(): v for k, v in resp.headers.items()},
                       resp.text[:MAX_BODY], hops)
    return Fetched(current, 0, {}, "", hops, error="too_many_redirects")


# ---------------------------------------------------------------- robots.txt

def parse_robots(text: str) -> tuple[dict[str, list[tuple[str, str]]], list[str]]:
    """``({agent_lower: [(allow|disallow, path)]}, sitemaps)``; groups share consecutive user-agents."""
    groups: dict[str, list[tuple[str, str]]] = {}
    sitemaps: list[str] = []
    agents: list[str] = []
    in_rules = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (p.strip() for p in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower())
            for a in agents:
                groups.setdefault(a, [])
        elif key in ("allow", "disallow"):
            in_rules = True
            for a in agents:
                groups.setdefault(a, []).append((key, value))
        elif key == "sitemap":
            sitemaps.append(value)
    return groups, sitemaps


def _rule_matches(pattern: str, path: str) -> bool:
    """RFC 9309 path match: ``*`` is any run of characters, a trailing ``$`` anchors the end.

    Matched greedily left to right with ``str.find`` (linear in the path for
    each pattern piece), never with a regular expression, so a site's
    ``robots.txt`` cannot make the check backtrack.
    """
    if not pattern:
        return False
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    parts = pattern.split("*")
    if len(parts) == 1:
        return path == pattern if anchored else path.startswith(pattern)
    first, *middle, last = parts
    if not path.startswith(first):
        return False
    pos = len(first)
    for part in middle:
        if not part:
            continue
        found = path.find(part, pos)
        if found < 0:
            return False
        pos = found + len(part)
    if anchored:
        return path.endswith(last) and len(path) - len(last) >= pos
    return path.find(last, pos) >= 0


def robots_allows(groups: dict[str, list[tuple[str, str]]], token: str, path: str) -> bool:
    """RFC 9309: the most specific matching group, then the longest matching rule; allow wins ties."""
    rules = groups.get(token.lower())
    if rules is None:
        rules = groups.get("*", [])
    best: Optional[tuple[int, bool]] = None
    for kind, pattern in rules:
        if kind == "disallow" and pattern == "":
            continue
        if _rule_matches(pattern, path):
            cand = (len(pattern), kind == "allow")
            if best is None or cand[0] > best[0] or (cand[0] == best[0] and cand[1]):
                best = cand
    return True if best is None else best[1]


# --------------------------------------------------------------------- HTML

# Every HTML pattern stops at the next ``<``, so a match attempt never crosses
# into the next tag: on malformed pages (thousands of unclosed ``<``) each
# character is scanned a bounded number of times, never once per ``<``.
_RAW_OPEN = re.compile(r"<(script|style|noscript|template)\b[^<>]*>", re.I)
_TAG = re.compile(r"<[^<>]*>")
_WS = re.compile(r"\s+")
_LDJSON_OPEN = re.compile(r"<script\b[^<>]*\btype\s*=\s*[\"']application/ld\+json[\"'][^<>]*>", re.I)
_CANONICAL = re.compile(r"<link\b[^<>]*\brel\s*=\s*[\"']canonical[\"'][^<>]*>", re.I)
_HREF = re.compile(r"href=[\"']([^\"']+)[\"']", re.I)
# Bounded tag length: a page full of unterminated ``<meta`` cannot make the scan quadratic.
_META = re.compile(r"<meta\b([^<>]{0,2000})>", re.I)
_ATTR = re.compile(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
_ROBOTS_META_NAMES = {"robots", "googlebot"}
_CHALLENGE = re.compile(r"(cf-chl|challenge-platform|just a moment\.\.\.|attention required|captcha)", re.I)


def _raw_elements(html: str, opener: re.Pattern[str]) -> Iterable[tuple[int, int, int, int]]:
    """``(start, content_start, content_end, end)`` of each raw-text element, in one pass.

    The closing tag is found with ``str.find``; an element left open runs to
    the end of the page (as a browser reads it), which also ends the scan.
    """
    lower: Optional[str] = None
    pos = 0
    while True:
        m = opener.search(html, pos)
        if not m:
            return
        name = (m.group(1) if opener.groups else "script").lower()
        if lower is None:
            lower = html.lower()
        close = lower.find("</" + name, m.end())
        if close < 0:
            yield m.start(), m.end(), len(html), len(html)
            return
        gt = html.find(">", close)
        end = len(html) if gt < 0 else gt + 1
        yield m.start(), m.end(), close, end
        pos = end


def visible_text(html: str) -> str:
    parts, pos = [], 0
    for start, _cs, _ce, end in _raw_elements(html, _RAW_OPEN):
        parts.append(html[pos:start])
        pos = end
    parts.append(html[pos:])
    return _WS.sub(" ", _TAG.sub(" ", " ".join(parts))).strip()


def json_ld(html: str) -> list[Any]:
    out: list[Any] = []
    for _start, content_start, content_end, _end in _raw_elements(html, _LDJSON_OPEN):
        try:
            out.append(json.loads(html[content_start:content_end].strip()))
        except ValueError:
            continue
    return out


def _walk(node: Any) -> Iterable[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def has_machine_readable_price(blocks: list[Any]) -> bool:
    for node in (n for b in blocks for n in _walk(b)):
        types = node.get("@type")
        types = types if isinstance(types, list) else [types]
        if any(t in ("Offer", "AggregateOffer", "PriceSpecification", "UnitPriceSpecification") for t in types):
            if any(k in node for k in ("price", "lowPrice", "priceSpecification")):
                return True
    return False


def canonical_of(html: str) -> Optional[str]:
    tag = _CANONICAL.search(html)
    if not tag:
        return None
    href = _HREF.search(tag.group(0))
    return href.group(1) if href else None


def robots_meta(html: str) -> list[str]:
    """The ``content`` of every robots / googlebot ``<meta>`` tag, whatever the attribute order."""
    out = []
    for tag in _META.findall(html):
        attrs = {m.group(1).lower(): next(v for v in m.group(2, 3, 4) if v is not None) for m in _ATTR.finditer(tag)}
        if attrs.get("name", "").strip().lower() in _ROBOTS_META_NAMES and attrs.get("content"):
            out.append(attrs["content"])
    return out


def is_noindex(html: str, headers: dict[str, str]) -> bool:
    meta = " ".join(robots_meta(html)).lower()
    return "noindex" in meta or "noindex" in headers.get("x-robots-tag", "").lower()


def looks_blocked(resp: Fetched) -> bool:
    if resp.status in (401, 403, 406, 429, 503) or resp.status == 0:
        return True
    if "cf-mitigated" in resp.headers:
        return True
    return bool(_CHALLENGE.search(resp.text[:5000])) and len(visible_text(resp.text)) < MIN_TEXT_CHARS


# ------------------------------------------------------------------ checker

def _finding(kind: str, severity: str, url: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"kind": kind, "severity": severity, "url": url, "detail": detail, **extra}


def _ua(token: str) -> str:
    return f"Mozilla/5.0 (compatible; {token}; measured-by AetherSiteCheck)"


async def check_site(base_url: str, *, fetch: Fetch = public_fetch, key_paths: Iterable[str] = ("/",),
                     pricing_path: Optional[str] = "/pricing", facts: Iterable[BrandFact] = (),
                     edge_tokens: Iterable[str] = EDGE_PROBE_TOKENS) -> dict[str, Any]:
    parsed = urllib.parse.urlsplit(base_url if "://" in base_url else f"https://{base_url}")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("site must be an http(s) URL")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    paths = list(dict.fromkeys([*(p if p.startswith("/") else "/" + p for p in key_paths),
                                *([pricing_path] if pricing_path else [])]))
    findings: list[dict[str, Any]] = []
    crawlers: dict[str, dict[str, Any]] = {}

    robots = await fetch(origin + "/robots.txt", {"User-Agent": BROWSER_UA})
    groups, sitemaps = parse_robots(robots.text if robots.status == 200 else "")
    for c in AI_CRAWLERS:
        blocked = [p for p in paths if not robots_allows(groups, c["token"], p)]
        crawlers[c["token"]] = {**c, "robots_blocked_paths": blocked, "edge": None}
        if blocked:
            findings.append(_finding("robots_blocks_ai_crawler", "high" if c["purpose"] != "training" else "info",
                                     origin + "/robots.txt", f"{c['token']} is disallowed on {', '.join(blocked)}",
                                     crawler=c["token"], purpose=c["purpose"]))

    pages: dict[str, dict[str, Any]] = {}
    fact_list = list(facts)
    for path in paths:
        url = origin + path
        page = await fetch(url, {"User-Agent": BROWSER_UA})
        text = visible_text(page.text)
        blocks = json_ld(page.text)
        info = {"status": page.status, "final_url": page.url, "hops": len(page.hops), "text_chars": len(text),
                "json_ld": len(blocks), "error": page.error}
        pages[path] = info
        if page.status == 0 or page.status >= 400:
            findings.append(_finding("dead_url", "high", url, f"returned {page.status or page.error}"))
            continue
        if len(page.hops) >= 2:
            findings.append(_finding("redirect_chain", "medium", url, f"{len(page.hops)} redirects before the page",
                                     chain=[*page.hops, page.url]))
        if is_noindex(page.text, page.headers):
            findings.append(_finding("noindex", "high", url, "the page asks not to be indexed"))
        canonical = canonical_of(page.text)
        if canonical:
            target = urllib.parse.urljoin(page.url, canonical)
            if normalize_domain(target) != normalize_domain(page.url):
                findings.append(_finding("broken_canonical", "high", url, f"canonical points to another host: {target}"))
            elif target.rstrip("/") != page.url.rstrip("/"):
                probe = await fetch(target, {"User-Agent": BROWSER_UA})
                if probe.status == 0 or probe.status >= 400:
                    findings.append(_finding("broken_canonical", "high", url, f"canonical {target} returns {probe.status}"))
        if len(text) < MIN_TEXT_CHARS:
            findings.append(_finding("content_requires_javascript", "high", url,
                                     f"only {len(text)} characters of text without JavaScript"))
        missing = [f.fact_id for f in fact_list
                   if f.patterns and not any(fact_search(p, text) for p in f.patterns)]
        if missing and (path == pricing_path or path == "/"):
            findings.append(_finding("facts_missing_without_javascript", "medium", url,
                                     "facts not present in the server-rendered HTML", facts=missing))
        if not blocks:
            findings.append(_finding("missing_structured_data", "low", url, "no JSON-LD on the page"))
        if path == pricing_path and not has_machine_readable_price(blocks):
            findings.append(_finding("pricing_not_machine_readable", "medium", url,
                                     "no JSON-LD Offer with a price on the pricing page"))

        if path == paths[0] and page.status == 200:
            for token in edge_tokens:
                as_bot = await fetch(url, {"User-Agent": _ua(token)})
                blocked = looks_blocked(as_bot)
                if token in crawlers:
                    crawlers[token]["edge"] = {"status": as_bot.status, "blocked": blocked, "url": url}
                if blocked:
                    # A training-only crawler blocked at the edge is usually an
                    # intentional opt-out, as in robots.txt: informational.
                    purpose = (crawlers.get(token) or {}).get("purpose")
                    findings.append(_finding("edge_blocks_ai_crawler", "info" if purpose == "training" else "high",
                                             url, f"{token} gets {as_bot.status or as_bot.error} where a browser gets 200",
                                             crawler=token, cdn=_cdn(as_bot.headers), purpose=purpose))

    if not sitemaps:
        sm = await fetch(origin + "/sitemap.xml", {"User-Agent": BROWSER_UA})
        if sm.status != 200 or "<urlset" not in sm.text and "<sitemapindex" not in sm.text:
            findings.append(_finding("missing_sitemap", "medium", origin + "/sitemap.xml", "no sitemap found"))
    llms = await fetch(origin + "/llms.txt", {"User-Agent": BROWSER_UA})
    if llms.status != 200 or not llms.text.strip() or llms.text.lstrip().startswith("<"):
        findings.append(_finding("missing_llms_txt", "low", origin + "/llms.txt", "no llms.txt index for agents"))

    severity_rank = {"high": 0, "medium": 1, "low": 2, "info": 3}
    findings.sort(key=lambda f: (severity_rank.get(f["severity"], 9), f["kind"], f["url"]))
    return {"site": origin, "pages": pages, "crawlers": crawlers, "findings": findings,
            "robots_present": robots.status == 200, "sitemaps": sitemaps,
            "counts": {k: sum(1 for f in findings if f["severity"] == k) for k in severity_rank}}


def _cdn(headers: dict[str, str]) -> Optional[str]:
    server = headers.get("server", "").lower()
    if "cloudflare" in server or "cf-ray" in headers:
        return "cloudflare"
    if "akamai" in server or "x-akamai-transformed" in headers:
        return "akamai"
    if "x-amz-cf-id" in headers:
        return "cloudfront"
    if "x-vercel-id" in headers:
        return "vercel"
    if "x-served-by" in headers and "fastly" in headers.get("via", "").lower():
        return "fastly"
    return None


__all__ = ["BROWSER_UA", "Fetched", "canonical_of", "check_site", "has_machine_readable_price", "is_noindex",
           "json_ld", "looks_blocked", "parse_robots", "public_fetch", "robots_allows", "visible_text"]

"""The renderer: decoders, language detection and the three-layer view (WO-15 3.4).

The three layers are never merged:

* ``source_evidence`` — what was captured: digest, kind, decode state,
  reason and fingerprint. The bytes themselves come only from the audited
  payload open.
* ``decoded_content`` — what deterministic decoders recover (base64, hex,
  URL encoding, gzip, deflate, an unverified JWT, and the MCP / A2A / OTel
  envelopes), plus detected language and any literal translation. Decoded
  content inherits the body's access, retention and erasure.
* ``interpretation`` — labelled, derived statements (method, confidence,
  evidence). Never written back into the other two layers.

A decoder never guesses: each step either succeeds exactly or the chain stops,
and the stop reason is reported.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import unicodedata
import zlib
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import unquote_to_bytes

from shared.agent_communication.contracts import structural_fingerprint

MAX_DECODE_DEPTH = 4
MAX_DECODED_BYTES = 1024 * 1024
LANGUAGE_METHOD = "stopword_script_profile-1"
MIN_LANGUAGE_CONFIDENCE = 0.5

# ── Decoders ─────────────────────────────────────────────────────────────────

_JWT = re.compile(r"^[A-Za-z0-9_-]{2,}\.[A-Za-z0-9_-]{2,}\.[A-Za-z0-9_-]*$")
_URL_ESCAPE = re.compile(r"%[0-9A-Fa-f]{2}")


@dataclass(frozen=True)
class Decoded:
    data: bytes
    chain: tuple[str, ...]
    text: Optional[str]
    stop_reason: Optional[str] = None
    structured: Optional[Any] = None
    extracted_from: Optional[str] = None
    notes: tuple[str, ...] = field(default_factory=tuple)


def _b64(text: str) -> Optional[bytes]:
    """Exact Base64: the standard alphabet, else the URL-safe one; never a lossy mix.

    Validation is strict, so a URL-safe body is never half-decoded by the
    standard alphabet silently dropping ``-`` and ``_``."""
    padded = text + "=" * (-len(text) % 4)
    try:
        raw = padded.encode("ascii")
    except UnicodeEncodeError:
        return None
    for alphabet in (raw, raw.translate(bytes.maketrans(b"-_", b"+/"))):
        try:
            return base64.b64decode(alphabet, validate=True)
        except (binascii.Error, ValueError):
            continue
    return None


def _as_text(data: bytes) -> Optional[str]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if any(unicodedata.category(c) == "Cc" and c not in "\n\r\t" for c in text):
        return None
    return text


def _bounded_inflate(data: bytes, *, wbits: int) -> Optional[bytes]:
    """Inflate at most ``MAX_DECODED_BYTES + 1`` bytes, never the whole bomb.

    The output is capped while decompressing, so a small compressed body that
    expands to gigabytes costs one bounded buffer. A result longer than
    ``MAX_DECODED_BYTES`` is reported as too large by the caller; a stream that
    ends early or is corrupt stops the chain (None).

    A gzip body may hold several members back to back; each is inflated in
    turn under the same total cap. Bytes left after the last stream that are
    not another gzip member also stop the chain, so a partial decode is never
    reported as the whole body.
    """
    out = b""
    remaining = data
    while True:
        inflater = zlib.decompressobj(wbits=wbits)
        try:
            out += inflater.decompress(remaining, MAX_DECODED_BYTES + 1 - len(out))
        except zlib.error:
            return None
        if len(out) > MAX_DECODED_BYTES:
            return out
        if not inflater.eof:  # truncated (the cap returned above)
            return None
        remaining = inflater.unused_data
        if not remaining:
            return out
        if wbits != 31 or remaining[:2] != b"\x1f\x8b":
            return None


def _step(data: bytes) -> Optional[tuple[str, bytes]]:
    """One exact decoding step, or None when nothing applies."""
    if data[:2] == b"\x1f\x8b":
        out = _bounded_inflate(data, wbits=31)
        return None if out is None else ("gzip", out)
    if data[:1] == b"\x78" and len(data) > 2 and data[1] in (0x01, 0x5E, 0x9C, 0xDA):
        out = _bounded_inflate(data, wbits=15)
        return None if out is None else ("deflate", out)
    text = _as_text(data)
    if text is None:
        return None
    stripped = text.strip()
    if _JWT.match(stripped):
        head, body, _sig = stripped.split(".")
        parts = [_b64(head), _b64(body)]
        if all(p is not None for p in parts):
            try:
                decoded = {"header": json.loads(parts[0]), "payload": json.loads(parts[1]),
                           "signature_verified": False}
            except (ValueError, UnicodeDecodeError):
                return None
            return "jwt_unverified", json.dumps(decoded, ensure_ascii=False, sort_keys=True).encode("utf-8")
    shape = structural_fingerprint(data).shape
    if shape == "hex_like":
        try:
            return "hex", bytes.fromhex(stripped.removeprefix("0x"))
        except ValueError:
            return None
    if shape == "base64_like":
        raw = _b64(stripped)
        return ("base64", raw) if raw is not None else None
    if _URL_ESCAPE.search(stripped) and " " not in stripped:
        # Escapes decode straight to bytes: a non-UTF-8 byte (gzip, binary)
        # must reach the next decoder intact, never as U+FFFD.
        unquoted = unquote_to_bytes(stripped)
        if unquoted != stripped.encode("utf-8"):
            return "url", unquoted
    return None


def _texts_from(value: Any, out: list[str], *, all_strings: bool = False) -> None:
    if isinstance(value, dict):
        if isinstance(value.get("text"), str):
            out.append(value["text"])
        for key, item in value.items():
            if key == "text":
                continue
            if all_strings or key in ("content", "parts", "messages", "result", "params", "message"):
                _texts_from(item, out, all_strings=all_strings)
            elif key == "arguments":
                _texts_from(item, out, all_strings=True)
    elif isinstance(value, list):
        for item in value:
            _texts_from(item, out, all_strings=all_strings)
    elif isinstance(value, str) and value.strip():
        out.append(value)


def _envelope_text(data: Any) -> Optional[tuple[str, str]]:
    """Visible text inside an MCP JSON-RPC, A2A or OTel GenAI message body."""
    if isinstance(data, dict) and data.get("jsonrpc") == "2.0":
        texts: list[str] = []
        method = data.get("method") or ""
        _texts_from(data.get("params") if "params" in data else data.get("result"), texts)
        name = "a2a_task" if method.startswith(("message/", "tasks/")) else "mcp_jsonrpc"
        return (name, "\n".join(texts)) if texts else None
    if isinstance(data, list) and data and all(isinstance(m, dict) and "role" in m for m in data):
        texts = []
        _texts_from(data, texts)
        return ("otel_genai_span", "\n".join(texts)) if texts else None
    return None


def decode(body: bytes) -> Decoded:
    chain: list[str] = []
    data = body
    stop: Optional[str] = None
    for _ in range(MAX_DECODE_DEPTH):
        step = _step(data)
        if step is None:
            break
        name, data = step
        chain.append(name)
        if len(data) > MAX_DECODED_BYTES:
            return Decoded(data=b"", chain=tuple(chain), text=None, stop_reason="decoded_size_limit")
    else:
        stop = "decode_depth_limit"
    text = _as_text(data)
    structured = None
    extracted_from = None
    if text is not None:
        try:
            structured = json.loads(text)
        except ValueError:
            structured = None
        envelope = _envelope_text(structured) if structured is not None else None
        if envelope is not None:
            extracted_from, text = envelope
    elif stop is None:
        stop = "unknown_encoding" if not chain else "decoder_failed"
    return Decoded(data=data, chain=tuple(chain), text=text, stop_reason=stop, structured=structured,
                   extracted_from=extracted_from)


# ── Language detection ───────────────────────────────────────────────────────

_STOPWORDS: dict[str, frozenset[str]] = {
    "en": frozenset("the and of to is in that it for you with on are be this was have not as at".split()),
    "es": frozenset("el la de que y en los se del las un por con no una para es al lo como".split()),
    "fr": frozenset("le la les de des et est un une que pour pas dans en du au il vous sur avec".split()),
    "de": frozenset("der die das und ist nicht ein eine zu den mit von sie es ich auf für dem".split()),
    "it": frozenset("il la di che e un una per non sono in del della con le gli è anche".split()),
    "pt": frozenset("o a de que e do da em um uma para com não os as por se mais".split()),
    "nl": frozenset("de het een en van is dat niet op te zijn voor met die ik je".split()),
    "sv": frozenset("och att det är som en på för med inte av till den har jag".split()),
    "pl": frozenset("i w nie na że się to jest z do jak co ale po tak".split()),
    "tr": frozenset("ve bir bu da de için ile ne çok ama gibi daha olarak var".split()),
    "id": frozenset("dan yang di ke dari ini itu untuk dengan tidak ada akan saya".split()),
}
_SCRIPTS = (
    ("ko", re.compile(r"[가-힯]")),
    ("ja", re.compile(r"[぀-ヿ]")),
    ("zh", re.compile(r"[一-鿿]")),
    ("ru", re.compile(r"[Ѐ-ӿ]")),
    ("ar", re.compile(r"[؀-ۿ]")),
    ("he", re.compile(r"[֐-׿]")),
    ("el", re.compile(r"[Ͱ-Ͽ]")),
    ("hi", re.compile(r"[ऀ-ॿ]")),
    ("th", re.compile(r"[฀-๿]")),
)
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_WEIGHT = {w: 1.0 / sum(1 for stop in _STOPWORDS.values() if w in stop)
           for stop in _STOPWORDS.values() for w in stop}


@dataclass(frozen=True)
class LanguageGuess:
    language: Optional[str]
    confidence: float
    method: str = LANGUAGE_METHOD
    mix: tuple[tuple[str, float], ...] = ()


def detect_language(text: str) -> LanguageGuess:
    """Script, then stopword profile. Too little evidence is ``None``, never a default."""
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 8:
        return LanguageGuess(None, 0.0)
    script_counts = {lang: len(rx.findall(text)) for lang, rx in _SCRIPTS}
    if script_counts["ja"]:
        script_counts["ja"] += script_counts["zh"]
        script_counts["zh"] = 0
    lang, count = max(script_counts.items(), key=lambda kv: kv[1])
    if count / len(letters) >= 0.3:
        return LanguageGuess(lang, round(min(1.0, count / len(letters)), 3))
    words = [w.lower() for w in _WORD.findall(text)]
    if len(words) < 3:
        return LanguageGuess(None, 0.0)
    # A word shared by several languages counts for each of them in proportion.
    scores = {lang: sum(_WEIGHT.get(w, 0.0) for w in words if w in stop) for lang, stop in _STOPWORDS.items()}
    total = sum(scores.values())
    if total == 0:
        return LanguageGuess(None, 0.0)
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    best, hits = ranked[0]
    confidence = round(hits / total, 3)
    mix = tuple((lang, round(n / total, 3)) for lang, n in ranked if n)
    hits = round(hits, 3)
    if confidence < MIN_LANGUAGE_CONFIDENCE:
        return LanguageGuess(None, confidence, mix=mix)
    return LanguageGuess(best, confidence, mix=mix)


# ── The three-layer view ─────────────────────────────────────────────────────

def source_layer(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "layer": "source_evidence",
        "observation_id": row.get("observation_id"),
        "payload_digest": row.get("payload_digest"),
        "payload_kind": row.get("payload_kind"),
        "decode_state": row.get("decode_state"),
        "opaque_reason": row.get("opaque_reason"),
        "fingerprint": row.get("fingerprint"),
        "language": row.get("language"),
        "language_confidence": row.get("language_confidence"),
    }


def decoded_layer(body: bytes) -> dict[str, Any]:
    result = decode(body)
    out: dict[str, Any] = {
        "layer": "decoded_content",
        "decoder_chain": list(result.chain),
        "extracted_from": result.extracted_from,
        "state": "decoded" if result.text is not None else "not_decoded",
        "stop_reason": result.stop_reason,
        "text": result.text,
    }
    if result.text is not None:
        guess = detect_language(result.text)
        out.update(language=guess.language, language_confidence=guess.confidence,
                   language_method=guess.method, language_mix=[list(m) for m in guess.mix])
    return out


def render(row: dict[str, Any], body: Optional[bytes], *, translation: Optional[dict[str, Any]] = None,
           interpretations: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    decoded = decoded_layer(body) if body is not None else {
        "layer": "decoded_content", "state": "not_decoded", "stop_reason": "payload_not_stored",
        "decoder_chain": [], "text": None}
    if translation is not None:
        decoded["translation"] = translation
    return {
        "source_evidence": source_layer(row),
        "decoded_content": decoded,
        "interpretation": list(interpretations or []),
    }


__all__ = [
    "Decoded", "LANGUAGE_METHOD", "LanguageGuess", "decode", "decoded_layer", "detect_language", "render",
    "source_layer",
]

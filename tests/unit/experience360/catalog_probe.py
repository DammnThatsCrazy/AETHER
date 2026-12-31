"""Run one seeded journey exactly as its own script, then read the whole catalog.

``python catalog_probe.py <journey_script.py>``. The journey runs as ``__main__``
(its own flags and setup), while every ``POST /v1/experience360/frames`` subject
it reads is recorded at the HTTP client. Afterwards, in the same process and
tenant, every product 360 surface is read for every recorded subject whose kind
it supports. Prints ``CATALOG_PROBE_RESULT <json>``: per surface, per required
slot, the best state reached and its subject and reasons, plus what the journey
itself printed.
"""

from __future__ import annotations

import io
import json
import runpy
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

from starlette.testclient import TestClient

#: State ranking: a slot's best read across subjects.
RANK = {"available": 6, "partial": 5, "degraded": 4, "stale": 4, "empty": 3,
        "unknown": 2, "missing": 1, "suppressed": 1, "not_applicable": 0}

_SEEN: set[tuple[str, str]] = set()
#: Optional (CATALOG_BY_KIND=1): best read per surface, slot and subject kind.
_BY_KIND: dict | None = {} if __import__("os").environ.get("CATALOG_BY_KIND") else None
_ERRORS: list[str] = []
_original_request = TestClient.request


def _recording_request(self, method, url, *args, **kwargs):
    if str(url).endswith("/v1/experience360/frames") and isinstance(kwargs.get("json"), dict):
        subject = kwargs["json"].get("subject") or {}
        if subject.get("kind") and subject.get("id"):
            _SEEN.add((str(subject["kind"]), str(subject["id"])))
    return _original_request(self, method, url, *args, **kwargs)


_original_exit = TestClient.__exit__
_CAPTURED: dict = {}


def _capturing_exit(self, *exc_info):
    """Read the whole catalog inside the journey's own app session, just before
    it shuts down: a later fresh lifespan rebuilds the provider registry and
    loses the in-memory graph, a fixture artifact rather than product
    behaviour. The last session to close wins."""
    if _SEEN:
        try:
            _CAPTURED["catalog"] = _read_catalog(self)
        except Exception as exc:  # noqa: BLE001 - fall back to a fresh read
            _ERRORS.append(f"in-session read failed: {type(exc).__name__}")
    return _original_exit(self, *exc_info)


def _read_catalog(client=None) -> dict:
    import main
    from shared.intelligence_projections.generated_registry import PRODUCT_360_SURFACE_DEFINITIONS

    catalog: dict[str, dict[str, dict]] = {}
    if client is None:
        client = TestClient(main.app, base_url="https://testserver")
        client.__enter__()
    if True:
        client.post("/v1/auth/development-session")
        for surface_id, surface in sorted(PRODUCT_360_SURFACE_DEFINITIONS.items()):
            kinds = set(surface.get("subjectKinds") or ())
            best: dict[str, dict] = {}
            for kind, subject_id in sorted(_SEEN):
                if kind not in kinds:
                    continue
                for _attempt in range(30):
                    response = _original_request(client, "POST", "/v1/experience360/frames", json={
                        "surfaceId": surface_id, "subject": {"kind": kind, "id": subject_id}})
                    if response.status_code != 429:
                        break
                    # A shared tenant reads many frames; honour the burst limit.
                    time.sleep(min(float(response.headers.get("Retry-After") or 1), 5.0))
                if response.status_code != 200:
                    _ERRORS.append(f"{surface_id} {kind}:{subject_id} -> {response.status_code} {response.text[:160]}")
                    continue
                body = response.json()
                if not body.get("slots"):
                    _ERRORS.append(f"{surface_id} {kind}:{subject_id} -> no slots: {str(body)[:200]}")
                for slot in body.get("slots") or []:
                    if _BY_KIND is not None:
                        key = (surface_id, slot["id"], kind)
                        seen = _BY_KIND.get(key)
                        if seen is None or RANK.get(slot["state"], 0) > RANK.get(seen["state"], 0):
                            _BY_KIND[key] = {"state": slot["state"], "subject": f"{kind}:{subject_id}",
                                             "reasonCodes": (slot.get("reasonCodes") or [])[:5]}
                    current = best.get(slot["id"])
                    if current is None or RANK.get(slot["state"], 0) > RANK.get(current["state"], 0):
                        best[slot["id"]] = {"state": slot["state"], "subject": f"{kind}:{subject_id}",
                                            "evidenceCount": len(slot.get("evidenceRefs") or []),
                                            "reasonCodes": (slot.get("reasonCodes") or [])[:4]}
            if best:
                catalog[surface_id] = best
    return catalog


if __name__ == "__main__":
    import os

    # Extra default-off flags to measure (comma-separated), switched on before
    # the journey applies its own manifest flags.
    for flag in filter(None, (os.environ.get("CATALOG_EXTRA_FLAGS") or "").split(",")):
        os.environ[flag.strip()] = "true"
    journey = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(journey.parent))
    TestClient.request = _recording_request
    TestClient.__exit__ = _capturing_exit
    status = "ok"
    sink = io.StringIO()
    try:
        with redirect_stdout(sink):
            runpy.run_path(str(journey), run_name="__main__")
    except SystemExit as exc:
        status = f"exit: {str(exc)[:300]}"
    if "failed_step" in sink.getvalue():
        status = "failed: " + sink.getvalue()[:300]
    catalog = _CAPTURED.get("catalog") or _read_catalog()
    print("CATALOG_PROBE_RESULT " + json.dumps({"journey": journey.name, "status": status, "stdout": sink.getvalue(),
                                                 "subjects": sorted(f"{k}:{i}" for k, i in _SEEN),
                                                 "catalog": catalog,
                                                 **({"byKind": [{"surface": k[0], "slot": k[1], "kind": k[2], **v}
                                                                for k, v in _BY_KIND.items()]}
                                                    if _BY_KIND is not None else {})}, default=str))

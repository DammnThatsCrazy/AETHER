"""Run several seeded journeys in ONE process and tenant, then read the whole catalog.

``python world_probe.py journey_a.py journey_b.py ...``. Each journey runs as
``__main__`` in turn against the same app and in-memory stores, so their data
lands in one tenant. Every frame subject any of them reads is recorded, and
afterwards every product 360 surface is read for every subject. Prints
``WORLD_PROBE_RESULT <json>`` (same shape as ``catalog_probe``).
"""

from __future__ import annotations

import io
import json
import runpy
import sys
from contextlib import redirect_stdout
from pathlib import Path

from starlette.testclient import TestClient

import catalog_probe

def _apply_world_flags() -> None:
    """The union of every journey's flags, set before the app is first imported.

    Journeys normally switch flags on in their own process before ``main`` is
    imported; in one shared process only the first import counts, so every
    flag any journey needs is set here first.
    """
    import os

    import yaml

    root = Path(__file__).resolve().parents[3]
    manifest = yaml.safe_load((root / "config/release/feature_flags/staging.yaml").read_text(encoding="utf-8"))
    flags = manifest["runtime"]["flags"]
    for flag in flags["on"]:
        os.environ[flag] = "true"
    for flag in manifest.get("release_surface", {}).get("credential_gated", []):
        os.environ[flag] = "true"
    for name, value in (flags.get("task_settings") or {}).items():
        os.environ[name] = str(value)
    os.environ["AETHER_ENV"] = "local"
    os.environ.setdefault("JWT_SECRET", "seeded-journey-secret")
    os.environ.setdefault("AETHER_JOURNEY_ACTIVITY_REBUILD_WINDOW_SECONDS", "1")
    sys.path.insert(0, str(root / "services" / "api"))


if __name__ == "__main__":
    _apply_world_flags()
    TestClient.request = catalog_probe._recording_request
    TestClient.__exit__ = catalog_probe._capturing_exit
    statuses = {}
    for arg in sys.argv[1:]:
        journey = Path(arg).resolve()
        sys.path.insert(0, str(journey.parent))
        sink = io.StringIO()
        status = "ok"
        try:
            with redirect_stdout(sink):
                runpy.run_path(str(journey), run_name="__main__")
        except SystemExit as exc:
            status = f"exit: {str(exc)[:300]}"
        except Exception as exc:  # noqa: BLE001 - report and continue with the next journey
            status = f"error: {type(exc).__name__}: {str(exc)[:300]}"
        if "failed_step" in sink.getvalue():
            status = "failed: " + sink.getvalue()[:300]
        statuses[journey.name] = status
    catalog = catalog_probe._CAPTURED.get("catalog") or catalog_probe._read_catalog()
    print("WORLD_PROBE_RESULT " + json.dumps({"journeys": statuses,
                                               "subjects": sorted(f"{k}:{i}" for k, i in catalog_probe._SEEN),
                                               "catalog": catalog, "errors": catalog_probe._ERRORS[:20]}, default=str))

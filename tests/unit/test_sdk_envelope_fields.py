"""Every SDK stamps the envelope fields ingestion requires.

With envelope enforcement on (staging), ingestion rejects release-critical
events that omit any field in ``ENVELOPE_REQUIRED_FIELDS``
(``envelope_missing:<field>``). The iOS and Android SDKs once stamped
``sequence`` but neither ``schemaVersion`` nor ``surface``, so every mobile
identify/page/track was rejected; React Native rides on those native SDKs.

This reads each SDK's context builder and requires every field. A field added
to ``ENVELOPE_REQUIRED_FIELDS`` fails here until each SDK stamps it.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api"))

from ingestion.ingestion.validation import ENVELOPE_REQUIRED_FIELDS  # noqa: E402

SDK = ROOT / "packages" / "sdk"
# Per SDK: the source file, and how a context field is written there.
SOURCES = {
    "web": (SDK / "web/src/index.ts", r"\b{field}\s*:"),
    "server": (SDK / "server/src/index.ts", r"\b{field}\s*:"),
    "ios": (SDK / "ios/Sources/AetherSDK/Aether.swift", r"\b{field}\s*:\s*[\"\.A-Za-z(]"),
    "android": (SDK / "android/src/main/java/com/aether/sdk/Aether.kt", r'put\("{field}"'),
}
SURFACE_VALUE = {
    "web": r"surface\s*:\s*'web'",
    "server": r"surface\s*:\s*'server'",
    "ios": r'surface\s*:\s*osName == "iOS" \? "ios"',
    "android": r'put\("surface",\s*"android"\)',
}


@pytest.mark.parametrize("sdk", sorted(SOURCES))
@pytest.mark.parametrize("field", ENVELOPE_REQUIRED_FIELDS)
def test_sdk_context_stamps_every_required_envelope_field(sdk, field):
    path, pattern = SOURCES[sdk]
    source = path.read_text(encoding="utf-8")
    assert re.search(pattern.format(field=field), source), f"{sdk} SDK does not stamp context.{field}"


@pytest.mark.parametrize("sdk", sorted(SURFACE_VALUE))
def test_sdk_names_its_own_surface(sdk):
    source = SOURCES[sdk][0].read_text(encoding="utf-8")
    assert re.search(SURFACE_VALUE[sdk], source), f"{sdk} SDK does not set its surface"


def test_react_native_sends_through_the_native_sdks():
    bridge = (SDK / "react-native/src/bridge.ts").read_text(encoding="utf-8")
    assert "NativeModules" in bridge and "AetherNative" in bridge

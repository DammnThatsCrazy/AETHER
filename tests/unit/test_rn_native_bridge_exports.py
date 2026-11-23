"""Every method the React Native JS calls on NativeModules.AetherNative is exported.

The JS calls native methods optionally (``AetherNative?.x?.(...)``), so a method a
bridge forgets to export is a silent no-op, not an error. Codex found that
``observe`` (every canonical commerce event, and the public ``Aether.observe``)
was exported by neither bridge, and that ~40 iOS Swift methods had no
``RCT_EXTERN_METHOD`` declaration, which React Native needs to see them.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RN = ROOT / "packages/sdk/react-native"

# Platform-specific by design (the JS guards on Platform.OS / an iOS-only API).
IOS_ONLY = {"resolveAppleAdsAttribution", "trackApplePayPayment"}
ANDROID_ONLY = {"trackGooglePayPayment"}
# Called by the JS with a fallback, but implemented by neither native SDK yet.
# Shrink-only: an entry that becomes exported must be removed from this set.
NOT_NATIVE_YET = {
    "getQueueDepth", "getWalletCapabilities", "trackWalletConnectSession",
    "trackApplePayPayment", "trackGooglePayPayment",
}


def _js_calls() -> set[str]:
    js = (RN / "src/bridge.ts").read_text() + (RN / "src/modules/Ecommerce.ts").read_text()
    return set(re.findall(r"AetherNative\??\.(\w+)\??\.?\(", js)) | set(
        re.findall(r"native\(\)\?\.(\w+)\?\.\(", js))


def _android() -> set[str]:
    kt = (RN / "android/src/main/java/com/aether/reactnative/AetherNativeModule.kt").read_text()
    return set(re.findall(r"@ReactMethod(?:\([^)]*\))?\s+fun (\w+)\(", kt))


def _ios_declared() -> set[str]:
    return set(re.findall(r"RCT_EXTERN_METHOD\((\w+)", (RN / "ios/AetherNativeModule.m").read_text()))


def _ios_swift_methods() -> set[str]:
    swift = (RN / "ios/AetherNativeModule.swift").read_text()
    names = set(re.findall(r"^\s*(?:@objc\s+)?func (\w+)\(", swift, re.M))
    private = set(re.findall(r"(?:private|fileprivate)\s+func (\w+)\(", swift))
    overrides = set(re.findall(r"override\s+(?:class\s+)?func (\w+)\(", swift))
    return names - private - overrides - {"supportedEvents", "requiresMainQueueSetup",
                                          "startObserving", "stopObserving"}


def test_observe_is_exported_by_both_bridges():
    assert "observe" in _android()
    assert "observe" in _ios_declared() and "observe" in _ios_swift_methods()


def test_every_js_native_call_is_exported_on_each_platform():
    calls = _js_calls() - NOT_NATIVE_YET
    missing_android = sorted(calls - IOS_ONLY - _android())
    missing_ios = sorted(calls - ANDROID_ONLY - _ios_declared())
    assert not missing_android, f"Android bridge does not export: {missing_android}"
    assert not missing_ios, f"iOS bridge does not declare: {missing_ios}"


def test_every_ios_swift_method_is_declared_to_react_native():
    undeclared = sorted(_ios_swift_methods() - _ios_declared())
    assert not undeclared, f"Swift methods without RCT_EXTERN_METHOD: {undeclared}"


def test_not_native_yet_list_only_shrinks():
    exported = _android() | _ios_declared()
    stale = sorted(NOT_NATIVE_YET & exported)
    assert not stale, f"now exported, remove from NOT_NATIVE_YET: {stale}"
    assert NOT_NATIVE_YET <= _js_calls()

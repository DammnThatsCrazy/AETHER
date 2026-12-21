# Aether Mobile

The Aether **intelligence companion** app (Expo + React Native). It consumes
[`@aether/mobile-core`](../../packages/sdk/mobile-core) and is bound to the `aether`
product plane — a distinct bundle id (`com.aether.mobile`), auth audience, and secure
store from Kyber Mobile. **No Kyber code ships in this binary.**

## Honest build status (C4)

This session lands the **compiling app shell**: the SDK is wired (`src/client.ts`),
PKCE + Keychain/Keystore auth is bound, and a navigation skeleton renders. The full
feature surfaces (Today / Copilot / Explore / Pulse / exceptions) and governed mobile
actions are **C5–C7, not this session**.

The native iOS-simulator / Android-emulator compile (`expo prebuild` → `xcodebuild` /
`gradlew`) requires **macOS + Xcode + the Android SDK + the Expo toolchain**, which are
**not present in this Linux CI container** — the native build is `externally_blocked`
here and runs in the hosted (macOS) CI. See
`docs/reference/reports/mobile-productization/external-blockers.json`. TypeScript type-checking of the
shared SDK (`@aether/mobile-core`) is verified in `make ci-check`.

## This device (Workstream E)

- **Registration receipt.** Account → "Register this device" registers the
  installation and stores its receipt (`aether.installation_receipt`), so
  continuation deep links resolve against this phone even when the person has
  another one. Registering again updates the same installation only when the API
  lists it as the signed-in person's own and active; otherwise it adds one.
- **Per-user cache.** The offline projection cache is namespaced by tenant,
  principal and installation from the receipt. Without a receipt nothing is
  cached or served, so a second user of the same phone never sees the first
  user's reads. A read is tied to the session that asked: if someone else signs
  in before it returns, it is neither shown nor stored.
- **Sign-out.** Account → "Sign out and clear this device" purges the cache, the
  receipt and the session token; every step runs even if one fails. Storing a new
  person's token runs the same purge first, and stores nothing if it fails.
- **Screens.** "My devices" (`GET /v1/devices`) lists your installations with
  their roles, last evidence and coverage; the execution explain screen
  (`GET /v1/executions/{id}/explain?run=`) shows one action's attempts with
  each value's grade. It has no in-app entry point yet.

The logic lives in `@aether/mobile-core` (`device-session.ts`, tested there);
this app has no test runner and is type-checked only.

## Run (in a macOS / Expo environment)

```bash
npm install            # from repo root, with the app added to a native-capable install
npx expo prebuild      # generate the ios/ + android/ native projects
npx expo run:ios       # iOS simulator
npx expo run:android   # Android emulator
```

Runtime configuration (`EXPO_PUBLIC_API_BASE_URL`, `EXPO_PUBLIC_ENVIRONMENT`) is
injected at build time — never committed.

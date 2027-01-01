---
title: Dependency Audit
slug: security/dependency-audit
section: security
visibility: I
audience: [security, dev-senior, ops]
status: beta
since_version: "0.1.0"
canonical_owner: platform@aether
estimated_read_minutes: 2
---

# Dependency Audit

## Commands

```bash
npm run security:deps        # npm audit gate (below) + optional pip-audit
python scripts/security/build_sbom.py --output sbom-js.cdx.json   # lockfile SBOM
make supply-chain-check      # release gate: npm audit gate, lockfile SBOM, pip-audit (advisory), Python SBOM
npm run security:licenses    # license summary (if license-checker available)
```

## What fails

`scripts/security/check_npm_audit.py` runs `npm audit --omit=dev` and reads
`config/dependency_audit_exceptions.yaml`. It fails when:

- a **critical** advisory is not listed under `exceptions` with an unexpired
  date, the owner and the reason the risk is accepted;
- a **high** advisory is listed neither under `exceptions` nor under
  `known_high`;
- a `known_high` entry is past its `review_by` date.

`known_high` is a ratchet, not an acceptance: it holds high advisories nobody has
triaged yet, and it is empty. Of the 16 packages recorded when the rule started
on 2027-01-01, 14 were updated and two are accepted under `exceptions` until
2027-07-01: `image-size` and a `zod` 3.x copy, both used only by the Expo build
tools. A new high advisory fails the gate. An entry has to be fixed, or moved to
`exceptions` with a reason, by its `review_by` date. When a fix lands, the gate
prints the entries npm no longer reports so they can be removed.

The gate covers production dependencies in `package-lock.json`. It does not read
`pnpm-lock.yaml`, or development tools such as Vitest and Vite, which have open
critical advisories of their own. pnpm does not read `overrides` in
`package.json`, so a security pin there has to be repeated in
`pnpm-workspace.yaml`.

`pip-audit` is advisory: it also reports base-image CVEs outside the
application's control.

## SBOM

`scripts/security/build_sbom.py` writes a CycloneDX 1.5 document of every
package locked in `package-lock.json` and `pnpm-lock.yaml`, with its package URL
and SHA-512 hash. It needs no install or network. The same lockfiles give the
same bytes, so two SBOMs can be diffed. It fails when a locked package has no
integrity hash. `scope` comes from `package-lock.json`; packages that only pnpm
locks carry no scope, because pnpm's package list does not record it.

The Python SBOM (`make sbom`, cyclonedx_py over the installed environment) is
built in the release gate only.

## Where it runs

| Where | What |
|---|---|
| Every pull request and push that changes a `package.json`, a lockfile or the exceptions file | `ci` check `dependency-supply-chain`: the lockfile SBOM (uploaded as the `sbom-js` artifact, kept 30 days), then the npm audit gate |
| Every fast and PR verification plan with a lockfile change | router check `lockfile_sbom`: the SBOM builds (`--check`, writes nothing) |
| Nightly and on push to staging and main | `repo-health.yml`: the npm audit gate, where new advisories against unchanged lockfiles show up |
| Release | `make supply-chain-check` |

Track findings to closure in
[Vulnerability Management](VULNERABILITY-MANAGEMENT.md). License review feeds the
[Compliance Evidence Inventory](COMPLIANCE-EVIDENCE-INVENTORY.md).

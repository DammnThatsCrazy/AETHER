# AETHER Agent Operating Contract

This repository uses `scripts/repo_doctor.py` and the root `Makefile` as the
canonical consistency system. Agents must not use weaker commands as proof of
PR merge-readiness or production readiness.

## Verification cadence: accumulate, then finalize once

Implementation, blueprint execution, architecture buildout, and review
remediation are an accumulation phase. Keep the PR in draft while that work is
in progress. Do not run `make verification-disposition`, `make ci-check`, or
`make release-gate`, and do not dispatch hosted PR CI, for every intermediate
slice or push. Focused local tests, type checks, lint, docs generation, and
targeted validators are welcome for feedback, but they are not readiness proof.

At finalization, the chief agent/orchestrator must integrate the completed
blueprint, perform clarification and architecture review, close identified
gaps, update ownership-required and authored documentation surfaces, regenerate
generated/sync-managed docs, review source-linked docs, refresh only the
reviewed source hashes, and run focused checks. Then mark the PR ready for
review. The `ready_for_review` event starts the single normal PR authority,
`.github/workflows/ci.yml`, whose terminal status is `ci / verdict`; it then
reruns on every new head SHA. Draft pull requests run nothing: the verdict job
skips them, so keep work in draft until finalization. Specialized PR workflows
use the `ready_for_review` event for supplementary evidence; they are not
independent merge blockers. A failed terminal authority may be rerun after a
material fix.

Exceptions are limited to security-critical analysis, migration or
infrastructure plan validation, or an explicitly requested diagnostic; record
the reason and keep the evidence scoped. Broad `make ci-check` and
`make release-gate` remain for trusted-main, nightly, release, or explicitly
requested evidence and must not become a second normal-PR authority.

## Waiting for slow commands

Agents have lost more time to waiting than to any single check. While working:

- Iterate with the narrow command: `python scripts/docs_drift.py --strict` lists
  stale docs in about two seconds. Run `make docs-check` once, after the edits.
- Start anything that takes longer than a minute (`make verification-disposition`,
  `make ci-check`, a broad test suite) in the background with its output sent to
  a file, and keep working. Read that file instead of running the command again.
- Do not hold a tool call open with `sleep` to watch a background command or
  hosted CI. Where the harness reports that a background command finished, or
  delivers pull request activity, wait for that. Otherwise check once, when the
  work should be done.

None of this removes a check: every gate this contract requires still runs, and
its result is still read, before the work is called done.

## Required PR / Merge-Readiness Workflow

This workflow applies when preparing a pull request or making a repository
merge-readiness claim. For read-only analysis, diagnosis, planning, and narrow
local edits, run only checks relevant to the affected surface and do not commit
unless the user requests a commit.

1. Inspect the changed source category.
2. For source changes that can affect derived surfaces, check
   `docs/reference/source-of-truth/repo_consistency_ownership.json` for the surfaces that
   category requires you to update.
3. Update all required derived surfaces for the changed category.
4. If docs, generator inputs, or contract inputs changed, run
   `make docs-generate` for generated and sync-managed docs.
5. If source-linked docs are reported stale by `make docs-check`, review each
   listed doc against its declared `source_files` frontmatter.
6. Update authored doc content where behavior changed.
7. Run `make docs-generate-changed` **only after** review; it updates only the
   affected pages' deterministic `source_hashes`.
8. Run `make verification-disposition BASE=<base> EXECUTE=1` as the normal PR
   authority. Run `make ci-check` for broad local, trusted-main, nightly, or
   release evidence; it includes generated-artifact, sync, and
   documentation-idempotency checks but is not a second blocking PR authority.
9. When preparing a PR or requested commit, commit all generated docs, synced
   docs, source-linked docs, source hashes, contract artifacts, package/version
   surfaces, and ownership-map-required surfaces.
10. Do not claim PR merge-readiness unless the verification disposition passes.
    Report focused task evidence and the broad `make ci-check` result
    separately.

## Canonical commands

- `make repo-doctor` — full consistency check, no mutations.
- `make repo-doctor-fix` — regenerate generated docs + sync, then validate.
- `make docs-fix` — regenerate and sync docs only.
- `make docs-generate` — generate only generated/sync-managed docs.
- `make docs-generate-changed` — update only source-linked docs with changed source bytes. Set `DOCS_CHANGED="docs/a.md docs/b.md"` to limit the update to reviewed repo-relative paths; untracked or unlinked paths fail closed.
- `make docs-verify-idempotent` — prove the second generation pass is byte-identical.
- `make verification-disposition BASE=<base> EXECUTE=1` — normal PR authority.
- `make ci-check` — broad consistency and repository evidence (fails if generators produce a diff).
- `make release-gate` — `ci-check` + strict production status + ops readiness (release claims only).

## Project Skill Discovery Boundary

Project skills, if present, are only trusted from tracked project skill
directories. Skill discovery must exclude `.venv/`, `node_modules/`, build
outputs, and other vendored or generated dependency trees.

## Generated documentation ownership

- `docs/_generated/` is generated by `python scripts/docs_extract/run_all.py`.
- `docs/REPO-INDEX.md` and `docs/AUTOMATION.md` are generated by `python scripts/sync_docs.py`.
- Contract artifacts under `packages/shared/` and backend `generated_registry.py`
  are generated by `python scripts/generate_contracts.py` from
  `packages/shared/contracts/*.json`.
- Consent behavior is registry-derived: `packages/shared/contracts/consent-registry.json`
  is canonical. Do not hardcode a consent-purpose count in any doc or validator.

## Source-linked documentation ownership

- `source_files:` declares the exact repo-relative inputs a page describes.
- `source_hashes:` records deterministic SHA-256 content markers for those inputs.
- `last_synced_commit:` is legacy metadata and must not be added to new docs.
- A source mismatch requires reviewing the listed page. Update only the affected
  hashes with `make docs-generate-changed`; use `DOCS_CHANGED="docs/a.md docs/b.md"`
  when only a reviewed subset is in scope. Never solve a docs failure by globally
  restamping unrelated pages.
- If a source change is intentionally orthogonal to a page, record the decision
  in the PR and keep the page's hash update scoped to that reviewed page.

## Forbidden Behavior

- Do not blindly update source-linked hashes.
- Do not manually edit generated docs without changing the generator.
- Do not present `npm run test`, `npm run test:docs`, partial pytest runs,
  TypeScript-only checks, docs-only checks, `make repo-doctor` alone, or manual
  inspection as proof of PR merge-readiness or production readiness. These
  checks remain valid for local feedback, diagnosis, and affected-surface
  validation.
- Do not leave generated diffs uncommitted.
- Do not bypass ownership-map-required surfaces.
- Do not weaken validators to pass CI.

## Required Release Claim Rule

Do not claim a release area is production-ready unless the canonical gates and
`scripts/production_status.py` scorecard support it. Use readiness / evidence /
control language; do not claim formal certification unless certification
artifacts exist.

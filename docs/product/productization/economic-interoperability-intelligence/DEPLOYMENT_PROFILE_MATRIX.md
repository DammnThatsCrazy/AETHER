---
title: Deployment Profile Matrix
slug: productization/economic-interoperability-intelligence/deployment-profile-matrix
section: operations
visibility: I
audience: [architect, ops, exec]
status: stable
since_version: "0.1.0"
source_files:
  - services/api/config/settings.py
  - config/environments/.env.example
  - infra/aws/terraform/modules/ecs/main.tf
  - infra/aws/terraform/modules/secrets/main.tf
  - infra/aws/terraform/modules/secrets/outputs.tf
  - infra/aws/terraform/modules/secrets/rotation.tf
  - scripts/bootstrap_aws_secrets.py
  - scripts/lib/preflight_env.py
  - scripts/release/check_staging_task_definition_contract.py
canonical_owner: platform@aether
reviewed_source_commits:
  - {commit: "08d841b66", reason: "Reviewed 33f94fd1a..08d841b66 (agent sessions import, merged from development): settings.py adds the default-off AgentSessionImportConfig, main.py mounts /v1/agent-sessions only with AGENT_SESSION_IMPORT_ENABLED (development only; off in the staging and production flag files), and the route registry and service classification list it as experimental intake. Nothing this document describes changes."}
source_hashes:
  "config/environments/.env.example": "sha256:f4f89f7e4ab1039be9a03e917a8b189f6b19deec1c5a9cc6a87c59c975f35e3e"
  "infra/aws/terraform/modules/ecs/main.tf": "sha256:cec615060f16c96f33c33500ad0541f48926a666bc60ef4b3dfac18934158d77"
  "infra/aws/terraform/modules/secrets/main.tf": "sha256:524d557d142d08f8c258054c872000baa7548d8562a0bca0f18a2a055fb67834"
  "infra/aws/terraform/modules/secrets/outputs.tf": "sha256:5c5a051e56e3e00f811c86663f6a2e8a9f8fd34df133723fef76e7ea1338f816"
  "infra/aws/terraform/modules/secrets/rotation.tf": "sha256:c6c06da21c6ccd01468741102529c59a17ffc0e0b9c230df08d49869a3858589"
  "scripts/bootstrap_aws_secrets.py": "sha256:5b2de4996ccda59fbc90921033829d4432ae37dc59f08d61215be75621e074ee"
  "scripts/lib/preflight_env.py": "sha256:e465c85941e68d7e0375827096a51a2783a03e99606d137090a4bec9582fbc94"
  "scripts/release/check_staging_task_definition_contract.py": "sha256:bacb7137644328be95c7ddc027d197449413e9beb7bd7ff4451761a9f61985c6"
  "services/api/config/settings.py": "sha256:bb0208d1ec439d6b145c07cdf67f2cf3a71fb4124f824081a3c8936f53dfc91b"
---

# Deployment Profile Matrix

All flags default OFF; enabling is per-capability and per-domain.

| Capability | Local (in-memory) | Staging | Production |
|---|---|---|---|
| Stablecoin ingestion/valuation/flows | ✅ works (in-memory stores) | Postgres via Alembic | blocked on staging validation |
| Stablecoin finality (live chains) | fixture-driven only | needs RPC credentials | blocked |
| Derivatives runtime + simulator | ✅ full conformance locally | Postgres via Alembic | blocked on venue adapters |
| Derivatives streams | local asyncio transport | Kafka topics not provisioned | blocked |
| Prediction-market observation (Polymarket, Kalshi) | ✅ normalize + store, in-memory | Postgres via Alembic; venue flags; submitted payloads only, no live polling | blocked |
| Interop lifecycle/correlation | ✅ fixture-driven | Postgres via Alembic | blocked |
| Public agent marketplace catalog | OFF by default; bounded parser tests | opt-in observer with durable store | opt-in observer with durable store |
| LayerZero live scanning | ❌ (CREDENTIAL_GATED) | needs per-chain RPC | blocked |
| Gold materialization | in-memory GoldRepository | ClickHouse not provisioned | blocked |
| Frontend surfaces | ✅ against local backend | flag-gated | flag-gated |

Env blocks are documented in `config/environments/.env.example`
(`AETHER_STABLECOIN_*`, `AETHER_DERIVATIVES_*`, `AETHER_PREDICTION_MARKET_*`, `AETHER_INTEROP_*`,
`AETHER_AGENT_MARKETPLACE_CATALOG_*`, `AETHER_AGENT_BEHAVIOR_JOBS_*`,
`KYBER_*_OPS_ENABLED`); `Settings.__post_init__` rejects incoherent
combinations (LayerZero without adapters).

When wallet identity verification is enabled, non-local deployments must set
`IDENTITY_VERIFICATION_TOKEN_KEY`. AWS ECS reads it from
`aether/identity-verification-token-key` and mounts the previous value from
`aether/identity-verification-token-key-previous` during rotation. The
`identity_verification_secrets_enabled` Terraform input gates both task mounts.
For the first rollout, apply with the input false, populate both secrets, then
create a fresh reviewed plan with it true; the promotion workflow verifies
both `AWSCURRENT` versions using metadata only. Keep both key materials
available until stored wallet replay subjects have been re-encrypted or
expired; see the [secret rotation runbook](../../../operations/SECRET-ROTATION.md).

Optional feature keys follow a list rather than a flag: the
`feature_secrets_enabled` Terraform input names which of
`aether/work-evidence-signing-key`, `aether/serpapi-api-key`,
`aether/dataforseo-login`, `aether/dataforseo-password` and
`aether/dune-api-key` the tasks mount (as `WORK_EVIDENCE_SIGNING_KEY`,
`SERPAPI_API_KEY`, `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD` and
`DUNE_API_KEY`). Staging lists all five; production lists none.

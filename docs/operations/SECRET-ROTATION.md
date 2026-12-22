---
title: Secret Rotation Runbook
slug: security/secret-rotation
section: security
visibility: I
audience: [security, ops]
status: stable
since_version: "0.1.0"
source_files:
  - scripts/generate_secrets.py
  - scripts/bootstrap_aws_secrets.py
  - scripts/lib/preflight_env.py
  - services/api/identity/identity/hashing.py
  - infra/aws/terraform/modules/ecs/main.tf
  - infra/aws/terraform/modules/secrets/main.tf
  - infra/aws/terraform/modules/secrets/outputs.tf
  - infra/aws/terraform/modules/secrets/rotation.tf
canonical_owner: security@aether
estimated_read_minutes: 2
toc_depth: 3
source_hashes:
  "infra/aws/terraform/modules/ecs/main.tf": "sha256:4fe45766d02b96e3ea2b5887f35f1d1d790265f33b0647b38e6904e435cbd4e4"
  "infra/aws/terraform/modules/secrets/main.tf": "sha256:524d557d142d08f8c258054c872000baa7548d8562a0bca0f18a2a055fb67834"
  "infra/aws/terraform/modules/secrets/outputs.tf": "sha256:5c5a051e56e3e00f811c86663f6a2e8a9f8fd34df133723fef76e7ea1338f816"
  "infra/aws/terraform/modules/secrets/rotation.tf": "sha256:c6c06da21c6ccd01468741102529c59a17ffc0e0b9c230df08d49869a3858589"
  "scripts/bootstrap_aws_secrets.py": "sha256:5b2de4996ccda59fbc90921033829d4432ae37dc59f08d61215be75621e074ee"
  "scripts/generate_secrets.py": "sha256:87ad1b16ee37272dafe3467aa79ac879dc326a1db23af087489148951372cb30"
  "scripts/lib/preflight_env.py": "sha256:e465c85941e68d7e0375827096a51a2783a03e99606d137090a4bec9582fbc94"
  "services/api/identity/identity/hashing.py": "sha256:9e3d2bcced4fa600c259006295afddb39832caeb203321506d3caa5d9e723660"
---
# Secret Rotation Runbook

Procedures for rotating production secrets without downtime.

## Generator

`scripts/generate_secrets.py` is the canonical entry point — use it instead of
hand-rolled `python -c` one-liners so secret strength + format stay consistent
across rotations.

```bash
# Generate every required secret in .env format (pipe to your secret manager)
python scripts/generate_secrets.py > .env.secrets

# Dry-run: see what would be generated without printing values
python scripts/generate_secrets.py --dry-run

# Validate an existing .env for default / weak (<32 byte) secrets
python scripts/generate_secrets.py --validate .env
```

Secrets the generator covers: `JWT_SECRET`, `PROVIDER_GATEWAY_ENCRYPTION_KEY`
(used as `BYOK_ENCRYPTION_KEY` alias), `WATERMARK_SECRET_KEY`,
`CANARY_SECRET_SEED`, `EXTRACTION_CANARY_SEED`, `ORACLE_SIGNER_PRIVATE_KEY`,
`GRAFANA_ADMIN_PASSWORD`. `STRIPE_WEBHOOK_SECRET` is emitted as a placeholder —
the real value comes from the Stripe Dashboard.

## Secrets Inventory

| Secret | Env Var | Used By | Rotation Impact |
|--------|---------|---------|-----------------|
| JWT signing key | `JWT_SECRET` | All authenticated requests | Active sessions invalidated |
| BYOK vault key | `PROVIDER_GATEWAY_ENCRYPTION_KEY` (alias: `BYOK_ENCRYPTION_KEY`) | Tenant API key encryption | Stored keys must be re-encrypted (see `make byok-reencrypt`) |
| Watermark key | `WATERMARK_SECRET_KEY` | ML extraction defense | Watermark verification continuity lost |
| Canary seed | `CANARY_SECRET_SEED` | ML extraction defense | Canary patterns change |
| Extraction-mesh canary | `EXTRACTION_CANARY_SEED` | Extraction mesh layer | Mesh canary patterns change |
| Oracle signer key | `ORACLE_SIGNER_PRIVATE_KEY` | Reward proof generation | Signer address changes |
| Grafana admin | `GRAFANA_ADMIN_PASSWORD` | Grafana dashboard | Grafana logins invalidated |
| Stripe webhook | `STRIPE_WEBHOOK_SECRET` | Stripe webhook verification | Pending webhooks fail signature |
| Identity verification binding | `IDENTITY_VERIFICATION_TOKEN_KEY` | Verification token digests and encrypted wallet replay subjects | Keep the previous key available to decrypt existing evidence during rotation |
| Work Evidence signing | `WORK_EVIDENCE_SIGNING_KEY` (+ non-secret `WORK_EVIDENCE_SIGNING_KEY_ID`) | Signed Work Evidence report verdicts | Earlier reports keep their old signature; change the key id with the key so verifiers can tell them apart |
| Provider API keys | `SERPAPI_API_KEY`, `DATAFORSEO_LOGIN` / `DATAFORSEO_PASSWORD`, `DUNE_API_KEY` | AI visibility sources, Dune feeds and the platform-label refresh | None beyond the provider: rotate at the provider, then write the new value |

AWS ECS provisions `aether/identity-verification-token-key` and injects it into
API and worker tasks as `IDENTITY_VERIFICATION_TOKEN_KEY`. The companion secret
`aether/identity-verification-token-key-previous` is injected as
`IDENTITY_VERIFICATION_TOKEN_KEY_PREVIOUS`; initialize it to the active value
when setting up the deployment, then set it to the old value whenever the
active key is replaced. The AWS bootstrap script seeds both with one generated
value initially and preserves existing values on a normal rerun. A rotation
must provide both values explicitly so the old active value remains available.
The optional feature keys (`aether/work-evidence-signing-key`,
`aether/serpapi-api-key`, `aether/dataforseo-login`,
`aether/dataforseo-password`, `aether/dune-api-key`) are mounted only when the
Terraform profile lists them in `feature_secrets_enabled`; the bootstrap
generates the Work Evidence key and preserves it on a normal rerun, and the
provider keys come from a local env file.

The Terraform promotion workflow mounts these keys only when
`identity_verification_secrets_enabled=true`, and checks both AWSCURRENT
versions before creating or applying that task revision. On first rollout,
apply with the setting false, populate the secrets, then make a fresh reviewed
plan with the setting true. The metadata check never reads secret values.

## JWT_SECRET Rotation

**Impact:** All existing JWT tokens become invalid. Users must re-authenticate.

**Procedure:**
1. Generate new secret: `python -c "import secrets; print(secrets.token_urlsafe(64))"`
2. Set `JWT_SECRET_NEW` env var with the new value
3. Deploy: backend accepts both old and new keys during transition window
4. After all old tokens expire (`JWT_EXPIRY_MINUTES`), remove old `JWT_SECRET`
5. Rename `JWT_SECRET_NEW` to `JWT_SECRET`

**Rollback:** Restore the original `JWT_SECRET` value.

## BYOK_ENCRYPTION_KEY Rotation

**Impact:** All encrypted BYOK keys must be re-encrypted.

**Procedure:**
1. Generate new Fernet key: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
2. Run re-encryption migration: decrypt all keys with old key, encrypt with new key
3. Update `BYOK_ENCRYPTION_KEY` env var
4. Deploy
5. Verify: `GET /v1/providers/keys` returns valid keys

**Rollback:** Restore original key. No data loss since keys are stored encrypted.

## IDENTITY_VERIFICATION_TOKEN_KEY Rotation

**Impact:** This key protects verification token digests and encrypted wallet
replay subjects. Existing ciphertext must remain decryptable so evidence replay
and revocation continue to work. Active challenges also accept the previous key
during the overlap window; newly issued challenge digests use the active key.

**Procedure:**
1. Generate a new high-entropy secret (at least 32 random bytes).
2. Set `IDENTITY_VERIFICATION_TOKEN_KEY_PREVIOUS` (the companion secret) to
   the old active value, then replace `IDENTITY_VERIFICATION_TOKEN_KEY` with
   the new value. `bootstrap_aws_secrets.py` writes the companion first. Keep
   the optional key ID variables aligned if you set them; a blank previous ID
   defaults to `previous`.
3. Deploy and verify new wallet evidence is written with the new active key
   and existing evidence still decrypts.
4. Keep the previous key until evidence encrypted under it has been re-encrypted
   or expired. Then remove both previous-key variables.

During rotation, both versioned and legacy unversioned wallet-subject ciphertext
can be decrypted with the active/previous key pair. If an old wallet evidence
row has no encrypted subject, its subject cannot be recovered by key rotation;
reuse a cached completed replay or collect a new wallet proof.

## WATERMARK_SECRET_KEY Rotation

**Impact:** Watermark verification continuity is lost. Previously watermarked outputs cannot be verified against the new key.

**Procedure:**
1. Generate new key: `python -c "import secrets; print(secrets.token_urlsafe(32))"`
2. Update env var and deploy
3. Note: this is a clean break — old watermarks are no longer verifiable

**When to rotate:** Only if the key is compromised. Normal rotation is not required.

## ORACLE_SIGNER_PRIVATE_KEY Rotation

**Impact:** The oracle signer address changes. Smart contracts must be updated.

**Procedure:**
1. Generate new key: `python -c "from eth_account import Account; a = Account.create(); print(a.key.hex())"`
2. Update the oracle role on the smart contract to the new address
3. Update `ORACLE_SIGNER_PRIVATE_KEY` env var
4. Deploy backend
5. Verify: generate and verify a test proof

**Rollback:** Restore original key and revert smart contract role change.

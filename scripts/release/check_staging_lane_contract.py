#!/usr/bin/env python3
"""Validate the canonical staging deployment-lane and pilot Stripe contract.

``deployment_profile=staging`` remains the only staging profile and the only
Terraform state identity.  ``deployment_lane`` is an explicit overlay token:
``full`` preserves the existing rehearsal and ``pilot`` enables the complete
customer-facing lean staging contract.

The pilot contract is deliberately fail-closed. It checks the repository
registry and ECS wiring without printing secret values, and an optional
read-only AWS preflight checks that all four self-service Stripe test price-ID
secrets have an ``AWSCURRENT`` version, plus the three yearly price-ID secrets
when ``profiles/staging.tfvars`` sets ``stripe_annual_prices_enabled = true``
(pilot tasks then mount them). The staging AWS secret preflight also requires
a current version for every optional feature key that ``feature_secrets_enabled``
lists, because both lanes mount those. Contract-tier identifiers remain optional
operator mappings. Secret values are never read by this checker;
secure bootstrap is responsible for validating identifiers before writing them
to Secrets Manager.

Examples:

  python scripts/release/check_staging_lane_contract.py \
    --profile staging --deployment-lane full

  python scripts/release/check_staging_lane_contract.py \
    --profile staging --deployment-lane pilot --check-runtime-wiring

  python scripts/release/check_staging_lane_contract.py \
    --profile staging --deployment-lane pilot --check-runtime-wiring \
    --require-aws-price-secrets
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml


ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "deployment_profiles.yaml"
BOOTSTRAP_PATH = ROOT / "scripts" / "bootstrap_aws_secrets.py"
ECS_PATH = ROOT / "infra" / "aws" / "terraform" / "modules" / "ecs" / "main.tf"
STAGING_TFVARS_PATH = ROOT / "infra" / "aws" / "terraform" / "profiles" / "staging.tfvars"

ALLOWED_LANES = frozenset({"full", "pilot"})
PUBLIC_SURFACES = frozenset({
    "olympus_marketing",
    "aether_marketing",
    "aether_docs",
    "aether_app",
    "aether_status",
})
PILOT_DEFERRED = frozenset({
    "kyber_operator_ui",
    "kyber_workforce_identity",
    "google_workforce_credentials",
    "google_oidc",
    "gcp_hosting",
})
PILOT_CONTROLS = frozenset({
    "aws_networking",
    "durable_aurora_postgres",
    "durable_persistence",
    "tenant_isolation",
    "secrets_manager",
    "stripe_billing",
    "stripe_webhooks",
    "stripe_entitlements",
    "cloudwatch_observability",
    "wake_sleep_lifecycle",
    "immutable_artifact_redeploy",
    "database_migrations",
    "full_staging_smoke",
})
REQUIRED_RUNTIME_ENV = (
    "STRIPE_BILLING_ENABLED",
    "STRIPE_PRICE_ALPHA",
    "STRIPE_PRICE_BETA",
    "STRIPE_PRICE_GAMMA",
    "STRIPE_PRICE_DELTA",
    "STRIPE_CHECKOUT_SUCCESS_URL",
    "STRIPE_CHECKOUT_CANCEL_URL",
    "STRIPE_PORTAL_RETURN_URL",
)
REQUIRED_HOSTED_RUNTIME_ENV = (
    "AETHER_ENV",
    "DEPLOYMENT_PROFILE",
    "AUTH0_DOMAIN",
    "AUTH0_API_AUDIENCE",
    "APP_URL",
    "CREDENTIAL_CIPHER",
    "CREDENTIAL_KMS_KEY_ID",
)
REQUIRED_SECRET_MOUNTS = (
    "stripe-secret-key",
    "stripe-webhook-secret",
    "stripe-price-alpha",
    "stripe-price-beta",
    "stripe-price-gamma",
    "stripe-price-delta",
)
REQUIRED_POPULATED_PRICE_SECRETS = (
    "stripe-price-alpha",
    "stripe-price-beta",
    "stripe-price-gamma",
    "stripe-price-delta",
)
# Yearly prices are mounted into pilot tasks only when the staging profile sets
# stripe_annual_prices_enabled = true; they then must hold a current version
# like the monthly prices, or ECS cannot start the task.
ANNUAL_PRICE_SECRETS = (
    "stripe-price-beta-annual",
    "stripe-price-gamma-annual",
    "stripe-price-delta-annual",
)
_ANNUAL_FLAG_RE = re.compile(
    r"^[ \t]*stripe_annual_prices_enabled[ \t]*=[ \t]*(true|false)[ \t]*(?:#.*)?$",
    re.MULTILINE,
)
# Optional feature keys, mounted into every staging task (both lanes) only when
# profiles/staging.tfvars lists them in feature_secrets_enabled. A listed key
# must hold a current version, or ECS cannot start the task.
FEATURE_SECRET_ENV = {
    "work-evidence-signing-key": "WORK_EVIDENCE_SIGNING_KEY",
    "serpapi-api-key": "SERPAPI_API_KEY",
    "dataforseo-login": "DATAFORSEO_LOGIN",
    "dataforseo-password": "DATAFORSEO_PASSWORD",
    "dune-api-key": "DUNE_API_KEY",
}
_FEATURE_LIST_RE = re.compile(
    r"^[ \t]*feature_secrets_enabled[ \t]*=[ \t]*\[(?P<body>[^\]]*)\]",
    re.MULTILINE,
)
_FEATURE_ITEM_RE = re.compile(r'^"([a-z0-9-]+)"$')
REQUIRED_STAGING_BASE_SECRETS = (
    "jwt-secret",
    "byok-encryption-key",
    "stripe-secret-key",
    "stripe-webhook-secret",
    "oracle-signer-private-key",
    "watermark-secret-key",
    "canary-secret-seed",
    "extraction-canary-seed",
    "sdk-config-secret",
    "first-admin-bootstrap-token",
    "jwt-secret-previous",
    "byok-encryption-key-previous",
)
REQUIRED_FULL_STAGING_SECRETS = REQUIRED_STAGING_BASE_SECRETS + (
    "kyber-google-client-id",
    "kyber-google-client-secret",
)
REQUIRED_PILOT_STAGING_SECRETS = REQUIRED_STAGING_BASE_SECRETS + REQUIRED_POPULATED_PRICE_SECRETS
Runner = Callable[..., subprocess.CompletedProcess[str]]


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def load_config(path: Path = CONFIG_PATH) -> Mapping[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = yaml.safe_load(handle)
    return _mapping(value)


def _contains_all(values: Any, required: set[str]) -> bool:
    return isinstance(values, list) and required <= set(values)


def staging_annual_prices_enabled(tfvars_text: str | None = None) -> bool:
    """Return the staging profile's stripe_annual_prices_enabled value.

    The root variable defaults to false, so an absent assignment is off. More
    than one assignment is ambiguous and is rejected rather than guessed.
    """
    text = tfvars_text if tfvars_text is not None else STAGING_TFVARS_PATH.read_text(encoding="utf-8")
    values = _ANNUAL_FLAG_RE.findall(text)
    if len(values) > 1:
        raise ValueError("profiles/staging.tfvars assigns stripe_annual_prices_enabled more than once")
    return bool(values) and values[0] == "true"


def staging_feature_secrets(tfvars_text: str | None = None) -> tuple[str, ...]:
    """Return the optional feature keys profiles/staging.tfvars mounts.

    The root variable defaults to an empty list, so an absent assignment
    mounts none. A repeated assignment, an unknown or duplicated name, or an
    entry that is not a plain quoted name is rejected rather than guessed.
    """
    text = tfvars_text if tfvars_text is not None else STAGING_TFVARS_PATH.read_text(encoding="utf-8")
    matches = _FEATURE_LIST_RE.findall(text)
    if len(matches) > 1:
        raise ValueError("profiles/staging.tfvars assigns feature_secrets_enabled more than once")
    if not matches:
        if re.search(r"^[ \t]*feature_secrets_enabled[ \t]*=", text, re.MULTILINE):
            raise ValueError("profiles/staging.tfvars feature_secrets_enabled must be a literal list")
        return ()
    names: list[str] = []
    for raw in matches[0].split("\n"):
        line = raw.split("#", 1)[0]
        for item in (part.strip() for part in line.split(",")):
            if not item:
                continue
            found = _FEATURE_ITEM_RE.fullmatch(item)
            if found is None:
                raise ValueError(f"profiles/staging.tfvars feature_secrets_enabled has an unreadable entry: {item!r}")
            name = found.group(1)
            if name not in FEATURE_SECRET_ENV:
                raise ValueError(f"profiles/staging.tfvars feature_secrets_enabled lists an unknown key: {name}")
            if name in names:
                raise ValueError(f"profiles/staging.tfvars feature_secrets_enabled lists {name} twice")
            names.append(name)
    return tuple(names)


def required_populated_price_secrets(*, annual_prices_enabled: bool) -> tuple[str, ...]:
    """Price-ID secrets that pilot tasks mount and that must hold a value."""
    return REQUIRED_POPULATED_PRICE_SECRETS + (ANNUAL_PRICE_SECRETS if annual_prices_enabled else ())


def contract_errors(
    data: Mapping[str, Any],
    *,
    profile: str = "staging",
    deployment_lane: str = "full",
) -> list[str]:
    """Return structural lane errors without inspecting infrastructure."""
    errors: list[str] = []
    profiles = _mapping(data.get("profiles"))
    if profile not in profiles:
        return [f"unknown deployment profile: {profile}"]

    if deployment_lane not in ALLOWED_LANES:
        errors.append(
            f"deployment_lane must be one of {sorted(ALLOWED_LANES)}, got {deployment_lane!r}"
        )

    # The lane selector is a staging-only overlay. Other Terraform profiles
    # retain their historical profile-only invocation surface and must not
    # accidentally acquire staging lane semantics.
    if profile != "staging":
        if deployment_lane in ALLOWED_LANES:
            errors.append(
                f"deployment_lane={deployment_lane} is valid only with deployment_profile=staging"
            )
        return errors

    staging = _mapping(profiles[profile])
    if staging.get("class") != "staging":
        errors.append("staging deployment profile must remain class: staging")
    if staging.get("environment") != "staging":
        errors.append("staging deployment profile must declare environment: staging")

    lane_contract = _mapping(staging.get("deployment_lane"))
    allowed = set(lane_contract.get("allowed") or [])
    if allowed != set(ALLOWED_LANES):
        errors.append(
            f"staging.deployment_lane.allowed must be {sorted(ALLOWED_LANES)}, got {sorted(allowed)}"
        )
    if lane_contract.get("default") != "full":
        errors.append("staging.deployment_lane.default must remain full")
    valid_when = _mapping(lane_contract.get("valid_when"))
    if valid_when != {"profile": "staging", "environment": "staging"}:
        errors.append(
            "staging.deployment_lane.valid_when must bind the token to profile=staging and environment=staging"
        )

    lanes = _mapping(staging.get("deployment_lanes"))
    if set(lanes) != set(ALLOWED_LANES):
        errors.append("staging.deployment_lanes must declare exactly full and pilot")
        return errors
    full = _mapping(lanes.get("full"))
    if full.get("state_namespace") != "staging":
        errors.append("staging.deployment_lanes.full must use state_namespace: staging")

    pilot = _mapping(lanes.get("pilot"))
    if pilot.get("base_lane") != "full":
        errors.append("staging.deployment_lanes.pilot must extend base_lane: full")
    if pilot.get("state_namespace") != "staging":
        errors.append("staging.deployment_lanes.pilot must use state_namespace: staging")
    if not _contains_all(pilot.get("required_surfaces"), set(PUBLIC_SURFACES)):
        errors.append("staging pilot must require all five Aether/Olympus public surfaces")
    if not _contains_all(pilot.get("required_controls"), set(PILOT_CONTROLS)):
        errors.append("staging pilot is missing one or more complete-AWS-staging controls")
    if set(pilot.get("deferred_capabilities") or []) != set(PILOT_DEFERRED):
        errors.append(
            "staging pilot deferred_capabilities must be exactly the Kyber/workforce and GCP/Google deferrals"
        )

    stripe = _mapping(pilot.get("stripe_contract"))
    if stripe.get("enabled") is not True:
        errors.append("staging pilot Stripe billing must be enabled")
    if stripe.get("fail_closed_if_unwired") is not True:
        errors.append("staging pilot Stripe contract must fail closed when runtime wiring is incomplete")
    if not _contains_all(stripe.get("required_runtime_env"), set(REQUIRED_RUNTIME_ENV)):
        errors.append("staging pilot Stripe contract is missing required runtime environment names")
    if not _contains_all(stripe.get("required_secret_mounts"), set(REQUIRED_SECRET_MOUNTS)):
        errors.append("staging pilot Stripe contract is missing required ECS secret mounts")
    if set(stripe.get("required_populated_secret_mounts") or []) != set(REQUIRED_POPULATED_PRICE_SECRETS):
        errors.append("staging pilot must require populated four self-service Stripe test price secrets")
    if stripe.get("secret_registry_source") != "scripts/bootstrap_aws_secrets.py":
        errors.append("staging pilot Stripe contract must reference the bootstrap secret registry")
    if stripe.get("ecs_mount_source") != "infra/aws/terraform/modules/ecs/main.tf":
        errors.append("staging pilot Stripe contract must reference ECS secret wiring")

    return errors


def runtime_wiring_errors(
    *,
    bootstrap_text: str,
    ecs_text: str,
    annual_prices_enabled: bool = False,
) -> list[str]:
    """Find missing static Stripe registry/runtime wiring for the pilot lane."""
    errors: list[str] = []
    for env_name, secret_name in (
        ("STRIPE_SECRET_KEY", "stripe-secret-key"),
        ("STRIPE_WEBHOOK_SECRET", "stripe-webhook-secret"),
        ("STRIPE_PRICE_ALPHA", "stripe-price-alpha"),
        ("STRIPE_PRICE_BETA", "stripe-price-beta"),
        ("STRIPE_PRICE_GAMMA", "stripe-price-gamma"),
        ("STRIPE_PRICE_DELTA", "stripe-price-delta"),
        ("STRIPE_PRICE_EPSILON", "stripe-price-epsilon"),
        ("STRIPE_PRICE_OMICRON", "stripe-price-omicron"),
        ("STRIPE_PRICE_OMEGA", "stripe-price-omega"),
        ("STRIPE_PRICE_BETA_ANNUAL", "stripe-price-beta-annual"),
        ("STRIPE_PRICE_GAMMA_ANNUAL", "stripe-price-gamma-annual"),
        ("STRIPE_PRICE_DELTA_ANNUAL", "stripe-price-delta-annual"),
    ):
        registry_token = f'"{env_name}": "{secret_name}"'
        if registry_token not in bootstrap_text:
            errors.append(f"bootstrap registry missing {env_name} -> {secret_name}")

    for env_name in REQUIRED_HOSTED_RUNTIME_ENV + REQUIRED_RUNTIME_ENV:
        if env_name not in ecs_text:
            errors.append(f"ECS runtime wiring missing {env_name}")

    for secret_name, env_name in FEATURE_SECRET_ENV.items():
        if f'"{env_name}": "{secret_name}"' not in bootstrap_text:
            errors.append(f"bootstrap registry missing {env_name} -> {secret_name}")
        if not re.search(rf'"{re.escape(secret_name)}"\s*=\s*"{re.escape(env_name)}"', ecs_text):
            errors.append(f"ECS feature secret mapping missing aether/{secret_name} -> {env_name}")

    mounts = REQUIRED_SECRET_MOUNTS + (ANNUAL_PRICE_SECRETS if annual_prices_enabled else ())
    for secret_name in mounts:
        lookup = re.compile(
            rf"lookup\(\s*var\.secret_arns\s*,\s*[\"']{re.escape(secret_name)}[\"']"
        )
        if not lookup.search(ecs_text):
            errors.append(f"ECS secret mount missing aether/{secret_name}")
    return errors


def _aws_json(
    args: list[str],
    *,
    runner: Runner = subprocess.run,
) -> tuple[dict[str, Any] | None, str | None]:
    result = runner(
        ["aws", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None, "AWS Secrets Manager metadata request failed"
    try:
        value = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return None, "AWS Secrets Manager returned invalid metadata"
    return _mapping(value), None


def aws_price_secret_errors(
    *,
    annual_prices_enabled: bool = False,
    runner: Runner = subprocess.run,
) -> list[str]:
    """Check required price secret metadata without reading secret values."""
    errors: list[str] = []
    for secret_name in required_populated_price_secrets(annual_prices_enabled=annual_prices_enabled):
        metadata, error = _aws_json(
            [
                "secretsmanager",
                "describe-secret",
                "--secret-id",
                f"aether/{secret_name}",
                "--output",
                "json",
            ],
            runner=runner,
        )
        if error or metadata is None:
            errors.append(f"required Stripe test price secret aether/{secret_name} is missing or unreadable")
            continue
        if metadata.get("DeletedDate") is not None:
            errors.append(f"required Stripe test price secret aether/{secret_name} is pending deletion")
            continue
        versions = _mapping(metadata.get("VersionIdsToStages"))
        if not any("AWSCURRENT" in (stages or []) for stages in versions.values()):
            errors.append(f"required Stripe test price secret aether/{secret_name} has no AWSCURRENT version")
    # Secret values intentionally are not read by CI. The secure bootstrap
    # path validates real identifiers before writing them; this preflight only
    # proves that the current version exists and is not pending deletion.

    return errors


def aws_staging_secret_errors(
    *,
    deployment_lane: str,
    annual_prices_enabled: bool = False,
    feature_secrets: tuple[str, ...] = (),
    runner: Runner = subprocess.run,
) -> list[str]:
    """Check all ECS-mounted staging secret metadata without reading values."""
    if deployment_lane == "pilot":
        required = REQUIRED_PILOT_STAGING_SECRETS + (ANNUAL_PRICE_SECRETS if annual_prices_enabled else ())
    elif deployment_lane == "full":
        required = REQUIRED_FULL_STAGING_SECRETS
    else:
        return [f"unsupported staging deployment lane: {deployment_lane}"]
    required = required + tuple(feature_secrets)

    errors: list[str] = []
    for secret_name in required:
        metadata, error = _aws_json(
            [
                "secretsmanager",
                "describe-secret",
                "--secret-id",
                f"aether/{secret_name}",
                "--output",
                "json",
            ],
            runner=runner,
        )
        if error or metadata is None:
            errors.append(f"required staging secret aether/{secret_name} is missing or unreadable")
            continue
        if metadata.get("DeletedDate") is not None:
            errors.append(f"required staging secret aether/{secret_name} is pending deletion")
            continue
        versions = _mapping(metadata.get("VersionIdsToStages"))
        if not any("AWSCURRENT" in (stages or []) for stages in versions.values()):
            errors.append(f"required staging secret aether/{secret_name} has no AWSCURRENT version")
    return errors


def validate(
    *,
    profile: str = "staging",
    deployment_lane: str = "full",
    check_runtime_wiring: bool = False,
    require_aws_price_secrets: bool = False,
    require_aws_staging_secrets: bool = False,
    data: Mapping[str, Any] | None = None,
    bootstrap_text: str | None = None,
    ecs_text: str | None = None,
    tfvars_text: str | None = None,
    runner: Runner = subprocess.run,
) -> list[str]:
    data = data if data is not None else load_config()
    errors = contract_errors(data, profile=profile, deployment_lane=deployment_lane)

    if check_runtime_wiring and profile == "staging" and deployment_lane == "pilot":
        bootstrap = bootstrap_text if bootstrap_text is not None else BOOTSTRAP_PATH.read_text(encoding="utf-8")
        ecs = ecs_text if ecs_text is not None else ECS_PATH.read_text(encoding="utf-8")
        errors.extend(
            runtime_wiring_errors(
                bootstrap_text=bootstrap,
                ecs_text=ecs,
                annual_prices_enabled=staging_annual_prices_enabled(tfvars_text),
            )
        )
    if require_aws_price_secrets:
        if deployment_lane != "pilot" or profile != "staging":
            errors.append("AWS Stripe price preflight is valid only for deployment_profile=staging and deployment_lane=pilot")
        else:
            errors.extend(
                aws_price_secret_errors(
                    annual_prices_enabled=staging_annual_prices_enabled(tfvars_text),
                    runner=runner,
                )
            )
    if require_aws_staging_secrets:
        if profile != "staging":
            errors.append("AWS staging secret preflight is valid only for deployment_profile=staging")
        else:
            errors.extend(
                aws_staging_secret_errors(
                    deployment_lane=deployment_lane,
                    annual_prices_enabled=staging_annual_prices_enabled(tfvars_text),
                    feature_secrets=staging_feature_secrets(tfvars_text),
                    runner=runner,
                )
            )
    return sorted(set(errors))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="staging")
    parser.add_argument("--deployment-lane", default="full")
    parser.add_argument("--check-runtime-wiring", action="store_true")
    parser.add_argument("--require-aws-price-secrets", action="store_true")
    parser.add_argument("--require-aws-staging-secrets", action="store_true")
    parser.add_argument(
        "--print-feature-secrets",
        action="store_true",
        help="print the optional feature keys profiles/staging.tfvars mounts, one per line, and exit",
    )
    args = parser.parse_args(argv)

    if args.print_feature_secrets:
        try:
            names = staging_feature_secrets()
        except (OSError, ValueError) as exc:
            print(f"::error::could not read feature_secrets_enabled: {exc}", file=sys.stderr)
            return 1
        for name in names:
            print(name)
        return 0

    try:
        errors = validate(
            profile=args.profile,
            deployment_lane=args.deployment_lane,
            check_runtime_wiring=args.check_runtime_wiring,
            require_aws_price_secrets=args.require_aws_price_secrets,
            require_aws_staging_secrets=args.require_aws_staging_secrets,
        )
    except (FileNotFoundError, OSError, ValueError, yaml.YAMLError) as exc:
        print(f"::error::staging deployment lane contract could not load its inputs: {exc}", file=sys.stderr)
        return 1

    if errors:
        print("::error::staging deployment lane contract failed closed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    checked = " with static Stripe runtime wiring" if args.check_runtime_wiring else ""
    aws_checked = " and current-version AWS Stripe price secrets" if args.require_aws_price_secrets else ""
    print(
        f"staging deployment lane contract valid: profile={args.profile} "
        f"deployment_lane={args.deployment_lane}, state_namespace=staging{checked}{aws_checked}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

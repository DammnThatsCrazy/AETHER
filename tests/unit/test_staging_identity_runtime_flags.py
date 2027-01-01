"""Staging tasks must carry the identity runtime flags the staging manifest turns on.

config/release/feature_flags/staging.yaml declares the Identity Continuity runtime
"staging ON for proof", but those flags default off in settings.py and nothing
passed them to the ECS task. Staging therefore ran with identity resolution
disabled (rehearsal run 43365158651). The ECS module now sets them on staging
tasks only; this test keeps every required identity flag in that list.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ECS = ROOT / "infra/aws/terraform/modules/ecs/main.tf"
STAGING_FLAGS = ROOT / "config/release/feature_flags/staging.yaml"
SETTINGS = ROOT / "services/api/config/settings.py"


# Named here, not read back from the manifest: a check against the same file
# could never notice a flag being dropped from it.
REQUIRED_IDENTITY_FLAGS = frozenset({
    "IDENTITY_RESOLUTION_ENABLED",
    "IDENTITY_AUTO_MERGE_ENABLED",
    "IDENTITY_MANUAL_REVIEW_ENABLED",
    "IDENTITY_CONFLICT_DETECTION_ENABLED",
    "IDENTITY_SPLIT_ENABLED",
    "IDENTITY_MANUAL_SPLIT_ENABLED",
    "IDENTITY_AUTO_SPLIT_CANDIDATES_ENABLED",
    "SDK_LATE_BINDING_ENABLED",
    "ANONYMOUS_TO_KNOWN_BINDING_ENABLED",
    "MULTI_SDK_IDENTITY_STITCHING_ENABLED",
    "CONNECTOR_BACKFILL_IDENTITY_RESOLUTION_ENABLED",
    "PROJECTION_RESTATEMENT_ENABLED",
    "CAMPAIGN_RESTATEMENT_ENABLED",
    "VALUE_RESTATEMENT_ENABLED",
    "IDENTITY_EXPLAINABILITY_ENABLED",
    "TENANT_IDENTITY_ACTIVATION_DASHBOARD_ENABLED",
    "JOURNEY_HANDOFF_ENABLED",
    "JOURNEY_ACTIVITY_REBUILD_ENABLED",
    "AETHER_AGENT_DEPLOYMENT_REGISTRY_ENABLED",
    "AETHER_VENUE_ACCOUNT_LINKS_ENABLED",
    "AETHER_PROPAGATION_LENS_ENABLED",
    "AETHER_EXTERNAL_AGENT_TELEMETRY_ENABLED",
    "AGENTIC_OBS_CANONICAL_SPINE_ENABLED",
    "AETHER_ACTIVATION_ENABLED",
    "AETHER_AI_EXECUTION_FACTS_ENABLED",
    "AETHER_BACKEND_EPISODE_ENGINE_ENABLED",
    "AETHER_OBSERVATION_ENVELOPE_ENABLED",
    "AETHER_UNIVERSAL_INGRESS_GATEWAY_ENABLED",
    "AETHER_PAYMENT_RAILS_ENABLED",
    "AETHER_PROVIDER_STRIPE_ENABLED",
    "AETHER_PROVIDER_COINBASE_ENABLED",
    "AETHER_PROVIDER_MOONPAY_ENABLED",
    "AETHER_PROVIDER_BRIDGE_ENABLED",
    "AETHER_PROVIDER_PRIVY_ENABLED",
    "AETHER_SOCIAL360_ENABLED",
    "AETHER_AGENT_BEHAVIOR_JOBS_ENABLED",
    "FEATURE_FLOW_TRACE",
    "AETHER_CLUSTER_TARGETING_INTELLIGENCE_ENABLED",
    "IG_COMMERCE_LAYER",
    "AETHER_CAMPAIGN_SOURCE_SYNC_ENABLED",
})


def _manifest_task_environment() -> list[str]:
    flags = yaml.safe_load(STAGING_FLAGS.read_text(encoding="utf-8"))["runtime"]["flags"]
    return list(flags["task_environment"])


def test_every_required_identity_flag_is_in_the_task_environment():
    # The manifest also carries non-identity flags, so this is a subset check.
    assert REQUIRED_IDENTITY_FLAGS <= set(_manifest_task_environment())


def test_task_environment_has_no_duplicates():
    flags = _manifest_task_environment()
    assert len(flags) == len(set(flags))


def test_ecs_reads_the_task_environment_from_the_manifest():
    # The ECS module derives the flags from the manifest instead of keeping a
    # copy, so adding a flag to task_environment switches it on in staging.
    source = ECS.read_text(encoding="utf-8")
    assert re.search(
        r'staging_identity_runtime_flags = yamldecode\(\s*file\("\$\{path\.module\}/\.\./\.\./\.\./\.\./\.\./'
        r'config/release/feature_flags/staging\.yaml"\)\s*\)\.runtime\.flags\.task_environment',
        source,
    )
    resolved = (ECS.parent / "../../../../../config/release/feature_flags/staging.yaml").resolve()
    assert resolved == STAGING_FLAGS.resolve()
    assert '"IDENTITY_RESOLUTION_ENABLED"' not in source  # no hand-kept copy


def test_identity_flags_are_default_off_so_the_env_is_load_bearing():
    settings = SETTINGS.read_text(encoding="utf-8")
    for flag in _manifest_task_environment():
        assert re.search(rf'_env_bool\(\s*"{flag}",\s*False\s*\)', settings), (
            f"{flag} is not a default-off setting; the staging env would not change it"
        )


def test_identity_flags_reach_every_staging_task_and_only_staging():
    source = ECS.read_text(encoding="utf-8")
    assert re.search(
        r'identity_runtime_environment = var\.deployment_profile == "staging" \? \[.*?\] : \[\]',
        source, re.S,
    )
    # Backend and worker container definitions both merge the lane locals.
    assert source.count("local.identity_runtime_environment,") == 2
    assert source.count("local.kyber_runtime_environment,") == 2


def test_terraform_revisions_carry_the_deployment_identity():
    # Delivery sets AETHER_DEPLOYMENT_ID on the revisions it registers; a
    # Terraform-registered revision rolled out without delivery used to lack
    # it, and the staging proof capture then answered 503.
    source = ECS.read_text(encoding="utf-8")
    assert re.search(
        r'deployment_identity_environment = \[\s*\{ name = "AETHER_DEPLOYMENT_ID", value = var\.backend_image_digest \},\s*\]',
        source,
    )
    assert source.count("local.deployment_identity_environment,") == 2


def _validate_staging_manifest_with(tmp_path, mutate) -> list[str]:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "check_resolved_feature_flags", ROOT / "scripts/release/check_resolved_feature_flags.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # validate() only uses ROOT to label the manifest; settings and pyproject
    # paths were already resolved against the real repository at import.
    module.ROOT = tmp_path
    data = yaml.safe_load(STAGING_FLAGS.read_text(encoding="utf-8"))
    mutate(data["runtime"]["flags"])
    path = tmp_path / "staging.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return module.validate(path)


def test_validator_rejects_task_environment_flags_that_are_not_on(tmp_path):
    def drop_from_on(flags):
        flags["on"].remove("IDENTITY_RESOLUTION_ENABLED")
    errors = _validate_staging_manifest_with(tmp_path, drop_from_on)
    assert any("task_environment flags must also be ON" in e for e in errors), errors


def test_validator_rejects_default_on_flags_in_task_environment(tmp_path):
    def add_default_on(flags):
        flags["task_environment"].append("TRUST_PLANE_ENABLED")
    errors = _validate_staging_manifest_with(tmp_path, add_default_on)
    assert any("only default-off flags" in e for e in errors), errors


def test_validator_accepts_the_checked_in_manifest(tmp_path):
    assert _validate_staging_manifest_with(tmp_path, lambda flags: None) == []


def test_staging_runs_the_graph_mutation_gateway_in_shadow():
    # Decision (convergence plan C2): staging ledgers graph writes in shadow;
    # production keeps the source default (off).
    settings_map = yaml.safe_load(STAGING_FLAGS.read_text(encoding="utf-8"))["runtime"]["flags"]["task_settings"]
    assert settings_map["AETHER_MUTATION_GATEWAY_MODE"] == "shadow"
    source = ECS.read_text(encoding="utf-8")
    assert ".runtime.flags.task_settings" in source
    assert 'var.deployment_profile == "staging" ? [\n    for name, value in local.staging_task_settings' in source
    assert source.count("local.staging_task_settings_environment,") == 2  # api + worker task definitions
    assert '_env("AETHER_MUTATION_GATEWAY_MODE", "off")' in SETTINGS.read_text(encoding="utf-8")

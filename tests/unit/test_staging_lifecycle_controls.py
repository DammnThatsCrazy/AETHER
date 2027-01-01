"""Staging must wake only through a reviewed plan, and must never stay awake.

Structural controls over `.github/workflows/staging-lifecycle.yml` and
`.github/workflows/staging-ttl-guard.yml`, in the style of
`test_release_workflow_controls.py`: raw workflow text where a substring is
unambiguous, parsed YAML wherever a substring assertion would be too weak to
mean anything (job graphs, `if:` conditions, step ordering, numeric bounds).
"""

import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = ROOT / ".github" / "workflows"

LIFECYCLE = "staging-lifecycle.yml"
TTL_GUARD = "staging-ttl-guard.yml"
PROMOTE_WORKFLOW = "terraform-promote.yml"
PROMOTE_PATH = ".github/workflows/terraform-promote.yml"

# Every numeric bound the TTL guard declares. Each one must reach an
# enforcement decision; a bound that is only echoed is a control in name only.
TTL_BOUNDS = (
    "DEFAULT_MAX_AWAKE_HOURS",
    "MAX_AWAKE_HOURS_CAP",
    "MAX_EXTENSION_HOURS",
    "MAX_TOTAL_AWAKE_HOURS",
)

LIFECYCLE_ACTIONS = (
    "plan-wake",
    "apply-wake",
    "validate",
    "plan-sleep",
    "apply-sleep",
    "full-rehearsal",
)

# Every field terraform-promote.yml records with the reviewed plan. A caller that
# hands a plan to an apply must have looked at all of them.
REVIEWED_EVIDENCE = (
    "reviewed.tfplan",
    "reviewed.tfplan.json",
    "reviewed.tfplan.txt",
    "reviewed.tfplan.sha256",
    "reviewed.commit",
    "reviewed.profile",
    "reviewed.deployment-lane",
    "reviewed.terraform-version",
    "reviewed.lock.sha256",
    "reviewed.state-key",
    "reviewed.state-bucket",
    "reviewed.state-lock-table",
    "reviewed.created-utc",
    "reviewed.expires-utc",
    "reviewed.resources.json",
    "reviewed.policy.txt",
    "reviewed.cost.txt",
    "reviewed.staging-state",
)


def _workflow(name: str) -> str:
    # The shared helper is the dispatch command: treat it as `gh workflow run` so
    # every dispatch assertion (including the no-dispatch-from-a-timer guard)
    # still covers helper calls.
    text = (WORKFLOW_DIR / name).read_text(encoding="utf-8")
    return text.replace("scripts/ci/dispatch_workflow.sh", "gh workflow run")


def _workflow_yaml(name: str) -> dict:
    return yaml.safe_load(_workflow(name))


def _triggers(doc: dict) -> set[str]:
    # YAML 1.1 parses the bare key `on:` as the boolean True.
    on = doc.get("on", doc.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(on)
    if isinstance(on, dict):
        return set(on)
    return set()


def _on(doc: dict) -> dict:
    return doc.get("on", doc.get(True))


def _steps(doc: dict, job: str) -> list[dict]:
    return list(doc["jobs"][job].get("steps") or [])


def _job_script(doc: dict, job: str) -> str:
    return "\n".join(s["run"] for s in _steps(doc, job) if s.get("run"))


def _all_run_blocks(doc: dict):
    for job_name, job in (doc.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            if step.get("run"):
                yield job_name, step.get("name", "<unnamed>"), step["run"]


def _dispatch_steps(doc: dict) -> list[tuple[str, dict]]:
    """Every step that dispatches another workflow, with its owning job."""
    found = []
    for job_name, job in (doc.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            if step.get("run") and "gh workflow run" in step["run"]:
                found.append((job_name, step))
    return found


def _dispatch_invocations(run: str) -> list[str]:
    """Each `gh workflow run ...` invocation, backslash-continuations joined."""
    joined = re.sub(r"\\\n\s*", " ", run)
    return [
        line.strip()[line.index("gh workflow run") :]
        for line in joined.splitlines()
        if "gh workflow run" in line
    ]


def test_lifecycle_dispatches_bind_to_the_run_returned_by_github() -> None:
    """Concurrent workflow dispatches must never be matched by a watermark."""
    text = _workflow(LIFECYCLE)
    assert "before_id" not in text
    assert "reconcile_before_id" not in text
    assert "select(.id >" not in text
    assert text.count("actions/runs/([0-9]+)") == text.count("gh workflow run")
    assert text.count("did not return its created run URL") >= 1
    assert text.count("refusing ambiguous correlation") >= 1


def _referenced_text(doc: dict) -> str:
    """Everything in the workflow that can actually READ a value.

    `run:` bodies, `if:` conditions, step `env:` bindings and action inputs.
    Deliberately excludes the declaration blocks, so a knob that is declared and
    never consulted does not look consulted.
    """
    parts: list[str] = []
    for _job_name, job in (doc.get("jobs") or {}).items():
        if job.get("if"):
            parts.append(str(job["if"]))
        for name, value in (job.get("env") or {}).items():
            parts.append(f"{name}: {value}")
        for step in job.get("steps") or []:
            if step.get("if"):
                parts.append(str(step["if"]))
            if step.get("run"):
                parts.append(step["run"])
            for name, value in (step.get("env") or {}).items():
                parts.append(f"{name}: {value}")
            if step.get("with"):
                parts.append(yaml.safe_dump(step["with"]))
    return "\n".join(parts)


def _guard_step(step_id_or_name: str) -> dict:
    doc = _workflow_yaml(TTL_GUARD)
    return next(
        s
        for s in _steps(doc, "guard")
        if s.get("id") == step_id_or_name or s.get("name") == step_id_or_name
    )


def _embedded_python(run: str) -> str:
    """The `python - <<'PY' ... PY` body embedded in a run block."""
    assert "<<'PY'" in run, "the run block embeds no python heredoc"
    return run.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]


def _run_lease_script(lease: str) -> dict:
    """Execute the guard's real lease-expiry script against one lease value."""
    env = dict(
        os.environ,
        LEASE=lease,
        DEFAULT_MAX_AWAKE_HOURS="4",
        MAX_AWAKE_HOURS_CAP="8",
        MAX_TOTAL_AWAKE_HOURS="12",
    )
    result = subprocess.run(
        [sys.executable, "-c", _embedded_python(_guard_step("state")["run"])],
        capture_output=True, text=True, env=env,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _hours_from_now(hours: float) -> str:
    moment = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _lease(since_hours: float, until_hours: float, extensions: int = 0) -> str:
    return json.dumps({
        "awake_since": _hours_from_now(since_hours),
        "awake_until": _hours_from_now(until_hours),
        "extensions": extensions,
    })


def _enables_strict_bash(run: str) -> bool:
    """A real `set -euo pipefail`; a comment mentioning pipefail does not count."""
    for line in run.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        return bool(re.match(r"set\s+-\S*e\S*u\S*", stripped)) and "pipefail" in stripped
    return False


# ---------------------------------------------------------------------------
# The action surface
# ---------------------------------------------------------------------------


def test_lifecycle_declares_every_required_action_and_nothing_else():
    doc = _workflow_yaml(LIFECYCLE)
    options = _on(doc)["workflow_dispatch"]["inputs"]["action"]["options"]
    assert set(options) == set(LIFECYCLE_ACTIONS), f"action surface drifted: {options}"


def test_every_action_is_actually_routed_to_work():
    """An option nobody branches on is a lie in the dispatch form."""
    doc = _workflow_yaml(LIFECYCLE)
    router = next(
        s for s in _steps(doc, "select-profile") if s.get("id") == "route"
    )
    run = router["run"]
    for action in LIFECYCLE_ACTIONS:
        assert re.search(rf"^\s*{re.escape(action)}\)", run, re.M), (
            f"lifecycle action {action} has no routing branch"
        )
    # An unrecognised action is rejected rather than silently doing nothing.
    assert "unknown lifecycle action" in run
    assert re.search(r"\*\)\s*echo .*unknown lifecycle action.*exit 1", run)

    # Each routing flag actually gates a job.
    flags = {
        "plan_wake": "wake-plan",
        "do_validate": "wake-validate",
        "apply_wake": "wake-apply",
        "rehearse": "rehearse",
        "plan_sleep": "sleep",
    }
    for flag, job in flags.items():
        condition = str(doc["jobs"][job]["if"])
        assert f"outputs.{flag}" in condition, f"{job} is not gated on {flag}"
    # apply_sleep gates the apply step inside the fail-safe sleep job.
    apply_step = next(s for s in _steps(doc, "sleep") if s.get("id") == "sleep-apply")
    assert "outputs.apply_sleep == 'true'" in str(apply_step["if"])


def test_lifecycle_and_guard_are_shaped_like_the_repo_expects():
    for name in (LIFECYCLE, TTL_GUARD):
        doc = _workflow_yaml(name)
        expected_permissions = (
            {"contents": "read", "actions": "write"}
            if name == LIFECYCLE
            else {"contents": "read"}
        )
        assert doc["permissions"] == expected_permissions, f"{name} top-level permissions"
        assert doc["concurrency"]["group"], f"{name} has no concurrency group"
        assert doc["concurrency"]["cancel-in-progress"] is False, (
            f"{name} may cancel a lifecycle run mid-mutation"
        )
        # id-token: write only where AWS OIDC is actually assumed.
        for job_name, job in doc["jobs"].items():
            assumes_aws = any(
                str(s.get("uses", "")).startswith("aws-actions/configure-aws-credentials")
                for s in job.get("steps") or []
            )
            grants_oidc = (job.get("permissions") or {}).get("id-token") == "write"
            assert grants_oidc == assumes_aws, (
                f"{name}:{job_name} id-token grant ({grants_oidc}) does not match "
                f"its AWS credential use ({assumes_aws})"
            )


def test_lifecycle_is_dispatch_only():
    assert _triggers(_workflow_yaml(LIFECYCLE)) == {"workflow_dispatch"}


def test_staging_candidate_verification_uses_candidate_commit_lockfile_identity():
    workflow = _workflow(LIFECYCLE)
    # Both wake-plan and rehearsal verification must resolve the candidate
    # lockfiles before hashing.  Relative paths preserve the identity recorded
    # by the candidate builder instead of changing it to the runner workspace's
    # absolute spelling, while the reviewed workflow checkout remains active.
    assert workflow.count('git fetch --no-tags origin "$sha"') >= 2
    assert workflow.count('git -C "${GITHUB_WORKSPACE}" show "$sha:package-lock.json" > package-lock.json') >= 2
    assert workflow.count('git -C "${GITHUB_WORKSPACE}" show "$sha:pyproject.toml" > pyproject.toml') >= 2
    assert 'git checkout --detach "$sha"' not in workflow
    assert workflow.count("--lockfile package-lock.json") >= 2
    assert workflow.count("--lockfile pyproject.toml") >= 2
    assert '--lockfile "${GITHUB_WORKSPACE}/package-lock.json"' not in workflow
    assert '--lockfile "${GITHUB_WORKSPACE}/pyproject.toml"' not in workflow


# ---------------------------------------------------------------------------
# No path applies without a reviewed, checksum-verified plan
# ---------------------------------------------------------------------------


def test_neither_new_workflow_runs_terraform_itself():
    """The reviewed promotion workflow stays the only place terraform runs."""
    for name in (LIFECYCLE, TTL_GUARD):
        for job, step, run in _all_run_blocks(_workflow_yaml(name)):
            where = f"{name}:{job}:{step}"
            assert "terraform apply" not in run, f"{where} applies terraform directly"
            assert "terraform plan" not in run, f"{where} plans terraform directly"
            assert "terraform init" not in run, f"{where} initialises terraform directly"
            assert "-auto-approve" not in run, f"{where} auto-approves terraform"


def test_every_terraform_mutation_is_a_dispatch_of_the_reviewed_workflow():
    doc = _workflow_yaml(LIFECYCLE)
    dispatches = _dispatch_steps(doc)
    assert dispatches, "the lifecycle no longer reaches terraform-promote at all"
    for job, step in dispatches:
            invocations = _dispatch_invocations(step["run"])
            assert invocations, f"{job}:{step.get('name')} has no parseable dispatch"
            for invocation in invocations:
                if '"$reconcile_workflow"' in invocation:
                    # The workflow builds a quoted argument array before the
                    # dispatch so secret names and KMS ARNs cannot be split by
                    # shell word parsing. Inspect the complete function body,
                    # not only the parser's abbreviated invocation token.
                    assert "staging_secret_names=" in step["run"]
                    assert "staging_secrets_kms_key_arn" in step["run"]
                    assert "confirm_staging_import=IMPORT-STAGING" in step["run"]
                    continue
                if "deploy.yml" in invocation:
                    assert job == "wake-apply"
                    assert step.get("id") == "delivery"
                    assert "-f delivery_mode=deploy" in invocation
                    assert '-f source_run_id="$RELEASE_RUN_ID"' in invocation
                    continue
                assert '"$PROMOTE_WORKFLOW"' in invocation, (
                    f"{job} dispatches something other than the reviewed workflow: {invocation}"
                )
                assert '-f profile="$STAGING_PROFILE"' in invocation, (
                    f"{job} dispatches without pinning the staging profile"
                )
    assert doc["env"]["PROMOTE_WORKFLOW"] == PROMOTE_WORKFLOW
    assert doc["env"]["PROMOTE_WORKFLOW_PATH"] == PROMOTE_PATH


def test_every_promotion_dispatch_job_can_dispatch_workflows():
    """Job-level permissions must not override the dispatch capability.

    The lifecycle grants actions: write at the workflow level, but GitHub job
    permissions replace (rather than merge with) that declaration. Keeping
    this assertion next to the dispatch-structure checks prevents a future
    job-level actions: read from turning every wake/apply/sleep handoff into
    an opaque HTTP 403.
    """
    doc = _workflow_yaml(LIFECYCLE)
    for job_name, _step in _dispatch_steps(doc):
        permissions = doc["jobs"][job_name].get("permissions") or {}
        assert permissions.get("actions") == "write", (
            f"{job_name} dispatches terraform-promote but lacks actions: write"
        )


def test_every_promotion_dispatch_job_has_a_workspace_checkout():
    """The gh CLI requires the checked-out workspace even for API dispatches."""
    doc = _workflow_yaml(LIFECYCLE)
    for job_name, _step in _dispatch_steps(doc):
        uses = [str(step.get("uses", "")) for step in _steps(doc, job_name)]
        assert any(use.startswith("actions/checkout@") for use in uses), (
            f"{job_name} dispatches terraform-promote without a checkout; "
            "gh cannot run from the runner workspace"
        )


def test_no_apply_is_dispatched_without_a_verified_plan_run_and_checksum():
    doc = _workflow_yaml(LIFECYCLE)
    applies = []
    for job, step in _dispatch_steps(doc):
        for invocation in _dispatch_invocations(step["run"]):
            if "-f action=apply" in invocation:
                applies.append((job, step, invocation))
    assert applies, "nothing in the lifecycle applies a reviewed plan any more"
    for job, step, invocation in applies:
        assert '-f plan_run_id="$PLAN_RUN_ID"' in invocation, f"{job} applies without a plan run"
        assert '-f plan_checksum="$PLAN_CHECKSUM"' in invocation, f"{job} applies without a checksum"
        run = step["run"]
        # Refuse to dispatch on an empty identity.
        assert "no verified plan_run_id" in run or "no verified sleep plan_run_id" in run
        assert "no verified plan_checksum" in run or "no verified sleep plan_checksum" in run
        # The checksum handed to the apply is produced by a verification step in
        # this workflow, never read straight off a dispatch input.
        checksum_source = step["env"]["PLAN_CHECKSUM"]
        assert "steps." in checksum_source or "needs." in checksum_source, (
            f"{job} takes its plan checksum from {checksum_source}"
        )
        assert "inputs.plan_checksum" not in checksum_source, (
            f"{job} would apply a plan checksum straight from the dispatch form"
        )


def test_the_full_reviewed_evidence_set_is_verified_before_any_apply_dispatch():
    doc = _workflow_yaml(LIFECYCLE)
    for job in ("wake-validate", "sleep"):
        script = _job_script(doc, job)
        for artefact in REVIEWED_EVIDENCE:
            assert artefact in script, f"{job} never inspects {artefact}"
        assert "sha256sum --check --status reviewed.tfplan.sha256" in script, (
            f"{job} does not re-check the recorded plan digest"
        )
        assert 'test "$(cat reviewed.profile)" = "$PROFILE"' in script
        assert (
            'test "$(cat reviewed.state-key)" = "profiles/${PROFILE}/terraform.tfstate"'
            in script
        )
        assert "^[0-9a-f]{40}$" in script, f"{job} accepts a non-sha reviewed commit"

    # ...and the verification precedes the dispatch, in both wake and sleep.
    wake_steps = [s.get("id") or s.get("name", "") for s in _steps(doc, "wake-apply")]
    wake_validate_ids = [s.get("id") for s in _steps(doc, "wake-validate")]
    assert "reviewed" in wake_validate_ids
    assert doc["jobs"]["wake-apply"]["needs"] == [
        "select-profile",
        "wake-plan",
        "wake-validate",
        "preflight-rehearsal-inputs",
    ]
    assert "needs.wake-validate.result == 'success'" in str(doc["jobs"]["wake-apply"]["if"]), (
        "wake-apply can run without a successful validation"
    )
    assert wake_steps, "wake-apply lost its steps"

    sleep_ids = [s.get("id") for s in _steps(doc, "sleep")]
    assert sleep_ids.index("sleep-verify") < sleep_ids.index("sleep-apply"), (
        "the sleep plan is applied before it is verified"
    )
    apply_step = next(s for s in _steps(doc, "sleep") if s.get("id") == "sleep-apply")
    assert "steps.sleep-verify.outputs.plan_checksum != ''" in str(apply_step["if"]), (
        "the sleep apply is not gated on a verified checksum"
    )


def test_a_dispatched_apply_never_re_plans():
    doc = _workflow_yaml(LIFECYCLE)
    for job, step in _dispatch_steps(doc):
        for invocation in _dispatch_invocations(step["run"]):
            if "-f action=apply" not in invocation:
                continue
            assert "-f action=plan" not in invocation, f"{job} dispatches plan and apply at once"
            # An apply dispatch carries no plan-shaping inputs: it can only
            # consume the stored plan the plan_run_id names.
            for planning_input in ("staging_state=", "backend_image_digest=", "ml_image_digest="):
                assert planning_input not in invocation, (
                    f"{job} passes {planning_input} to an apply, which would imply a re-plan"
                )
    # The upstream guarantee this relies on still holds.
    promote = _workflow_yaml(PROMOTE_WORKFLOW)
    assert "terraform plan" not in _job_script(promote, "apply")
    assert "terraform apply -input=false reviewed.tfplan" in _job_script(promote, "apply")


def test_plan_expiry_and_window_are_enforced_before_apply():
    doc = _workflow_yaml(LIFECYCLE)
    for job in ("wake-validate", "sleep"):
        script = _job_script(doc, job)
        assert '"$((expires_epoch - created_epoch))" -gt 86400' in script, (
            f"{job} accepts a plan claiming more than 24 hours of validity"
        )
        assert "reviewed.expires-utc" in script
        assert re.search(r'-ge "\$expires_epoch"', script), (
            f"{job} does not reject an already-expired plan"
        )


def test_the_wake_plan_pins_the_approved_release_digest():
    doc = _workflow_yaml(LIFECYCLE)
    script = _job_script(doc, "wake-plan")
    assert "release_manifest.py" in script, "the wake plan trusts an unverified digest"
    assert "--checksum" in script and "--expected-sha" in script
    assert "belongs to ${run_path}, not the delivery workflow" in script, (
        "any run may be passed off as the approved release"
    )
    assert "concluded ${run_conclusion}, not success" in script
    assert "does not match the approved release manifest" in script, (
        "a caller-supplied backend digest may diverge from the manifest"
    )


def test_rehearsal_release_must_match_this_main_sha_before_terraform_dispatch():
    doc = _workflow_yaml(LIFECYCLE)
    steps = _steps(doc, "wake-plan")
    resolve_index = next(
        index
        for index, step in enumerate(steps)
        if step.get("name") == "Resolve the backend image digest from the approved release manifest"
    )
    resolve = steps[resolve_index]
    script = resolve["run"]

    assert resolve["env"]["REHEARSE"] == "${{ needs.select-profile.outputs.rehearse }}"
    assert resolve["env"]["WORKFLOW_SHA"] == "${{ github.sha }}"
    assert resolve["env"]["WORKFLOW_BRANCH"] == "${{ github.ref_name }}"
    assert resolve["env"]["DEPLOYMENT_LANE"] == "${{ needs.select-profile.outputs.deployment_lane }}"
    assert 'test "$WORKFLOW_BRANCH" = staging' in script
    assert 'test "$INTENDED_RELEASE_SHA" = "$WORKFLOW_SHA"' in script
    assert 'test -n "$RELEASE_RUN_ID"' in script
    assert 'test -n "$RELEASE_MANIFEST_CHECKSUM"' in script
    assert 'run_head_branch="$(jq -r \'.head_branch\'' in script
    assert 'test "$run_head_branch" = staging && test "$run_head_sha" = "$WORKFLOW_SHA"' in script
    assert 'manifest.get("profile") != "staging"' in script
    assert 'manifest.get("deployment_lane", "full")' in script
    assert 'actual_lane != expected_lane' in script
    assert 'for key in ("aether_spa", "kyber_spa", "migration_package", "configuration")' in script
    assert 'actual != artifact.get("digest")' in script
    assert 'contract.get("deferred") is not True' in script

    first_infrastructure_dispatch = next(
        index
        for index, step in enumerate(steps)
        if step.get("run") and 'gh workflow run "$PROMOTE_WORKFLOW"' in step["run"]
    )
    assert resolve_index < first_infrastructure_dispatch, (
        "the exact immutable release must be validated before any Terraform plan/apply dispatch"
    )


# ---------------------------------------------------------------------------
# The pinned awake / asleep shape
# ---------------------------------------------------------------------------


def test_the_pinned_desired_counts_are_asserted_from_the_plan_itself():
    doc = _workflow_yaml(LIFECYCLE)
    for job, state in (("wake-validate", "awake"), ("sleep", "asleep")):
        step = next(
            s
            for s in _steps(doc, job)
            if s.get("run") and "planned ECS desired counts" in s["run"]
        )
        assert step["env"]["EXPECTED_STATE"] == state, f"{job} asserts the wrong state"
        run = step["run"]
        # The expectation is derived from canonical config, not hardcoded here,
        # and it is read out of the plan JSON rather than out of an evidence file.
        assert "config/runtime_deployment.yaml" in run
        assert "desired_count_multiplier" in run
        assert "planned_values" in run
        assert "aws_ecs_service" in run
        assert 'actual != expected' in run, f"{job} never compares plan against expectation"
    # asleep additionally means nothing may scale itself back up.
    sleep_script = _job_script(doc, "sleep")
    assert "aws_appautoscaling_target" in sleep_script
    assert "expected_autoscaling" in sleep_script
    assert "max_capacity" in sleep_script
    assert "planned ECS autoscaling bounds" in sleep_script


def test_the_consolidated_worker_group_is_the_pinned_awake_shape():
    """`awake` is 1 API task + 1 lean-worker task, per the pinned interface."""
    runtime = yaml.safe_load((ROOT / "config" / "runtime_deployment.yaml").read_text())
    staging = (runtime.get("profiles") or {}).get("staging") or {}
    services = staging.get("services") or {}
    assert set(services) == {"api", "lean-worker"}, (
        f"the staging service set drifted from the pinned shape: {sorted(services)}"
    )
    assert services["api"]["desired_count"] == 1
    assert services["lean-worker"]["desired_count"] == 1
    assert len(services["lean-worker"]["roles"]) == 8, (
        "lean-worker no longer hosts all eight logical worker roles"
    )
    states = (staging.get("staging_state") or {}).get("states") or {}
    assert states["awake"]["desired_count_multiplier"] == 1
    assert states["asleep"]["desired_count_multiplier"] == 0


# ---------------------------------------------------------------------------
# The full rehearsal
# ---------------------------------------------------------------------------


REHEARSAL_PHASES = {
    "select the staging profile": (
        "select-profile",
        "Resolve the staging profile from canonical configuration",
    ),
    "credentialed wake plan": ("wake-plan", None),
    "validate plan policy": ("wake-validate", "Validate the reviewed plan against policy"),
    "validate the staging budget": ("wake-validate", "Validate the staging budget"),
    "apply the reviewed wake plan": ("wake-apply", None),
    "infrastructure readiness": ("wake-apply", "Wait for staging infrastructure readiness"),
}


def test_full_rehearsal_runs_every_declared_phase():
    doc = _workflow_yaml(LIFECYCLE)
    for label, (job, step_name) in REHEARSAL_PHASES.items():
        assert job in doc["jobs"], f"{label} has no job"
        if step_name:
            names = [s.get("name") for s in _steps(doc, job)]
            assert step_name in names, f"{label}: {job} lost the step {step_name!r}"

    rehearsal = " | ".join(s.get("name", "") for s in _steps(doc, "rehearse")).lower()
    for fragment in (
        "immutable application artifact",
        "verify delivered migration and resulting database revision",
        "readiness and frontend availability",
        "tenant isolation",
        "capability checks",
        "synthetic-seed exclusion and empty-state",
        "load test",
        "failure and retry",
        "rollback rehearsal",
        "collect logs, metrics, plans, test output and cost",
        "delete or expire the rehearsal tenant",
    ):
        assert fragment in rehearsal, f"the rehearsal lost its {fragment!r} phase"

    script = _job_script(doc, "rehearse")
    # The capability sweep must cover each named surface.
    for surface in ("auth", "consent", "ingest", "queue", "graph", "analytics", "ml"):
        assert surface in script.lower(), f"the rehearsal never touches {surface}"
    assert "deployment-evidence" in script, "canonical delivery evidence is not consumed"
    assert "RUN_MIGRATIONS" not in script, "the rehearsal must not repeat canonical delivery migrations"
    deploy = (WORKFLOW_DIR / "deploy.yml").read_text(encoding="utf-8")
    assert '"alembic","upgrade","head"' in deploy.replace('\\"', '"')
    assert "/v1/ready" in script, "the migration revision is never verified"
    assert 'call("POST", "/v1/batch", body=' in script, (
        "the rehearsal does not exercise the canonical SDK batch contract"
    )
    assert 'call("POST", "/v1/ingest/feed"' not in script, (
        "the rehearsal is using the server-side feed contract as an SDK probe"
    )
    assert '"tenant_id": os.environ["REHEARSAL_TENANT_ID"]' in script, (
        "the graph query is not explicitly tenant-scoped"
    )
    assert '"purposes": ["analytics"]' in script, (
        "the consent probe does not use the canonical purposes field"
    )
    assert 'call("GET", "/models", expect={200})' in script, (
        "inline ML serving is not probed through its mounted in-process route"
    )


def test_rehearsal_imports_validation_inventory_and_fails_closed_on_evidence():
    doc = _workflow_yaml(LIFECYCLE)
    rehearsal_steps = _steps(doc, "rehearse")
    downloads = [
        step for step in rehearsal_steps
        if str(step.get("uses", "")).startswith("actions/download-artifact")
    ]
    assert any(
        step.get("with", {}).get("name") == "staging-wake-plan-validation-${{ github.run_id }}"
        for step in downloads
    ), "rehearsal cost evidence has no credentialed plan-inventory input"

    collect = next(
        step for step in rehearsal_steps
        if step.get("name") == "Collect logs, metrics, plans, test output and cost"
    )["run"]
    assert '"/ecs/${STAGING_CLUSTER}"' in collect
    assert ".artifacts/profile-resource-inventory.json" in collect
    assert '--out-dir ".artifacts/rehearsal/cost"' in collect
    assert "2>&1 || true" not in collect
    assert 'release.json" 2>/dev/null || true' not in collect


def test_first_staging_revision_records_rollback_as_not_applicable():
    script = _job_script(_workflow_yaml(LIFECYCLE), "rehearse")
    assert "status=not_applicable" in script
    assert "first approved staging revision" in script
    assert "no earlier task revision exists to roll back to" not in script


def test_the_rehearsal_verifies_the_running_image_is_the_approved_digest():
    script = _job_script(_workflow_yaml(LIFECYCLE), "rehearse")
    assert "not the approved ${image_uri}" in script, (
        "the rehearsal does not prove staging runs the approved image"
    )
    assert "the applied wake plan does not pin the approved release digest" in script


def test_the_rehearsal_tenant_is_always_removed():
    doc = _workflow_yaml(LIFECYCLE)
    step = next(
        s for s in _steps(doc, "rehearse") if s.get("name") == "Delete or expire the rehearsal tenant"
    )
    assert str(step["if"]).strip() == "always()", (
        "the rehearsal tenant survives a failed rehearsal"
    )
    run = step["run"]
    assert 'request("DELETE"' in run
    assert "/deactivate" in run, "there is no expiry fallback when delete is refused"
    assert "cleanup incomplete; all tenants were attempted" in run


def test_rehearsal_bootstraps_run_scoped_credentials_and_cleans_only_marked_tenants():
    doc = _workflow_yaml(LIFECYCLE)
    script = _job_script(doc, "rehearse")
    assert "intended_release_sha" in _referenced_text(doc)
    assert ".head_sha" in script or ".head_sha" in _job_script(doc, "wake-plan")
    names = [s.get("name") for s in _steps(doc, "rehearse")]
    assert names.index("Verify the exact immutable application artifact is what staging runs") < names.index(
        "Verify canonical delivery published the approved static SPA artifacts"
    )
    assert names.index("Verify the exact immutable application artifact is what staging runs") < names.index(
        "Verify canonical delivery published the approved static SPA artifacts"
    ) < names.index("Verify delivered migration and resulting database revision")
    assert names.index("Verify delivered migration and resulting database revision") < names.index(
        "Backend readiness and frontend availability"
    ) < names.index("Revalidate awake lease before rehearsal admin mutation")
    assert names.index("Backend readiness and frontend availability") < names.index(
        "Revalidate awake lease before rehearsal admin mutation"
    ) < names.index("Verify or bootstrap the durable admin credential after readiness")
    assert names.index("Revalidate awake lease before run-scoped tenant mutations") < names.index(
        "Bootstrap run-scoped rehearsal tenants and API keys"
    ) < names.index("Create the isolated rehearsal tenant and verify tenant isolation")
    admin_step = next(
        s for s in _steps(doc, "rehearse")
        if s.get("name") == "Verify or bootstrap the durable admin credential after readiness"
    )
    assert "/v1/ready" in _job_script(doc, "rehearse")
    assert "bootstrap_staging_admin_key.py" in admin_step["run"]
    assert "--allow-bootstrap --confirm-single-use" in admin_step["run"]
    assert "aether/first-admin-bootstrap-token" in admin_step["run"]
    assert admin_step["env"]["GH_TOKEN"] == (
        "${{ secrets.WORKFLOW_DISPATCH_TOKEN || secrets.TF_AMPLIFY_GITHUB_ACCESS_TOKEN }}"
    )
    assert "secrets.STAGING_ADMIN_API_KEY" in admin_step["env"]["EXISTING_STAGING_ADMIN_API_KEY"]
    assert "::add-mask::${bootstrap_token}" in admin_step["run"]
    assert admin_step.get("continue-on-error", False) is not True
    assert "Verify canonical delivery published the approved static SPA artifacts" in names
    assert "aws s3 sync" in script
    static_step = next(
        s for s in _steps(doc, "rehearse")
        if s.get("name") == "Verify canonical delivery published the approved static SPA artifacts"
    )
    assert 'aws s3 sync "s3://${bucket}" "$verify" --delete' in static_step["run"]
    assert 'aws s3 sync "$dist" "s3://${bucket}"' not in static_step["run"]
    assert "aws s3 cp" not in static_step["run"]
    migration_step = next(
        s for s in _steps(doc, "rehearse")
        if s.get("name") == "Verify delivered migration and resulting database revision"
    )
    assert "aws ecs run-task" not in migration_step["run"]
    assert "RUN_MIGRATIONS" not in migration_step["run"]
    assert "deployment-evidence-${{ needs.wake-apply.outputs.delivery_run_id }}" in _referenced_text(doc)
    delivery_step = next(
        s for s in _steps(doc, "wake-apply")
        if s.get("id") == "delivery"
    )
    assert "gh workflow run deploy.yml" in delivery_step["run"]
    assert "-f delivery_mode=deploy" in delivery_step["run"]
    assert '-f source_run_id="$RELEASE_RUN_ID"' in delivery_step["run"]
    assert '-f release_manifest_checksum="$RELEASE_MANIFEST_CHECKSUM"' in delivery_step["run"]
    assert "delivery_run_id" in (doc["jobs"]["wake-apply"].get("outputs") or {})
    assert (doc["jobs"]["wake-apply"].get("permissions") or {}).get("actions") == "write"
    cleanup = next(
        s for s in _steps(doc, "rehearse")
        if s.get("name") == "Delete or expire the rehearsal tenant"
    )["run"]
    assert "bootstrap-marker.json" in cleanup
    assert "registration-marker.json" in cleanup
    assert "run_scoped" in cleanup
    assert "refusing unsafe cleanup" in cleanup
    assert 'request("DELETE"' in cleanup
    assert 'request("POST"' in cleanup
    assert "failures = []" in cleanup
    assert "all tenants were attempted" in cleanup
    assert "Bootstrap run-scoped rehearsal tenants and API keys" in names
    assert 'call("POST", "/v1/tenants", body=' in script
    assert '"contact_email":' in script
    assert '"password":' not in script
    assert '"/v1/auth/register"' not in script
    assert "STAGING_REHEARSAL_TENANT_API_KEY" not in script
    assert "STAGING_ISOLATION_PEER_API_KEY" not in script
    assert 'json.dump(registration' not in script
    assert 'json.dump({"registration_completed": True, "tenant_id": registration_tenant_id}' in script

    # Bootstrap failure must stop all normal rehearsal work. Cleanup is the
    # only post-failure step permitted to run unconditionally.
    admin_index = names.index("Verify or bootstrap the durable admin credential after readiness")
    for step in _steps(doc, "rehearse")[admin_index + 1:]:
        name = step.get("name", "")
        assert step.get("continue-on-error", False) is not True, name
        condition = str(step.get("if", "success()"))
        if "always()" in condition:
            assert name in {
                "Collect logs, metrics, plans, test output and cost",
                "Run live identity continuity scenarios",
                "Run identity UI evidence with fixture API",
                "Run authenticated live staging identity UI evidence",
                "Capture identity continuity evidence",
                "Build identity continuity proof pack collector",
                "Collect and validate identity continuity staging proof pack",
                "Delete run-scoped provider credential",
                "Delete or expire the rehearsal tenant",
            } or str(step.get("uses", "")).split("@")[0] == "actions/upload-artifact", name
        else:
            assert "failure()" not in condition, name

    capture = next(
        s for s in _steps(doc, "rehearse")
        if s.get("name") == "Capture identity continuity evidence"
    )
    assert "always()" in capture["if"]
    assert "identity-continuity-capture.json" in capture["run"]
    assert "scripts/identity_staging_capture.py" in capture["run"]
    assert "IDENTITY_STAGING_CAPTURE_API_KEY" in capture["env"]["AETHER_STAGING_CAPTURE_API_KEY"]
    assert names.index("Capture identity continuity evidence") < names.index("Delete or expire the rehearsal tenant")


def test_identity_scenarios_use_real_run_scoped_prerequisites_and_upload_before_cleanup():
    doc = _workflow_yaml(LIFECYCLE)
    steps = _steps(doc, "rehearse")
    names = [step.get("name") for step in steps]
    provider_bootstrap = next(
        step for step in steps
        if step.get("name") == "Bootstrap run-scoped provider connection for identity reimport"
    )
    provider_cleanup = next(
        step for step in steps
        if step.get("name") == "Delete run-scoped provider credential"
    )
    scenario = next(step for step in steps if step.get("name") == "Run live identity continuity scenarios")
    assert "scripts/identity_staging_provider_bootstrap.py" in provider_bootstrap["run"]
    assert "secrets.IDENTITY_STAGING_PROVIDER_IDENTITY" in provider_bootstrap["env"]["AETHER_STAGING_PROVIDER_IDENTITY"]
    assert "secrets.IDENTITY_STAGING_PROVIDER_CONFIG_JSON" in provider_bootstrap["env"]["AETHER_STAGING_PROVIDER_CONFIG_JSON"]
    assert "secrets.IDENTITY_STAGING_PROVIDER_CREDENTIAL_JSON" in provider_bootstrap["env"]["AETHER_STAGING_PROVIDER_CREDENTIAL_JSON"]
    assert "IDENTITY_STAGING_CAPTURE_API_KEY" in provider_bootstrap["env"]["AETHER_STAGING_TENANT_ADMIN_KEY"]
    assert "--cleanup" in provider_cleanup["run"]
    assert "always()" in provider_cleanup["if"]
    assert "IDENTITY_STAGING_CAPTURE_API_KEY" in provider_cleanup["env"]["AETHER_STAGING_TENANT_ADMIN_KEY"]
    assert "AETHER_STAGING_PROVIDER_CONNECTION_ID" in scenario["env"]["AETHER_STAGING_CONNECTOR_CONNECTION_ID"]
    assert "scripts/identity_continuity_staging_scenarios.py" in scenario["run"]
    assert "AETHER_STAGING_SCENARIO_API_KEY" in scenario["env"]
    assert "AETHER_STAGING_TENANT_APP_KEY" in scenario["env"]
    assert "AETHER_STAGING_FOREIGN_ENTITY_ID" in scenario["env"]
    assert "AETHER_STAGING_ADMIN_API_KEY" in scenario["env"]
    assert "AETHER_STAGING_ADMIN_API_KEY" in scenario["env"]
    assert "IDENTITY_STAGING_CAPTURE_API_KEY" in scenario["env"]["AETHER_STAGING_ADMIN_API_KEY"]
    assert "STAGING_IDENTITY_CONNECTOR_CONNECTION_ID" not in str(scenario)
    assert "connector" in scenario["run"].lower() or "identity_continuity_staging_scenarios.py" in scenario["run"]
    bootstrap = next(step for step in steps if step.get("name") == "Bootstrap run-scoped rehearsal tenants and API keys")
    assert '"key_class": "publishable"' in bootstrap["run"]
    assert '"site_ids": [sdk_site_id]' in bootstrap["run"]
    assert '"/v1/identity/resolve"' in bootstrap["run"]
    assert "foreign_entity_id" in bootstrap["run"]
    scenario_upload_index = next(
        index for index, step in enumerate(steps)
        if str(step.get("uses", "")).split("@")[0] == "actions/upload-artifact"
        and "identity-continuity-scenarios-${{ github.run_id }}" in str(step.get("with", {}).get("name", ""))
    )
    assert names.index("Run live identity continuity scenarios") < names.index(
        "Capture identity continuity evidence"
    ) < scenario_upload_index < names.index("Delete or expire the rehearsal tenant")
    assert names.index(provider_bootstrap["name"]) < names.index("Run live identity continuity scenarios")
    assert names.index("Capture identity continuity evidence") < names.index(provider_cleanup["name"])
    assert names.index(provider_cleanup["name"]) < names.index("Delete or expire the rehearsal tenant")
    assert steps[scenario_upload_index].get("if") == "always()"
    assert "identity-continuity-scenarios" in steps[scenario_upload_index]["with"]["path"]


def test_identity_ui_fixture_and_authenticated_staging_evidence_feed_proof_pack():
    doc = _workflow_yaml(LIFECYCLE)
    steps = _steps(doc, "rehearse")
    names = [step.get("name") for step in steps]
    setup_pnpm = next(step for step in steps if step.get("name") == "Set up pnpm for identity UI evidence")
    setup_node = next(step for step in steps if step.get("name") == "Set up Node.js for identity UI evidence")
    install = next(step for step in steps if step.get("name") == "Install identity UI E2E workspace dependencies")
    browser = next(step for step in steps if step.get("name") == "Install Playwright Chromium for identity UI evidence")
    ui = next(step for step in steps if step.get("name") == "Run identity UI evidence with fixture API")
    live_ui = next(step for step in steps if step.get("name") == "Run authenticated live staging identity UI evidence")
    capture = next(step for step in steps if step.get("name") == "Capture identity continuity evidence")
    upload = next(step for step in steps if step.get("name") == "Upload identity UI artifacts on E2E failure")
    proof_build = next(step for step in steps if step.get("name") == "Build identity continuity proof pack collector")
    proof_collect = next(step for step in steps if step.get("name") == "Collect and validate identity continuity staging proof pack")
    proof_upload = next(step for step in steps if step.get("name") == "Upload identity continuity staging proof pack")
    provider_cleanup = next(step for step in steps if step.get("name") == "Delete run-scoped provider credential")
    tenant_cleanup = next(step for step in steps if step.get("name") == "Delete or expire the rehearsal tenant")

    assert setup_pnpm["with"]["version"] == "12.4.2"
    assert setup_node["with"]["node-version"] == "22"
    assert setup_node["with"]["cache"] == "pnpm"
    assert "pnpm-lock.yaml" in setup_node["with"]["cache-dependency-path"]
    assert "--filter '@aether/aether...'" in install["run"]
    assert "--filter '@aether/proof-reporting...'" in install["run"]
    assert "playwright install --with-deps chromium" in browser["run"]
    assert ui["id"] == "identity_ui_e2e"
    assert "always()" in ui["if"]
    assert "fixture API" in ui["name"]
    assert "identity-continuity.spec.ts" in ui["run"]
    assert ui["env"]["PLAYWRIGHT_OUTPUT_DIR"] == "${{ github.workspace }}/.artifacts/rehearsal/identity-continuity-ui"
    assert "identity-continuity-live.spec.ts" in live_ui["run"]
    assert live_ui["env"]["IDENTITY_STAGING_UI_BASE_URL"] == "${{ secrets.TF_AETHER_APP_URL }}"
    assert "IDENTITY_STAGING_CAPTURE_API_KEY" in live_ui["env"]
    assert live_ui["env"]["PLAYWRIGHT_OUTPUT_DIR"] == "${{ github.workspace }}/.artifacts/rehearsal/identity-continuity-ui-live"
    assert '--ui-evidence-directory "$GITHUB_WORKSPACE/.artifacts/rehearsal/identity-continuity-ui"' in capture["run"]
    assert '--ui-live-evidence-directory "$GITHUB_WORKSPACE/.artifacts/rehearsal/identity-continuity-ui-live"' in capture["run"]
    assert upload["if"] == "always() && steps.identity_ui_e2e.outcome == 'failure'"
    assert upload["with"]["path"] == ".artifacts/rehearsal/identity-continuity-ui"
    assert "@aether/proof-reporting build" in proof_build["run"]
    assert "@aether/proof-reporting proof-pack -- collect" in proof_collect["run"]
    assert "identity-continuity-capture.json" in proof_collect["run"]
    assert proof_upload["with"]["path"] == ".artifacts/rehearsal/identity-continuity-proof-pack"
    assert names.index(setup_pnpm["name"]) < names.index(setup_node["name"]) < names.index(install["name"]) < names.index(browser["name"]) < names.index(ui["name"]) < names.index(live_ui["name"])
    assert names.index(live_ui["name"]) < names.index(capture["name"]) < names.index(proof_build["name"]) < names.index(proof_collect["name"]) < names.index(upload["name"]) < names.index(provider_cleanup["name"]) < names.index(tenant_cleanup["name"])


def test_full_rehearsal_inputs_are_derived_after_wake_not_precreated():
    doc = _workflow_yaml(LIFECYCLE)
    workflow = _workflow(LIFECYCLE)
    preflight = doc["jobs"]["preflight-rehearsal-inputs"]
    assert set(preflight.get("env", {})) == {"DEPLOYMENT_LANE"}
    provider_preflight = next(
        step for step in preflight["steps"]
        if step.get("name") == "Validate identity provider inputs before wake planning"
    )
    assert "secrets.IDENTITY_STAGING_PROVIDER_IDENTITY" in provider_preflight["env"]["AETHER_STAGING_PROVIDER_IDENTITY"]
    assert "secrets.IDENTITY_STAGING_PROVIDER_CONFIG_JSON" in provider_preflight["env"]["AETHER_STAGING_PROVIDER_CONFIG_JSON"]
    assert "secrets.IDENTITY_STAGING_PROVIDER_CREDENTIAL_JSON" in provider_preflight["env"]["AETHER_STAGING_PROVIDER_CREDENTIAL_JSON"]
    assert "--validate-inputs-only" in provider_preflight["run"]
    assert "Validate identity provider inputs before wake planning" in _workflow(LIFECYCLE)
    assert _workflow(LIFECYCLE).index("Validate identity provider inputs before wake planning") < _workflow(LIFECYCLE).index("Credentialed wake plan")
    full_key_preflight = next(
        step for step in preflight["steps"]
        if step.get("name") == "Require a durable admin key for full-lane rehearsal"
    )
    assert full_key_preflight["if"] == "needs.select-profile.outputs.deployment_lane == 'full'"
    wake_apply_needs = doc["jobs"]["wake-apply"]["needs"]
    assert "preflight-rehearsal-inputs" in wake_apply_needs
    assert "needs.preflight-rehearsal-inputs.result == 'success'" in doc["jobs"]["wake-apply"]["if"]
    assert "vars.ALB_DNS_NAME" not in workflow
    assert "secrets.STAGING_REHEARSAL_TENANT_API_KEY" not in workflow
    assert "secrets.STAGING_ISOLATION_PEER_API_KEY" not in workflow
    assert "needs.wake-apply.outputs.api_host" in workflow
    # The live secret expression is consumed once by the verifier/bootstrapper;
    # all tenant, smoke, and cleanup steps use its masked GITHUB_ENV handoff.
    consumers = [
        step for step in _steps(doc, "rehearse")
        if step.get("name") in {
            "Bootstrap run-scoped rehearsal tenants and API keys",
            "Capability checks (auth, consent, ingestion, queue, graph, analytics, ML)",
            "Delete or expire the rehearsal tenant",
        }
    ]
    assert len(consumers) == 3
    assert all(
        not any("secrets.STAGING_ADMIN_API_KEY" in str(value) for value in step.get("env", {}).values())
        for step in consumers
    )
    assert all("STAGING_ADMIN_API_KEY" in step.get("run", "") for step in consumers)
    helper_source = (ROOT / "scripts/release/bootstrap_staging_admin_key.py").read_text(encoding="utf-8")
    assert "GITHUB_ENV" in helper_source
    assert "::add-mask::" in helper_source
    wake_apply = doc["jobs"]["wake-apply"]
    assert wake_apply["outputs"]["api_host"] == "${{ steps.outputs.outputs.api_host }}"
    wake_script = _job_script(doc, "wake-apply")
    assert "gh run download" in wake_script
    assert "reviewed.api-host" in wake_script


def test_live_cache_iam_is_checked_before_any_staging_wake():
    doc = _workflow_yaml(LIFECYCLE)
    workflow = _workflow(LIFECYCLE)
    preflight = doc["jobs"]["preflight-rehearsal-inputs"]
    steps = preflight["steps"]
    assume_role_index = next(
        index
        for index, step in enumerate(steps)
        if step.get("name") == "Configure the staging delivery role before wake planning"
    )
    cache_gate_index = next(
        index
        for index, step in enumerate(steps)
        if "check_staging_runtime_iam.py" in step.get("run", "")
    )
    cache_gate = steps[cache_gate_index]

    assert cache_gate_index > assume_role_index
    assert "--live-ecs-cluster AETHER-staging" in cache_gate["run"]
    assert "--expected-table-name AETHER-staging-cache" in cache_gate["run"]
    assert "--region us-east-1" in cache_gate["run"]
    assert "preflight-rehearsal-inputs" in doc["jobs"]["wake-apply"]["needs"]
    assert "needs.preflight-rehearsal-inputs.result == 'success'" in doc["jobs"]["wake-apply"]["if"]
    assert workflow.index("check_staging_runtime_iam.py") < workflow.index("name: Credentialed wake plan")

    delivery_credentials = next(
        step for step in steps
        if step.get("name") == "Validate runtime, delivery policy, and all delivery credentials before wake planning"
    )
    for name in ("KYBER_GOOGLE_CLIENT_ID", "KYBER_GOOGLE_CLIENT_SECRET"):
        expression = delivery_credentials["env"][name]
        assert "env.DEPLOYMENT_LANE == 'pilot' && 'deferred'" in expression
        assert f"secrets.{name}" in expression


def test_promotion_publishes_certificate_covered_api_host_and_raw_alb_evidence():
    doc = _workflow_yaml(PROMOTE_WORKFLOW)
    apply_script = _job_script(doc, "apply")
    assert 'terraform output -raw alb_dns' in apply_script
    assert 'terraform output -raw backend_url' in apply_script
    assert 'reviewed.api-host' in apply_script
    assert 'reviewed.alb-dns' in apply_script
    upload = next(
        s for s in _steps(doc, "apply")
        if str(s.get("uses", "")).startswith("actions/upload-artifact")
    )
    assert "reviewed.api-host" in upload["with"]["path"]
    assert "reviewed.alb-dns" in upload["with"]["path"]


def test_promotion_does_not_fail_after_apply_on_external_dns_propagation():
    """Terraform must publish DNS evidence; lifecycle owns the fail-closed check."""
    promote = _workflow_yaml(PROMOTE_WORKFLOW)
    apply_script = _job_script(promote, "apply")
    assert "terraform apply -input=false reviewed.tfplan" in apply_script
    assert "reviewed.api-host" in apply_script
    assert "reviewed.alb-dns" in apply_script
    assert "backend hostname does not resolve to the applied ALB" not in apply_script

    lifecycle = _workflow_yaml(LIFECYCLE)
    wake_apply = lifecycle["jobs"]["wake-apply"]
    assert wake_apply["outputs"]["alb_dns"] == "${{ steps.outputs.outputs.alb_dns }}"
    steps = wake_apply["steps"]
    names = [step.get("name", "") for step in steps]
    dns_index = names.index("Verify API DNS points to the applied load balancer")
    readiness_index = names.index("Wait for staging infrastructure readiness")
    assert dns_index < readiness_index
    dns_step = steps[dns_index]
    assert dns_step["env"] == {
        "API_HOST": "${{ steps.outputs.outputs.api_host }}",
        "ALB_DNS": "${{ steps.outputs.outputs.alb_dns }}",
    }
    # ALB A records are elastic; the lifecycle gate verifies the stable CNAME
    # target before the HTTPS readiness probe.
    assert "dig +short CNAME" in dns_step["run"]
    assert 'api_cname="$(dig +short CNAME "$API_HOST"' in dns_step["run"]
    assert "not the applied ALB" in dns_step["run"]


def test_wake_readiness_handles_empty_cluster_failures_as_structured_json():
    """An empty AWS failures array must not trip a text/pipefail guard."""
    doc = _workflow_yaml(LIFECYCLE)
    step = next(
        s for s in _steps(doc, "wake-apply")
        if s.get("name") == "Wait for staging infrastructure readiness"
    )
    run = step["run"]
    assert "cluster_failures=\"$(aws ecs describe-clusters" in run
    assert "--output json" in run
    assert "jq -e 'length == 0'" in run
    assert "grep -q '^None$\\|^$'" not in run
    assert "did not become stable after wake" in run
    assert "aws ecs describe-services" in run


def test_deactivation_revokes_durable_api_keys_before_marking_inactive():
    source = (
        ROOT
        / "services" / "api"
        / "tenancy" / "auth"
        / "routes.py"
    ).read_text(encoding="utf-8")
    revoke_start = source.index("async def _revoke_tenant_api_keys")
    deactivate_start = source.index("async def deactivate_tenant")
    inactive_start = source.index(
        'if tenant_rec.get("status") == "inactive"', deactivate_start
    )
    update_start = source.index(
        'await _repo.update(tenant_id, {"status": "inactive"})', deactivate_start
    )
    assert "await _key_repo.update" in source[revoke_start:inactive_start]
    assert '"status": "revoked"' in source[revoke_start:inactive_start]
    assert source.index("revoked = await _revoke_tenant_api_keys", deactivate_start) < inactive_start
    assert revoke_start < update_start
    assert '"api_keys_revoked": revoked' in source


def test_diagnostics_use_an_explicit_admin_smoke_credential():
    """Tenant data-plane keys must not be silently given admin diagnostics access."""
    doc = _workflow_yaml(LIFECYCLE)
    script = _job_script(doc, "rehearse")
    assert "STAGING_ADMIN_API_KEY" in script
    assert "STAGING_ADMIN_API_KEY" in _referenced_text(doc)
    assert '--admin-api-key "$STAGING_ADMIN_API_KEY"' in script

    smoke = (ROOT / "scripts" / "smoke_test.py").read_text(encoding="utf-8")
    assert "--admin-api-key" in smoke
    assert "diagnostics_api_key" in smoke
    assert 'args.admin_api_key or args.api_key' in smoke


def test_cleanup_requires_a_complete_erasure_receipt_and_declares_all_rehearsal_surfaces():
    doc = _workflow_yaml(LIFECYCLE)
    cleanup = next(
        s for s in _steps(doc, "rehearse")
        if s.get("name") == "Delete or expire the rehearsal tenant"
    )["run"]
    assert "cleanup_complete" in cleanup
    for surface in (
        "consent_records",
        "dsr_propagation_records",
        "bronze_feeds",
        "bronze_sdk_events",
        "silver_sdk_events",
        "gold_sdk_events",
        "analytics_events",
        "analytics_sessions",
        "profiles",
        "identity_scenario_execution_evidence",
        "tenant_graph",
    ):
        assert surface in (
            (ROOT / "services" / "api" / "tenancy" / "auth" / "routes.py")
            .read_text(encoding="utf-8")
        ), f"cleanup does not name the {surface} surface"
    assert "cleanup_complete receipt" in cleanup


# ---------------------------------------------------------------------------
# Fail-safe sleep: runs always, and never hides the original failure
# ---------------------------------------------------------------------------


def test_sleep_runs_under_always():
    doc = _workflow_yaml(LIFECYCLE)
    condition = str(doc["jobs"]["sleep"]["if"])
    assert condition.startswith("always()"), f"the sleep job is conditional: {condition}"
    # It waits on every phase that could have left staging awake.
    assert set(doc["jobs"]["sleep"]["needs"]) == {
        "select-profile",
        "wake-plan",
        "wake-validate",
        "wake-apply",
        "rehearse",
        "amplify-preflight",
    }
    # And the steps that stop cost run even when an earlier sleep step failed.
    for step_id in ("enforce-sleep", "residual", "report"):
        step = next(s for s in _steps(doc, "sleep") if s.get("id") == step_id)
        assert str(step["if"]).startswith("always()"), (
            f"sleep step {step_id} is skipped once something fails"
        )


def test_sleep_never_suppresses_the_original_failure():
    doc = _workflow_yaml(LIFECYCLE)
    jobs = doc["jobs"]

    # Nothing in the lifecycle swallows its own exit status.
    for job_name, job in jobs.items():
        assert job.get("continue-on-error") in (None, False), (
            f"{job_name} is continue-on-error, so its failure cannot end the run red"
        )
        for step in job.get("steps") or []:
            assert step.get("continue-on-error") in (None, False), (
                f"{job_name}:{step.get('name')} is continue-on-error"
            )

    # A terminal gate re-raises whatever failed, including the cleanup itself.
    outcome = jobs["outcome"]
    assert str(outcome["if"]).strip() == "always()"
    assert set(outcome["needs"]) == set(jobs) - {"outcome"}, (
        "the outcome gate does not observe every phase"
    )
    script = _job_script(doc, "outcome")
    for result in (
        "SELECT_RESULT",
        "WAKE_PLAN_RESULT",
        "WAKE_VALIDATE_RESULT",
        "PREFLIGHT_RESULT",
        "WAKE_APPLY_RESULT",
        "REHEARSE_RESULT",
        "SLEEP_RESULT",
    ):
        assert result in script, f"the outcome gate ignores {result}"
    assert "failure|cancelled|timed_out" in script, (
        "the outcome gate does not recognise a failed phase"
    )
    assert "exit 1" in script, "the outcome gate cannot fail"
    assert '"${#failed[@]}" -ne 0' in script

    # The sleep job's own report is what carries the required disclosures.
    report = next(s for s in _steps(doc, "sleep") if s.get("id") == "report")
    body = report["run"]
    for disclosure in (
        "validation result",
        "cleanup result",
        "residual running/pending tasks",
        "estimated residual cost",
        "manual intervention required",
    ):
        assert disclosure in body, f"the cleanup report omits the {disclosure}"
    assert "exit 1" in body, "the cleanup report cannot fail on a bad cleanup"


def test_sleep_verifies_zero_desired_counts_and_prices_the_residual():
    doc = _workflow_yaml(LIFECYCLE)
    residual = next(s for s in _steps(doc, "sleep") if s.get("id") == "residual")
    run = residual["run"]
    assert "desiredCount" in run
    assert "still non-zero after sleep" in run, "a non-zero desired count is not an error"
    assert "describe-scalable-targets" in run, "an autoscaling floor could revive staging"
    assert "exact [0,0] bounds" in run
    # The residual cost is priced from the canonical price book, not a guess.
    assert "config/aws_price_book.yaml" in run
    assert "vcpu_hour" in run and "gb_hour" in run
    assert "residual_cost_usd_per_hour" in run

    # The verification happens after the sleep apply, not before it.
    ids = [s.get("id") for s in _steps(doc, "sleep")]
    assert ids.index("sleep-apply") < ids.index("residual")

    # The zero-bound enforcement runs whenever the live state is not already
    # proven asleep, even if a preceding Terraform step failed or was skipped.
    enforce = next(s for s in _steps(doc, "sleep") if s.get("id") == "enforce-sleep")
    assert "steps.already.outputs.asleep != 'true'" in str(enforce["if"])
    assert str(enforce["if"]).startswith("always()")
    assert "--desired-count 0" in enforce["run"]
    assert "--max-capacity 0" in enforce["run"]
    assert re.search(r"--desired-count [1-9]", enforce["run"]) is None, (
        "the sleep enforcement can scale staging UP"
    )
    assert 'test "$STAGING_CLUSTER" = "AETHER-staging"' in enforce["run"], (
        "the sleep enforcement is not pinned to the staging cluster"
    )
    assert enforce["run"].index("--max-capacity 0") < enforce["run"].index("aws ecs update-service")
    assert "600" in enforce["run"] and "sleep 10" in enforce["run"]
    assert "for target in sorted(actual)" in enforce["run"]


def test_the_evidence_bundle_is_checksummed():
    script = _job_script(_workflow_yaml(LIFECYCLE), "sleep")
    assert "sha256sum" in script
    assert "evidence.sha256" in script
    upload = next(
        s
        for s in _steps(_workflow_yaml(LIFECYCLE), "sleep")
        if str(s.get("uses", "")).startswith("actions/upload-artifact")
    )
    assert str(upload["if"]).strip() == "always()", "evidence is lost on a failed rehearsal"


# ---------------------------------------------------------------------------
# The TTL guard
# ---------------------------------------------------------------------------


def test_ttl_guard_is_actually_scheduled():
    doc = _workflow_yaml(TTL_GUARD)
    triggers = _triggers(doc)
    assert "schedule" in triggers, "the TTL guard is not on a timer at all"
    schedule = _on(doc)["schedule"]
    assert schedule, "the schedule block is empty"
    crons = [entry["cron"] for entry in schedule]
    assert crons, "no cron expression"
    for cron in crons:
        minute, hour = cron.split()[0], cron.split()[1]
        # At least hourly: a guard that runs daily cannot enforce a 4-hour TTL.
        assert minute != "*", f"cron {cron} fires every minute"
        assert hour == "*" or hour.startswith("*/"), (
            f"cron {cron} is coarser than hourly, so a 4h TTL can overrun badly"
        )


def test_ttl_guard_default_is_conservative_and_bounded():
    doc = _workflow_yaml(TTL_GUARD)
    env = doc["env"]
    default = int(env["DEFAULT_MAX_AWAKE_HOURS"])
    cap = int(env["MAX_AWAKE_HOURS_CAP"])
    total = int(env["MAX_TOTAL_AWAKE_HOURS"])
    extension = int(env["MAX_EXTENSION_HOURS"])
    assert default == 4, f"the conservative 4-hour default became {default}"
    assert 0 < default <= cap <= 12, f"cap {cap} is not a bound on the default"
    assert 0 < extension <= cap, f"an extension of {extension}h can exceed the cap"
    assert cap <= total <= 24, f"total awake ceiling {total} is not bounded"
    inputs = _on(doc)["workflow_dispatch"]["inputs"]
    assert int(inputs["extend_hours"]["default"]) <= extension


def test_the_ttl_guard_advertises_no_bound_it_does_not_enforce():
    """A knob that never reaches the expiry decision is a control in name only.

    `max_awake_hours` was a dispatch input documented as "1-8, default 4"; it
    was validated, exported and echoed, and then never consulted by the expiry
    comparison, which was lease-vs-now. The advertised TTL did not bind. It is
    gone: the enforced TTL is the lease's own window, which staging-lifecycle.yml
    chooses at wake time.
    """
    doc = _workflow_yaml(TTL_GUARD)
    used = _referenced_text(doc)

    inputs = _on(doc)["workflow_dispatch"]["inputs"]
    assert "max_awake_hours" not in inputs, (
        "a TTL input is advertised again; it must reach the expiry decision"
    )
    for name in inputs:
        assert f"inputs.{name}" in used, (
            f"{TTL_GUARD} advertises the input {name!r} but nothing reads it"
        )
    # Any input that claims to bound awake time must be read by the very step
    # that decides expiry, not merely validated and printed.
    state = _guard_step("state")
    state_env = " ".join(str(v) for v in (state.get("env") or {}).values())
    for name in inputs:
        if "awake" in name:
            assert f"inputs.{name}" in state_env, (
                f"{name} claims to bound awake time but never reaches the expiry decision"
            )

    for bound in TTL_BOUNDS:
        assert bound in doc["env"], f"{bound} is no longer declared"
        assert re.search(rf"\$\{{?{bound}\b", used) or bound in used, (
            f"{bound} is declared but never enters a decision"
        )
    # Named per decision, so a bound cannot drift into the wrong one.
    for bound in ("DEFAULT_MAX_AWAKE_HOURS", "MAX_AWAKE_HOURS_CAP", "MAX_TOTAL_AWAKE_HOURS"):
        assert bound in state["run"], f"the expiry decision ignores {bound}"
    assert "MAX_TOTAL_AWAKE_HOURS" in _guard_step("Grant a time-bounded extension")["run"]
    assert "MAX_EXTENSION_HOURS" in _guard_step("config")["run"]


def test_ttl_guard_extension_hours_are_range_checked():
    run = _guard_step("config")["run"]
    assert "must be a whole number of hours" in run, "a non-numeric extension is accepted"
    assert 'is outside 1..${MAX_EXTENSION_HOURS}' in run
    # A scheduled run always enforces; the timer path cannot be made advisory.
    assert 'if [ "$EVENT_NAME" = schedule ]; then' in run
    assert re.search(r'"\$EVENT_NAME" = schedule \]; then\s*\n\s*mode=enforce', run), (
        "a scheduled guard run does not force enforce mode"
    )


def test_ttl_guard_treats_a_missing_or_unreadable_lease_as_expired():
    run = _guard_step("state")["run"]
    assert "ParameterNotFound" in run
    assert "state_known=false" in run
    assert "|| echo ''" not in run
    script = _embedded_python(run)
    assert '"expired": True' in script, "the guard does not default to expired"
    assert script.count('out["expired"] = False') == 2, (
        "the number of ways to clear the expiry flag changed; each one needs review"
    )
    assert "is not a parseable UTC lease" in script
    # Behaviour, not text: run the guard's own script.
    for label, lease in (
        ("no lease at all", ""),
        ("whitespace", "   "),
        ("not a timestamp", "not-a-lease"),
        ("truncated json", '{"awake_since":'),
        ("json without a deadline", '{"awake_since":"2026-01-01T00:00:00Z"}'),
        ("deadline in the past", _lease(-5, -1)),
        ("wake time in the future", _lease(3, 5)),
    ):
        assert _run_lease_script(lease)["expired"] is True, (
            f"a lease that is {label} was treated as live"
        )
    # ...and a good lease is not killed mid-rehearsal.
    assert _run_lease_script(_lease(-1, 3))["expired"] is False


def test_a_single_lease_write_cannot_buy_unbounded_awake_time():
    """Anchored to `awake_since`, so the ceiling is the total awake window."""
    assert _run_lease_script(_lease(0, 4))["expired"] is False
    # Wider than MAX_AWAKE_HOURS_CAP for a lease nobody has extended.
    assert _run_lease_script(_lease(0, 10))["expired"] is True
    # An extended lease may reach MAX_TOTAL_AWAKE_HOURS, and no further.
    assert _run_lease_script(_lease(0, 10, extensions=2))["expired"] is False
    assert _run_lease_script(_lease(0, 13, extensions=3))["expired"] is True
    # Awake for longer than the total ceiling, however the deadline was reached.
    assert _run_lease_script(_lease(-13, 1, extensions=9))["expired"] is True
    # A legacy lease carries no anchor, so the conservative default bounds it.
    assert _run_lease_script(_hours_from_now(2))["expired"] is False
    assert _run_lease_script(_hours_from_now(6))["expired"] is True


def test_ttl_extensions_are_bounded_from_the_original_wake_not_the_latest_extend():
    """N sequential extends must not accumulate unbounded awake time.

    An extension REPLACES the deadline. Bounding it by `now + total` can never
    trip, because a single extension is capped at MAX_EXTENSION_HOURS which is
    smaller than the total; only the ORIGINAL wake anchors a real ceiling.
    """
    extend = _guard_step("Grant a time-bounded extension")
    assert "steps.config.outputs.mode == 'extend'" in str(extend["if"])
    run = extend["run"]
    # The extension is an absolute UTC deadline: it expires with the clock, with
    # no flag to unset and nothing to remember to revoke.
    assert 'date -u -d "+${EXTEND_HOURS} hours" +%Y-%m-%dT%H:%M:%SZ' in run
    assert "put-parameter" in run and "$AWAKE_LEASE_PARAM" in run
    # THE FIX: the ceiling is measured from the lease's awake_since.
    assert 'ceiling="$(date -u -d "${LEASE_SINCE} +${MAX_TOTAL_AWAKE_HOURS} hours"' in run, (
        "the extension ceiling is not anchored to the original wake"
    )
    assert re.search(r'ceiling="\$\(date -u -d "\+\$\{MAX_TOTAL_AWAKE_HOURS\} hours"', run) is None, (
        "the extension ceiling is measured from now, which no extension can ever exceed"
    )
    assert extend["env"]["LEASE_SINCE"] == "${{ steps.state.outputs.lease_since }}"
    # It refuses to extend what it cannot anchor, so there is no way around it.
    assert "refusing to extend: there is no parseable awake lease" in run
    assert "records no awake_since to bound the total against" in run
    # The replacement lease PRESERVES awake_since and counts the extension.
    assert '"awake_since":"%s"' in run, "the extension resets the original wake time"
    assert '"$LEASE_SINCE" "$new_deadline" "$extensions"' in run
    assert 'extensions="$(( ${LEASE_EXTENSIONS:-0} + 1 ))"' in run
    assert "refusing to extend a lease while staging is already asleep" in run, (
        "an extension can be banked before a rehearsal starts"
    )
    assert "extend_reason is required" in run, "extensions need not be justified"


def test_the_wake_lease_records_the_original_wake_time():
    """The guard's total-awake ceiling is unenforceable without it."""
    doc = _workflow_yaml(LIFECYCLE)
    step = next(
        s
        for s in _steps(doc, "wake-apply")
        if s.get("name") == "Open the bounded awake lease before apply"
    )
    run = step["run"]
    assert '"awake_since":"%s"' in run and '"awake_until":"%s"' in run
    assert '"extensions":0' in run
    assert "put-parameter" in run and "$AWAKE_LEASE_PARAM" in run
    # The lease the lifecycle writes is one the guard actually accepts.
    assert _run_lease_script(_lease(0, 4))["expired"] is False


def test_wake_apply_refresh_preserves_lease_anchor_and_reassumes_credentials():
    """A long protected promotion cannot reset the TTL ceiling or expire creds."""
    doc = _workflow_yaml(LIFECYCLE)
    steps = _steps(doc, "wake-apply")
    names = [step.get("name", "") for step in steps]
    dispatch_index = names.index("Dispatch the reviewed apply for the verified wake plan")
    capture_index = names.index("Capture the applied certificate-covered API hostname")
    credential_steps = [
        i for i, step in enumerate(steps)
        if str(step.get("uses", "")).startswith("aws-actions/configure-aws-credentials")
    ]
    assert len(credential_steps) >= 2, "wake-apply must re-assume credentials after promotion wait"
    assert any(dispatch_index < i < capture_index for i in credential_steps)
    refresh = next(s for s in steps if s.get("name") == "Refresh the awake lease after readiness")
    run = refresh["run"]
    assert "ssm get-parameter" in run
    assert '"$lease_since" "$deadline" "$lease_extensions"' in run
    assert '"$refreshed_lease"' in run
    assert '"${lease_since} +${MAX_AWAKE_HOURS_CAP} hours"' in run
    assert '"extensions":0' not in run


def test_an_unexpired_lease_is_not_killed_mid_rehearsal():
    """The whole point of the extension: enforcement is gated on expiry."""
    doc = _workflow_yaml(TTL_GUARD)
    enforce = next(s for s in _steps(doc, "guard") if s.get("id") == "enforce")
    condition = str(enforce["if"])
    assert "steps.state.outputs.ttl_expired == 'true'" in condition, (
        "the guard would scale staging to zero regardless of its lease"
    )
    assert "steps.config.outputs.mode == 'enforce'" in condition
    assert "steps.state.outputs.awake_tasks != '0'" not in condition


def test_ttl_guard_enforcement_only_reduces_and_is_logged():
    doc = _workflow_yaml(TTL_GUARD)
    enforce = next(s for s in _steps(doc, "guard") if s.get("id") == "enforce")
    run = enforce["run"]
    assert 'test "$STAGING_CLUSTER" = "AETHER-staging"' in run, (
        "TTL enforcement is not pinned to the staging cluster"
    )
    assert "--desired-count 0" in run
    assert re.search(r"--desired-count [1-9]", run) is None, "enforcement can scale UP"
    assert "--min-capacity 0" in run, "an autoscaling floor survives enforcement"
    assert "--max-capacity 0" in run, "autoscaling can still revive staging"
    assert re.search(r"--min-capacity [1-9]", run) is None
    # Every cleanup action is written to a durable log that ships as evidence.
    assert ".artifacts/ttl-guard/actions.log" in run
    assert "scaled_to_zero=" in run
    upload = next(
        s for s in _steps(doc, "guard") if str(s.get("uses", "")).startswith("actions/upload-artifact")
    )
    assert ".artifacts/ttl-guard" in upload["with"]["path"]
    assert str(upload["if"]).strip() == "always()"


def test_ttl_guard_counts_task_arns_not_response_keys():
    """`jq length` of the raw list-tasks object is 1 even when nothing runs.

    Every scheduled guard reported a phantom residual task because the raw
    `{"taskArns": [...]}` response was counted instead of its ARN list.
    """
    doc = _workflow_yaml(TTL_GUARD)
    for step_id, artifact in (("state", "tasks.json"), ("verify", "tasks-after.json")):
        run = next(s for s in _steps(doc, "guard") if s.get("id") == step_id)["run"]
        call = re.search(
            r"aws ecs list-tasks[^\n]*\\\n[^\n]*.artifacts/ttl-guard/" + re.escape(artifact), run
        )
        assert call, f"{step_id} no longer records running tasks in {artifact}"
        assert "--query 'taskArns[]'" in call.group(0), (
            f"{step_id} counts the list-tasks response object instead of its task ARNs"
        )
        assert f"jq 'length' .artifacts/ttl-guard/{artifact}" in run

    for raw, expected in (('{"taskArns": []}', "0"), ('{"taskArns": ["a", "b"]}', "2")):
        projected = json.dumps(json.loads(raw)["taskArns"])
        counted = subprocess.run(
            ["jq", "length"], input=projected, capture_output=True, text=True, check=True
        ).stdout.strip()
        assert counted == expected


def test_sleep_enforcement_clamps_scaling_bounds_and_drains_staging():
    doc = _workflow_yaml(LIFECYCLE)
    run = next(s for s in _steps(doc, "sleep") if s.get("id") == "enforce-sleep")["run"]
    assert "--min-capacity 0 --max-capacity 0" in run
    assert "starts_with(ResourceId, 'service/${STAGING_CLUSTER}/')" in run
    assert "staging autoscaling target set differs from the runtime matrix" in run
    assert "could not clamp autoscaling target" in run
    assert run.index("register-scalable-target") < run.index("update-service")
    assert run.index("stop-task") < run.index("staging did not reach exact zero services")


def test_ttl_guard_raises_a_blocking_alert_rather_than_passing_quietly():
    doc = _workflow_yaml(TTL_GUARD)
    alert = next(
        s
        for s in _steps(doc, "guard")
        if s.get("name") == "Blocking alert on an unaccountable staging environment"
    )
    assert str(alert["if"]).strip() == "always()"
    run = alert["run"]
    assert run.count("exit 1") >= 2, "the alert cannot fail the run"
    assert '"${ASLEEP:-unknown}" != true' in run
    assert '"${CONVERGED:-false}" != true' in run
    assert "action: apply-sleep" in run, (
        "the alert does not tell operators how to reconcile Terraform state"
    )


def test_the_scheduled_guard_can_never_reach_a_terraform_apply():
    """terraform-promote.yml is dispatch-only so no timer can apply; keep it so."""
    doc = _workflow_yaml(TTL_GUARD)
    assert "schedule" in _triggers(doc)
    for job, step, run in _all_run_blocks(doc):
        assert "gh workflow run" not in run, f"{job}:{step} dispatches a workflow from a timer"
        assert "-f action=apply" not in run, f"{job}:{step} reaches an apply from a timer"
        assert "workflows/terraform-promote.yml/dispatches" not in run
    assert _triggers(_workflow_yaml(PROMOTE_WORKFLOW)) == {"workflow_dispatch"}


BUSINESS_HOURS = "staging-business-hours.yml"


def test_business_hours_schedule_only_drives_the_reviewed_lifecycle():
    """The weekday wake/sleep timer starts the reviewed lifecycle, nothing more.

    It holds no AWS credentials, runs no Terraform, never dispatches
    terraform-promote.yml directly, and can only ask for the pilot staging
    lane's plan-wake, apply-wake (with the plan it just reviewed) or
    apply-sleep. terraform-promote.yml stays workflow_dispatch-only.
    """
    doc = _workflow_yaml(BUSINESS_HOURS)
    assert _triggers(doc) == {"schedule", "workflow_dispatch"}
    text = _workflow(BUSINESS_HOURS)
    assert "aws-actions/configure-aws-credentials" not in text
    assert "id-token: write" not in text
    assert doc["permissions"] == {"contents": "read", "actions": "write"}
    for job, step, run in _all_run_blocks(doc):
        assert "terraform" not in run, f"{job}:{step} runs Terraform"
        assert PROMOTE_WORKFLOW not in run, f"{job}:{step} reaches terraform-promote.yml directly"
        actions = set(re.findall(r"-f action=([a-z-]+)", run))
        assert actions <= {"plan-wake", "apply-wake", "apply-sleep"}, (job, step, actions)
        if "gh workflow run" in run:
            assert '"$LIFECYCLE_WORKFLOW"' in run
    assert doc["env"]["LIFECYCLE_WORKFLOW"] == LIFECYCLE
    assert doc["env"]["DEPLOYMENT_LANE"] == "pilot"
    wake = next(run for _, step, run in _all_run_blocks(doc) if step == "Wake through the reviewed plan")
    # apply-wake consumes exactly the plan this run produced and reviewed.
    assert '-f plan_run_id="$plan_run_id"' in wake
    assert '-f plan_checksum="$plan_checksum"' in wake
    assert "-f confirm_runtime_wake=true" in wake
    assert wake.index("action=plan-wake") < wake.index("action=apply-wake")
    assert _triggers(_workflow_yaml(PROMOTE_WORKFLOW)) == {"workflow_dispatch"}


def test_business_hours_follow_new_york_time_on_weekdays():
    """One cron per New York UTC offset; only the matching one acts."""
    doc = _workflow_yaml(BUSINESS_HOURS)
    crons = {entry["cron"] for entry in _on(doc)["schedule"]}
    assert crons == {"15 12 * * 1-5", "15 13 * * 1-5", "0 21 * * 1-5", "0 22 * * 1-5"}
    choose = next(run for _, step, run in _all_run_blocks(doc) if step == "Choose the transition")
    assert "TZ=America/New_York date +%z" in choose
    assert '"15 12 * * 1-5|-0400"|"15 13 * * 1-5|-0500") transition=wake' in choose
    assert '"0 21 * * 1-5|-0400"|"0 22 * * 1-5|-0500") transition=sleep' in choose
    assert "*) transition=skip" in choose
    # A lease longer than the lifecycle cap would be refused at wake time.
    assert int(doc["env"]["MAX_AWAKE_HOURS"]) <= 8


def test_scheduled_wake_can_be_held_without_holding_sleep_or_manual_wake():
    """STAGING_WAKE_HOLD pauses only the timer's wake.

    Sleep is a cost and safety control, and an operator's manual dispatch is an
    explicit decision, so neither may be held by the variable.
    """
    doc = _workflow_yaml(BUSINESS_HOURS)
    step = next(
        step
        for job in doc["jobs"].values()
        for step in job["steps"]
        if step.get("name") == "Choose the transition"
    )
    assert step["env"]["WAKE_HOLD"] == "${{ vars.STAGING_WAKE_HOLD }}"
    run = step["run"]
    assert "${{" not in run
    hold = (
        'if [ "$transition" = wake ] && [ "$EVENT_NAME" = schedule ] '
        '&& [ "${WAKE_HOLD:-}" = true ]; then'
    )
    assert hold in run
    # The hold runs after the transition is chosen and before it is validated.
    assert run.index('transition="$REQUESTED"') < run.index(hold) < run.index(
        "wake|sleep|skip) ;;"
    )
    assert "transition=skip" in run[run.index(hold):]


# ---------------------------------------------------------------------------
# Shell hygiene
# ---------------------------------------------------------------------------


def test_every_multiline_run_block_enables_strict_bash():
    """GitHub's default shell is `bash -e {0}`: no -u, and no pipefail."""
    offenders = []
    for name in (LIFECYCLE, TTL_GUARD):
        for job, step, run in _all_run_blocks(_workflow_yaml(name)):
            body = [ln for ln in run.splitlines() if ln.strip() and not ln.strip().startswith("#")]
            if len(body) < 2:
                continue  # a single command: bash -e already fails the step
            if not _enables_strict_bash(run):
                offenders.append(f"{name}:{job}:{step}")
    assert offenders == [], "multi-line run blocks without `set -euo pipefail`: " + ", ".join(
        offenders
    )


def test_strict_bash_detection_rejects_a_comment_that_merely_says_pipefail():
    """Guards the guard: a sibling's equivalent test passed on a comment."""
    assert _enables_strict_bash("set -euo pipefail\nterraform version")
    assert not _enables_strict_bash("# set -euo pipefail\nterraform version")
    assert not _enables_strict_bash("echo 'pipefail'\nterraform version")
    assert not _enables_strict_bash("set -e\nterraform version")
    assert not _enables_strict_bash("set -eu\nterraform version")


def test_inputs_reach_shell_through_env_blocks_not_inline_interpolation():
    for name in (LIFECYCLE, TTL_GUARD):
        for job, step, run in _all_run_blocks(_workflow_yaml(name)):
            assert "${{" not in run, (
                f"{name}:{job}:{step} interpolates an expression straight into shell"
            )


def test_no_secret_is_interpolated_into_a_run_block():
    for name in (LIFECYCLE, TTL_GUARD):
        text = _workflow(name)
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("run:") or stripped.startswith("- run:"):
                assert "secrets." not in stripped, f"{name}: inline secret in {stripped}"


# ---------------------------------------------------------------------------
# Fail-closed live state: an AWS call nobody checked proves nothing
# ---------------------------------------------------------------------------


def test_no_aws_call_is_read_through_an_unchecked_process_substitution():
    """`mapfile -t x < <(aws ...)` discards the AWS exit status.

    `pipefail` does not reach into a process substitution, so a throttle, an API
    error or an expired credential yields an EMPTY array — which every reader
    here interprets as "no services", i.e. "staging is asleep". Every AWS call
    must be run on its own with its status checked, and only then split.
    """
    offenders = []
    pattern = re.compile(r"<\s*<\(\s*aws\b")
    for name in (LIFECYCLE, TTL_GUARD):
        for job, step, run in _all_run_blocks(_workflow_yaml(name)):
            for line in re.sub(r"\\\n\s*", " ", run).splitlines():
                if pattern.search(line):
                    offenders.append(f"{name}:{job}:{step}: {line.strip()[:70]}")
    assert offenders == [], (
        "AWS output read through a process substitution, discarding its exit "
        "status: " + "; ".join(offenders)
    )


def test_no_aws_call_that_decides_staging_state_discards_its_stderr():
    """`2>/dev/null` on a state-deciding call hides the reason it failed.

    The one legitimate use is best-effort EVIDENCE collection, which is written
    into `.artifacts/` and explicitly tolerated with `|| true`. Nothing reads
    those files to decide anything, and the exemption is narrow enough that a
    silenced decision cannot borrow it.
    """
    offenders = []
    for name in (LIFECYCLE, TTL_GUARD):
        for job, step, run in _all_run_blocks(_workflow_yaml(name)):
            for line in re.sub(r"\\\n\s*", " ", run).splitlines():
                stripped = line.strip()
                if stripped.startswith("#") or "2>/dev/null" not in stripped:
                    continue
                if not re.search(r"\baws (ecs|application-autoscaling) ", stripped):
                    continue
                best_effort = "|| true" in stripped and "> .artifacts/" in stripped
                if not best_effort:
                    offenders.append(f"{name}:{job}:{step}: {stripped[:70]}")
    assert offenders == [], (
        "an ECS/autoscaling call that decides whether staging is asleep swallows "
        "its stderr: " + "; ".join(offenders)
    )


def test_the_cleanup_gate_treats_an_unreadable_staging_state_as_not_asleep():
    """"Provably at zero" must not pass on the strength of a failed API call."""
    step = next(
        s for s in _steps(_workflow_yaml(LIFECYCLE), "sleep") if s.get("id") == "already"
    )
    run = step["run"]
    assert "asleep=true" in run
    # Every failure path publishes `unknown`, and none of them publishes `true`.
    assert run.count("asleep=unknown") >= 8, (
        "not every unreadable-state path reports the state as unknown"
    )
    for guard in (
        'if ! services_raw="$(aws ecs list-services',
        'if ! aws ecs describe-services',
    ):
        assert guard in run, f"{guard} is not status-checked"
    assert "must not be treated as asleep" in run
    # `asleep=true` has one legitimate source: the desired-count reading (or
    # the no-service equivalent) is zero and a separate task listing proves
    # there is no running/pending task. An empty service list must still reach
    # that task check.
    assert run.count("echo 'asleep=true'") == 1
    first_guard = run.index('if ! services_raw="$(aws ecs list-services')
    assert all(
        position > first_guard
        for position in (run.index("asleep=true"), run.rindex("asleep=true"))
    ), "staging can be declared asleep before its state was successfully read"
    assert re.search(r"''\|\*\[!0-9\]\*\)", run), (
        "a non-numeric desired-count reading is accepted as a count"
    )
    # An unknown state must not skip the reviewed sleep plan or the cost stop.
    doc = _workflow_yaml(LIFECYCLE)
    plan_step = next(s for s in _steps(doc, "sleep") if s.get("id") == "sleep-plan")
    assert "steps.already.outputs.asleep != 'true'" in str(plan_step["if"])
    assert "needs.select-profile.outputs.apply_sleep == 'true'" in str(plan_step["if"]), (
        "a live zero envelope can hide an awake Terraform state that still needs a reviewed sleep apply"
    )
    enforce = next(s for s in _steps(doc, "sleep") if s.get("id") == "enforce-sleep")
    assert "steps.already.outputs.asleep != 'true'" in str(enforce["if"])
    assert str(enforce["if"]).startswith("always()")


def test_already_asleep_requires_the_exact_live_service_set(tmp_path):
    step = next(s for s in _steps(_workflow_yaml(LIFECYCLE), "sleep") if s.get("id") == "already")
    cluster = "AETHER-staging"
    backend = f"{cluster}-backend"
    worker = f"{cluster}-lean-worker"
    extra = f"{cluster}-orphan"
    for index, (names, stopping_status, expected) in enumerate((
        ([backend, worker], None, "true"),
        ([backend], None, "false"),
        ([backend, worker, extra], None, "false"),
        ([backend, worker], "RUNNING", "false"),
    )):
        output = tmp_path / f"already-{index}.output"
        rows = json.dumps([
            {"name": name, "desired": 0, "running": 0, "pending": 0}
            for name in names
        ])
        targets = json.dumps([
            {"id": f"service/{cluster}/{name}", "min": 0, "max": 0}
            for name in (backend, worker)
        ])
        script = """mapfile() {
          local variable="$2" line
          eval "$variable=()"
          while IFS= read -r line; do
            eval "$variable+=(\"\\$line\")"
          done
        }
        aws() {
          case "$*" in
            *"ecs list-services"*) printf '%s\\n' "$MOCK_SERVICE_ARNS" ;;
            *"ecs describe-services"*) printf '%s\\n' "$MOCK_SERVICE_ROWS" ;;
            *"ecs list-tasks"*"--desired-status STOPPED"*) printf '%s\\n' "$MOCK_STOPPED_TASKS" ;;
            *"ecs list-tasks"*) printf '[]\\n' ;;
            *"ecs describe-tasks"*) printf '%s\\n' "$MOCK_STOPPED_DESCRIBED" ;;
            *"application-autoscaling describe-scalable-targets"*) printf '%s\\n' "$MOCK_TARGETS" ;;
            *) return 1 ;;
          esac
        }
        """ + step["run"]
        env = {
            **os.environ,
            "PATH": f"{ROOT / '.venv' / 'bin'}:{os.environ['PATH']}",
            "STAGING_CLUSTER": cluster,
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_OUTPUT": str(output),
            "MOCK_SERVICE_ARNS": "\t".join(
                f"arn:aws:ecs:us-east-1:123456789012:service/{cluster}/{name}" for name in names
            ),
            "MOCK_SERVICE_ROWS": rows,
            "MOCK_TARGETS": targets,
            "MOCK_STOPPED_TASKS": json.dumps(["arn:aws:ecs:task/stopping"] if stopping_status else []),
            "MOCK_STOPPED_DESCRIBED": json.dumps({
                "failures": [],
                "tasks": [{"lastStatus": stopping_status}] if stopping_status else [],
            }),
        }
        result = subprocess.run(
            ["bash", "-c", script], cwd=ROOT, env=env,
            capture_output=True, text=True, check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert f"asleep={expected}" in output.read_text()


def test_already_asleep_apply_sleep_still_reconciles_reviewed_state(tmp_path):
    doc = _workflow_yaml(LIFECYCLE)
    route = next(s for s in _steps(doc, "select-profile") if s.get("id") == "route")["run"]
    assert re.search(r"apply-sleep\)\s+plan_sleep=true; apply_sleep=true", route)
    assert re.search(r"full-rehearsal\).*?plan_sleep=true; apply_sleep=true", route, re.S)

    sleep_steps = _steps(doc, "sleep")
    plan = next(s for s in sleep_steps if s.get("id") == "sleep-plan")
    verify = next(s for s in sleep_steps if s.get("id") == "sleep-verify")
    apply = next(s for s in sleep_steps if s.get("id") == "sleep-apply")
    assert "needs.select-profile.outputs.apply_sleep == 'true'" in str(plan["if"])
    preflight = plan["run"].split("reconcile_staging_state()", 1)[0]
    result = subprocess.run(
        ["bash", "-c", preflight], cwd=ROOT,
        env={**os.environ, "GH_TOKEN": "test", "BACKEND_IMAGE_DIGEST": ""},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert "apply-sleep requires an approved backend_image_digest" in result.stdout
    assert "steps.sleep-plan.outputs.plan_run_id != ''" in str(verify["if"])
    assert "steps.sleep-verify.outputs.plan_checksum != ''" in str(apply["if"])
    assert "steps.already.outputs.asleep" not in str(apply["if"])

    report = next(s for s in sleep_steps if s.get("id") == "report")
    output = tmp_path / "report.output"
    summary = tmp_path / "report.summary"
    env = {
        **os.environ,
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary),
        "APPLY_SLEEP": "true",
        "ALREADY_ASLEEP": "true",
        "SLEEP_APPLY_CONCLUSION": "success",
        "ENFORCE_RESULT": "skipped",
        "ZERO_OK": "true",
        "RESIDUAL_TASKS": "0",
    }
    result = subprocess.run(
        ["bash", "-c", report["run"]], cwd=ROOT, env=env,
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "cleanup_result=success" in output.read_text()
    assert "manual_intervention_required=false" in output.read_text()


def test_the_residual_check_never_reports_zero_it_could_not_measure():
    step = next(
        s for s in _steps(_workflow_yaml(LIFECYCLE), "sleep") if s.get("id") == "residual"
    )
    run = step["run"]
    # Service, autoscaling, and residual-task reads all have explicit failure
    # branches; each branch sets zero_ok=false before the report is emitted.
    assert run.count("zero_ok=false") >= 13, (
        "a residual measurement path no longer fails closed"
    )
    assert run.count("residual_tasks=unknown") >= 1
    for message in (
        "could not enumerate staging ECS services",
        "could not describe staging ECS services",
        "could not read staging autoscaling targets",
    ):
        assert message in run, f"{message!r} is not reported"
    assert "must not be reported as zero" in run
    # The old swallow: `... > file 2>/dev/null || echo '[]' > file` made an
    # unreadable autoscaling namespace look empty.
    assert "|| echo '[]' > .artifacts/sleep/autoscaling.json" not in run


def test_the_cleanup_report_fails_on_an_unproven_zero():
    report = next(
        s for s in _steps(_workflow_yaml(LIFECYCLE), "sleep") if s.get("id") == "report"
    )
    run = report["run"]
    assert '[ "${ZERO_OK:-false}" != true ]' in run, (
        "an absent zero_ok is not treated as a failure"
    )
    assert '[ "${ALREADY_ASLEEP:-unknown}" = unknown ]' in run, (
        "an unknown pre-sleep state does not fail the cleanup"
    )
    assert "never proven to be at zero" in run
    assert report["env"]["ZERO_OK"] == "${{ steps.residual.outputs.zero_ok }}"
    assert report["env"]["ALREADY_ASLEEP"] == "${{ steps.already.outputs.asleep }}"
    # The disclosure reaches the summary a human reads.
    assert "staging proven at zero after sleep" in run
    assert 'exit 1' in run


def test_cleanup_report_never_downgrades_unproven_zero_to_degraded(tmp_path):
    report = next(
        s for s in _steps(_workflow_yaml(LIFECYCLE), "sleep") if s.get("id") == "report"
    )
    for already_asleep, zero_ok, sleep_apply, expected in (
        ("false", "false", "failure", "failure"),
        ("false", "true", "failure", "degraded"),
        ("true", "true", "failure", "failure"),
    ):
        output = tmp_path / f"report-{already_asleep}-{zero_ok}.output"
        summary = tmp_path / f"report-{already_asleep}-{zero_ok}.summary"
        env = {
            **os.environ,
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(summary),
            "APPLY_SLEEP": "true",
            "ALREADY_ASLEEP": already_asleep,
            "SLEEP_APPLY_CONCLUSION": sleep_apply,
            "ENFORCE_RESULT": "skipped" if already_asleep == "true" else "success",
            "DRAIN_OK": "true",
            "ZERO_OK": zero_ok,
            "OUTSIDE_TERRAFORM_ACTIONS": "1",
            "RESIDUAL_TASKS": "unknown" if zero_ok == "false" else "0",
        }
        result = subprocess.run(
            ["bash", "-c", report["run"]], cwd=ROOT, env=env,
            capture_output=True, text=True, check=False,
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert f"cleanup_result={expected}" in output.read_text()
        assert f"| cleanup result | {expected} |" in summary.read_text()


def test_the_ttl_guard_never_reports_asleep_on_an_unreadable_environment():
    """The guard's header promises fail-closed; live ECS state is part of that."""
    state = _guard_step("state")["run"]
    assert 'if ! services_raw="$(aws ecs list-services' in state
    assert "state_known=false" in state
    assert state.count("state_known=false") == 4, (
        "an unreadable-state path no longer publishes state_known=false"
    )
    assert "will not be reported as asleep" in state
    assert "state_known=true" in state
    # The verification pass reports `unknown`, never a fabricated zero.
    verify = _guard_step("verify")["run"]
    assert "residual=unknown" in verify
    assert 'if ! services_raw="$(aws ecs list-services' in verify
    assert "residual staging compute is UNKNOWN" in verify

    alert = _guard_step("Blocking alert on an unaccountable staging environment")
    run = alert["run"]
    assert alert["env"]["STATE_KNOWN"] == "${{ steps.state.outputs.state_known }}"
    assert 'state_known="${STATE_KNOWN:-false}"' in run, (
        "an absent state reading defaults to readable"
    )
    assert 'if [ "$state_known" != true ]' in run and "manual=true" in run
    # A non-numeric task count is unknown, and unknown demands a human.
    assert run.count("''|*[!0-9]*)") == 2, (
        "an unknown awake or residual task count is not detected"
    )
    # The `staging is asleep` notice is reachable only from a known-good reading.
    asleep_branch = run.split("::notice::staging is asleep")[0]
    assert 'if [ "$awake_known" = true ] && [ "${AWAKE_TASKS}" -gt 0 ]' in asleep_branch, (
        "the guard can announce that staging is asleep without having read it"
    )
    assert run.count("exit 1") >= 2


def test_the_ttl_guard_enforcement_fails_closed_on_an_unreadable_environment():
    run = _guard_step("enforce")["run"]
    assert 'if services_raw="$(aws ecs list-services' in run
    assert "could not enumerate staging ECS services" in run
    assert 'if targets_raw="$(aws application-autoscaling describe-scalable-targets' in run
    assert "the sleep bounds are unknown" in run
    assert "--max-capacity 0" in run
    assert "--max-capacity 0" in run[: run.index("aws ecs update-service")]


# ---------------------------------------------------------------------------
# The autoscaling namespace is account-wide: match the cluster exactly
# ---------------------------------------------------------------------------


def test_every_autoscaling_query_matches_the_staging_cluster_exactly():
    """`contains(ResourceId, 'AETHER-staging')` reaches other clusters.

    `describe-scalable-targets --service-namespace ecs` is ACCOUNT-WIDE and its
    ResourceId is `service/<cluster>/<service>`. A substring match hands an
    hourly cron the authority to zero the autoscaling floor of a service in any
    cluster whose name merely contains this one.
    """
    offenders, checked = [], 0
    for name in (LIFECYCLE, TTL_GUARD):
        for job, step, run in _all_run_blocks(_workflow_yaml(name)):
            if "describe-scalable-targets" not in run:
                continue
            checked += 1
            where = f"{name}:{job}:{step}"
            if "contains(ResourceId" in run:
                offenders.append(f"{where} matches the cluster by substring")
            if "starts_with(ResourceId, 'service/${STAGING_CLUSTER}/')" not in run:
                offenders.append(f"{where} does not anchor the cluster segment")
    assert checked >= 2, "the autoscaling queries disappeared rather than being fixed"
    assert offenders == [], "; ".join(offenders)


# ---------------------------------------------------------------------------
# The recorded staging_state is load-bearing, in both directions
# ---------------------------------------------------------------------------


def test_the_recorded_staging_state_is_asserted_in_both_wake_and_sleep():
    """It was written by terraform-promote.yml and read by nobody.

    The AUTHORITATIVE control on the applied shape is still the desired-count
    assertion against the plan JSON — this is the cheap cross-check that the
    plan under review is the one that was requested.
    """
    doc = _workflow_yaml(LIFECYCLE)
    expectations = {
        "wake-plan": "awake",
        "wake-validate": "awake",
        "sleep": "asleep",
    }
    for job, state in expectations.items():
        step = next(
            s for s in _steps(doc, job)
            if s.get("run") and "reviewed.staging-state" in s["run"]
        )
        assert step["env"]["EXPECTED_STATE"] == state, f"{job} expects the wrong state"
        assert 'test "$(cat reviewed.staging-state)" = "$EXPECTED_STATE"' in step["run"], (
            f"{job} reads the recorded staging_state without comparing it"
        )
        assert "not ${EXPECTED_STATE}" in step["run"]
        required = step["run"].split("for artefact in", 1)[1].split("do", 1)[0]
        assert "reviewed.staging-state" in required, (
            f"{job} does not require the recorded staging_state to be present"
        )
    # The stronger control it backs up is still the one doing the real work.
    assert "planned ECS desired counts" in _job_script(doc, "wake-validate")
    assert "planned ECS desired counts" in _job_script(doc, "sleep")


# ---------------------------------------------------------------------------
# Rehearsal probes must exercise the deployed ingestion and entitlement
# contracts, not only HTTP status codes. /v1/batch answers 200 with per-event
# verdicts, so a non-canonical type or a missing consent receipt used to pass
# the smoke silently and surface only as a five-minute drain timeout.
# ---------------------------------------------------------------------------


def _canonical_event_types() -> frozenset:
    import importlib.util

    path = ROOT / "services" / "api" / "ingestion" / "ingestion" / "generated_registry.py"
    spec = importlib.util.spec_from_file_location("_generated_event_registry", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CANONICAL_EVENT_TYPES


def _smoke_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("_smoke_test", ROOT / "scripts" / "smoke_test.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module by name
    spec.loader.exec_module(module)
    return module


def test_rehearsal_and_smoke_events_use_canonical_event_types():
    canonical = _canonical_event_types()
    rehearsal = _job_script(_workflow_yaml(LIFECYCLE), "rehearse")
    sent = set(re.findall(r'"type":\s*"([a-z_]+)"', rehearsal))
    smoke = (ROOT / "scripts" / "smoke_test.py").read_text(encoding="utf-8")
    sent |= set(re.findall(r'_canonical_event\(\s*"([a-z_]+)"', smoke))
    assert sent, "no ingestion probe event types were found"
    assert sent <= canonical, f"non-canonical probe event types: {sorted(sent - canonical)}"


def test_smoke_batch_checks_require_every_event_to_be_accepted():
    module = _smoke_module()
    runner_cls = next(
        value for value in vars(module).values()
        if isinstance(value, type) and hasattr(value, "_batch_verdict")
    )
    verdict = runner_cls._batch_verdict
    rejected = json.dumps({"accepted": 0, "rejected": 1, "events": [
        {"status": "rejected", "reason": "consent_receipt_missing:analytics"}]})
    ok, detail = verdict(200, rejected, 1)
    assert ok is False and "consent_receipt_missing:analytics" in detail
    assert verdict(200, json.dumps({"accepted": 3, "rejected": 0}), 3)[0] is True
    smoke = (ROOT / "scripts" / "smoke_test.py").read_text(encoding="utf-8")
    assert smoke.count("self._grant_consent(") == 2, (
        "smoke ingestion no longer records a consent receipt for its subject"
    )


def test_rehearsal_isolation_proves_the_peer_cannot_read_written_data():
    run = next(
        s for s in _steps(_workflow_yaml(LIFECYCLE), "rehearse")
        if s.get("name") == "Create the isolated rehearsal tenant and verify tenant isolation"
    )["run"]
    write = run.index('call("POST", "/v1/consent/records", key=os.environ["REHEARSAL_TENANT_API_KEY"]')
    peer_read = run.index('key=os.environ["ISOLATION_PEER_API_KEY"])')
    assert write < peer_read, "the peer read must target a record the rehearsal tenant wrote"
    assert "/v1/consent/records/{peer_id}" not in run, (
        "a subject-keyed read of the peer tenant id is not a tenant-isolation test"
    )


def test_rehearsal_primary_tenant_is_entitled_to_the_capabilities_it_checks():
    run = next(
        s for s in _steps(_workflow_yaml(LIFECYCLE), "rehearse")
        if s.get("name") == "Bootstrap run-scoped rehearsal tenants and API keys"
    )["run"]
    assert 'create_tenant("Primary", "enterprise")' in run
    assert '], "enterprise")' in run


def test_rehearsal_isolation_peer_plan_grants_identity_resolution():
    # Rehearsal run 43357241871 got 403 from POST /v1/identity/resolve: the
    # peer was a free (alpha) tenant, and the Unification service gives alpha
    # no access. Check the peer's key tier against the real service catalog.
    run = next(
        s for s in _steps(_workflow_yaml(LIFECYCLE), "rehearse")
        if s.get("name") == "Bootstrap run-scoped rehearsal tenants and API keys"
    )["run"]
    assert 'call("POST", "/v1/identity/resolve"' in run
    tenant = re.search(r'create_tenant\("Isolation", "(\w+)"\)', run)
    key = re.search(r'create_key\(peer_id, "Isolation", \[[^\]]*\], "(\w+)"\)', run)
    assert tenant and key, "isolation peer bootstrap shape changed"
    assert tenant.group(1) == key.group(1)
    backend = str(ROOT / "services" / "api")
    original_path, original_mods = list(sys.path), set(sys.modules)
    sys.path.insert(0, backend)
    try:
        from shared.auth.auth import APIKeyTier, legacy_tier_to_plan
        from shared.plans.service_catalog import check_plan_access, resolve_service

        service = resolve_service("/v1/identity/resolve")
        assert service is not None
        plan = legacy_tier_to_plan(APIKeyTier(key.group(1)))
        assert check_plan_access(plan, service) is not None, (
            f"{key.group(1)} ({plan.value}) cannot call /v1/identity/resolve"
        )
    finally:
        sys.path[:] = original_path
        for name in set(sys.modules) - original_mods:
            sys.modules.pop(name, None)


def test_rehearsal_playwright_steps_run_only_their_spec():
    # `pnpm run e2e -- --reporter=line <spec>` forwarded a literal `--`;
    # Playwright then ran all 32 tests against the live UI. The fixture run
    # also needs @olympuslabs/aether-shared built for Vite to resolve it.
    steps = {s.get("name"): s for s in _steps(_workflow_yaml(LIFECYCLE), "rehearse")}
    deps = next(s for s in steps.values() if s.get("id") == "identity_ui_dependencies")["run"]
    # Run 43365158651: Vite then failed on @olympuslabs/aether-web, and the reporter on
    # @aether/proof-runner. Every workspace package they import is built.
    # Run 43380069776: the CI pnpm ignored `<pkg>...` for these "*" workspace
    # links. Every package is installed by name, and each build layer must
    # come after the layers its workspace dependencies live in.
    install, _, builds = deps.partition("pnpm --filter '@olympuslabs/aether-shared' run build")
    assert builds, "the @olympuslabs/aether-shared build no longer runs first"
    layers = [["@olympuslabs/aether-shared"]] + [
        re.findall(r"--filter '([^']+)'", line)
        for line in builds.splitlines() if "run build" in line
    ]
    position = {name: index for index, layer in enumerate(layers) for name in layer}
    manifests = {
        "@olympuslabs/aether-web": "packages/sdk/web",
        "@aether/proof-contracts": "tests/e2e/proof/packages/contracts",
        "@aether/proof-fixtures": "tests/e2e/proof/packages/fixtures",
        "@aether/proof-runner": "tests/e2e/proof/packages/runner",
    }
    for name, directory in manifests.items():
        assert name in position, f"{name} is not built"
        assert f"--filter '{name}'" in install, f"{name} is not installed"
        manifest = json.loads((ROOT / directory / "package.json").read_text())
        for dependency in {**manifest.get("dependencies", {}), **manifest.get("devDependencies", {})}:
            if dependency in position:
                assert position[dependency] < position[name], f"{name} builds before {dependency}"
    for name, spec in (
        ("Run identity UI evidence with fixture API", "identity-continuity.spec.ts"),
        ("Run authenticated live staging identity UI evidence", "identity-continuity-live.spec.ts"),
    ):
        run = steps[name]["run"]
        assert "run e2e --" not in run
        assert f"exec playwright test --reporter=line src/test/e2e/{spec}" in run


def test_rehearsal_ingestion_probes_fail_fast_on_per_event_rejection():
    steps = {s.get("name"): s["run"] for s in _steps(_workflow_yaml(LIFECYCLE), "rehearse") if s.get("run")}
    capability = steps["Capability checks (auth, consent, ingestion, queue, graph, analytics, ML)"]
    assert 'ingested.get("accepted"' in capability
    retry = steps["Failure and retry checks"]
    assert retry.index('"/v1/consent/records"') < retry.index('first, _first_body = call("POST", "/v1/batch"')
    assert '_first_body.get("accepted"' in retry


def test_standalone_plan_wake_surfaces_the_apply_wake_inputs():
    """A standalone plan-wake is followed by a human apply-wake that needs the
    plan run id and checksum. Job outputs are invisible outside the run, and
    the promotion only lists the checksum in its UI summary, so the verify step
    must print both values to the log and the run summary."""
    job = _workflow_yaml("staging-lifecycle.yml")["jobs"]["wake-plan"]
    verify = next(s for s in job["steps"] if s.get("id") == "verify")
    assert verify["env"]["PLAN_RUN_ID"] == "${{ steps.dispatch.outputs.plan_run_id }}"
    run = verify["run"]
    assert 'plan_run_id=${PLAN_RUN_ID} plan_checksum=${checksum}' in run
    assert "GITHUB_STEP_SUMMARY" in run
    assert run.index("GITHUB_STEP_SUMMARY") > run.index('checksum="$(sha256sum reviewed.tfplan')


def test_identity_provider_proof_deferral_is_opt_in_narrow_and_recorded() -> None:
    """Deferring the live provider proof must be explicit (default required), skip
    only the provider-connection steps, and leave evidence that the run is not
    identity-continuity proof. The pilot wrapper must pass the choice through."""
    for name in (LIFECYCLE, "pilot-staging.yml"):
        doc = _workflow_yaml(name)
        inputs = (doc.get(True) or doc["on"])["workflow_dispatch"]["inputs"]
        assert inputs["identity_provider_proof"]["options"] == ["required", "deferred"], name
        assert inputs["identity_provider_proof"]["default"] == "required", name

    doc = _workflow_yaml(LIFECYCLE)
    gated = "inputs.identity_provider_proof != 'deferred'"
    preflight = {s.get("name"): s for s in _steps(doc, "preflight-rehearsal-inputs")}
    assert gated in preflight["Validate identity provider inputs before wake planning"]["if"]
    assert "deferred" in preflight["Record deferred identity provider proof"]["if"]

    rehearse = {s.get("name"): s for s in _steps(doc, "rehearse")}
    # The capture step binds the live scenario run summary, so it belongs to
    # the deferred provider-proof chain (run 43452018367 failed it on the
    # missing summary).
    for step in ("Bootstrap run-scoped provider connection for identity reimport",
                 "Run live identity continuity scenarios",
                 "Capture identity continuity evidence",
                 "Collect and validate identity continuity staging proof pack"):
        assert gated in rehearse[step]["if"], step
    evidence = rehearse["Record deferred identity provider proof evidence"]
    assert "deferred" in evidence["if"]
    assert '"counts_as_identity_continuity_proof": False' in evidence["run"]
    # Nothing else in the rehearsal may key off the deferral.
    others = [n for n, s in rehearse.items() if "identity_provider_proof" in str(s.get("if", ""))]
    assert sorted(others) == sorted([
        "Record deferred identity provider proof evidence",
        "Bootstrap run-scoped provider connection for identity reimport",
        "Run live identity continuity scenarios",
        "Capture identity continuity evidence",
        "Collect and validate identity continuity staging proof pack",
    ])
    assert '-f identity_provider_proof="$IDENTITY_PROVIDER_PROOF"' in _workflow("pilot-staging.yml")


def test_identity_key_mount_shape_reaches_every_rehearsal_contract_check() -> None:
    """First-time setup wakes with identity_verification_secrets_enabled=false
    before the keys exist. Every task-definition contract check on the rehearsal
    path must honour that input, as terraform-promote does; otherwise the
    documented first-time path can never pass the pre-wake or delivery check."""
    lifecycle = _workflow(LIFECYCLE)
    deploy = _workflow("deploy.yml")
    for name, text in ((LIFECYCLE, lifecycle), ("deploy.yml", deploy), ("terraform-promote.yml",
                                                                         _workflow("terraform-promote.yml"))):
        calls = text.split("check_staging_task_definition_contract.py")[1:]
        assert calls, name
        for call in calls:
            assert "--identity-verification-secrets-enabled" in call.split("\n\n")[0].split("python ")[0], name
    assert 'IDENTITY_VERIFICATION_SECRETS_ENABLED: ${{ inputs.identity_verification_secrets_enabled }}' in lifecycle
    assert '-f identity_verification_secrets_enabled="${IDENTITY_VERIFICATION_SECRETS_ENABLED:-true}"' in lifecycle
    deploy_inputs = (_workflow_yaml("deploy.yml").get(True) or _workflow_yaml("deploy.yml")["on"])[
        "workflow_dispatch"]["inputs"]
    assert deploy_inputs["identity_verification_secrets_enabled"]["default"] == "true"


def test_pilot_wrapper_tolerates_a_briefly_unreadable_dispatched_run() -> None:
    """GitHub can answer Not Found for a run it just created; the wrapper must
    retry within a bounded window instead of failing a healthy rehearsal
    (pilot run 43314557878). It uses the same helper as the lifecycle, which
    retries only a 404 and fails every other error at once."""
    text = _workflow("pilot-staging.yml")
    helper = text[text.index("dispatch_and_wait() {"):text.index("reconcile_pilot_price_secret_state() {")]
    assert 'status="$(scripts/ci/run_status.sh "$GITHUB_REPOSITORY" "$run_id")" || exit 1' in helper
    assert 'if [ "$status" = lookup_pending ]; then sleep 5; continue; fi' in helper
    assert "visible_by" not in helper


def test_reconcile_imports_a_live_amplify_branch_terraform_does_not_own() -> None:
    """A live staging Amplify branch without a Terraform owner made the reviewed
    apply fail ("branch staging already exists", promotion run 43346276563).
    Every reconcile must import it at its canonical address, import-only."""
    text = _workflow("staging-state-reconcile.yml")
    step = text[text.index("- name: Import only the known staging resources"):]
    step = step[:step.index("\n      - name:", 10)] if "\n      - name:" in step[10:] else step
    assert "aws amplify get-branch --app-id \"$app_id\" --branch-name staging" in step
    assert 'aws_amplify_branch.main[\\"${app_key}\\"]' in step
    assert '"$branch_address" "${app_id}/staging"' in step
    assert 'grep -Fxq "$branch_address" "$state_list_file"' in step  # skip when already owned


@pytest.mark.parametrize("aws_mode, expect_rc, expect_import", [
    ("exists", 0, True), ("missing", 0, False), ("denied", 1, False),
])
def test_amplify_branch_probe_fails_on_errors_other_than_not_found(tmp_path, aws_mode, expect_rc, expect_import):
    # Only NotFoundException means "nothing to import". An AccessDenied or a
    # throttle used to read as "absent", so the reconcile passed and the next
    # apply failed again on "branch staging already exists".
    text = _workflow("staging-state-reconcile.yml")
    start = text.index('            if aws amplify get-branch --app-id "$app_id"')
    end = text.index("\n            fi\n", start) + len("\n            fi\n")
    block = "\n".join(line[12:] for line in text[start:end].splitlines())
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "aws").write_text(
        "#!/bin/bash\ncase \"$AWS_MODE\" in\n"
        "  exists) exit 0;;\n"
        "  missing) echo 'An error occurred (NotFoundException) when calling GetBranch' >&2; exit 254;;\n"
        "  denied) echo 'An error occurred (AccessDeniedException) when calling GetBranch' >&2; exit 254;;\n"
        "esac\n")
    (bin_dir / "terraform").write_text("#!/bin/bash\necho imported >> \"$RUNNER_TEMP/imports\"\n")
    for tool in ("aws", "terraform"):
        (bin_dir / tool).chmod(0o755)
    script = "set -euo pipefail\napp_id=app1\nbranch_address=addr\nBACKEND_IMAGE_DIGEST=sha256:x\n" + block
    result = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True,
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "AWS_MODE": aws_mode,
             "RUNNER_TEMP": str(tmp_path)},
    )
    assert result.returncode == expect_rc, result.stderr
    assert (tmp_path / "imports").exists() is expect_import
    if aws_mode == "denied":
        assert "AccessDeniedException" in result.stderr


def test_aurora_minor_version_drift_cannot_block_an_apply() -> None:
    """AWS auto-upgraded staging Aurora 16.8 -> 16.13 and the apply then tried to
    "upgrade" back to 16.8, which AWS rejects. engine_version must track the live
    minor release and be ignored after creation."""
    module = (ROOT / "infra/aws/terraform/modules/aurora/main.tf").read_text(encoding="utf-8")
    cluster = module[module.index('resource "aws_rds_cluster" "this"'):]
    cluster = cluster[:cluster.index("\nresource ")]
    assert 'engine_version = "16.13"' in cluster
    assert "ignore_changes  = [engine_version]" in cluster
    assert "prevent_destroy = true" in cluster


def test_nightly_drift_schedule_is_off_while_staging_sleeps() -> None:
    """The asleep-shape gate rejects any enabled staging schedule. The ML drift
    rule had no state switch, so no sleep plan could pass (rehearsal fail-safe
    sleep in lifecycle run 43349946026). Its state must follow staging_state."""
    module = (ROOT / "infra/aws/terraform/modules/ml_drift_lambda/main.tf").read_text(encoding="utf-8")
    rule = module[module.index('resource "aws_cloudwatch_event_rule" "nightly_drift"'):]
    rule = rule[:rule.index("\n}\n")]
    assert 'state = var.enabled ? "ENABLED" : "DISABLED"' in rule
    variables = (ROOT / "infra/aws/terraform/modules/ml_drift_lambda/variables.tf").read_text(encoding="utf-8")
    assert 'variable "enabled"' in variables and "default     = true" in variables
    root = (ROOT / "infra/aws/terraform/main.tf").read_text(encoding="utf-8")
    call = root[root.index('module "ml_drift_lambda"'):]
    call = call[:call.index("\n}\n")]
    assert "enabled = local.staging_state_multiplier > 0" in call


def test_sleep_drain_has_no_text_split_task_stop_after_convergence() -> None:
    # Rehearsal run 43349946026 failed its fail-safe sleep with "not
    # authorized to perform ecs:StopTask on resource task/[": a leftover tail
    # re-split the JSON task list as tab-separated text and tried to stop the
    # literal "[" token. Task stops belong only to the jq-parsed convergence
    # loop, and nothing may run after its final failure guard.
    doc = _workflow_yaml("staging-lifecycle.yml")
    step = next(
        s for s in _steps(doc, "sleep")
        if s.get("name") == "Enforce zero capacity bounds and wait for staging to drain"
    )
    script = step["run"]
    assert script.count("aws ecs stop-task") == 1
    assert "jq -r '.[]?' .artifacts/sleep/tasks-before.json" in script
    assert 'printf \'%s\' "$task_arns_raw" | tr' not in script
    assert "task_stop_count" not in script
    tail = script.rstrip().rsplit("exit 1", 1)[1]
    assert tail.strip() == "fi", f"code after the final failure guard: {tail!r}"
    for key in ("scaled_to_zero", "tasks_stopped"):
        assert script.count(f"printf '{key}=%s\\n'") == 1, key


def test_every_dispatched_run_poll_tolerates_a_brief_not_found():
    # Rehearsal run 43387214569: the sleep plan wait read the run it had just
    # dispatched, got `gh: Not Found (HTTP 404)` 0.3 s later, and set -e ended
    # the step. Every status poll goes through scripts/ci/run_status.sh, which
    # retries only a 404 within a bounded window (tested behaviourally in
    # test_ci_dispatch_helpers.py); no workflow keeps its own copy.
    for name in (LIFECYCLE, "pilot-staging.yml", "staging-business-hours.yml"):
        text = _workflow(name)
        raw = re.findall(r'gh api "repos/\$\{\w+\}/actions/runs/\$\{\w+\}" --jq \'\.status\'', text)
        assert not raw, f"{name}: status read bypasses scripts/ci/run_status.sh: {raw}"
        assert "scripts/ci/run_status.sh" in text, name
    assert _workflow(LIFECYCLE).count('"$(scripts/ci/run_status.sh "') == 7

def test_live_identity_ui_evidence_expects_the_routes_the_ui_calls():
    # The tenant UI reads /v1/identity/{activation-status,review-queue}; the
    # live spec expected the platform-operator /v1/admin/identity/* paths and
    # could never pass for a tenant admin session.
    endpoints = (ROOT / "apps/aether-web/src/lib/api/endpoints.ts").read_text(encoding="utf-8")
    spec = (ROOT / "apps/aether-web/src/test/e2e/identity-continuity-live.spec.ts").read_text(encoding="utf-8")
    for path in ("/v1/identity/activation-status", "/v1/identity/review-queue"):
        assert path in endpoints
        assert f"'{path}'" in spec
    assert "/v1/admin/identity/activation-status" not in spec
    assert "/v1/admin/identity/review-queue" not in spec
    for source in (spec, (ROOT / "scripts/identity_staging_capture.py").read_text(encoding="utf-8"),
                   (ROOT / "scripts/identity_continuity_staging_scenarios.py").read_text(encoding="utf-8")):
        assert "/v1/admin/identity/staging-proof" not in source
        assert "/v1/identity/staging-proof-capture" in source


def test_identity_evidence_key_can_read_capabilities_and_capture_waits_for_scenarios():
    # Run 43452018367: the evidence key held only "admin", which does not
    # imply "read", so the live UI's GET /v1/capabilities answered 403 and the
    # identity surfaces rendered as disabled. The capture step then failed on
    # the scenario summary the deferred provider proof never produces.
    steps = {s.get("name"): s for s in _steps(_workflow_yaml(LIFECYCLE), "rehearse")}
    bootstrap = steps["Bootstrap run-scoped rehearsal tenants and API keys"]["run"]
    mint = re.search(r'identity_capture_key = create_key\(\s*mine_id, "Identity Evidence", (\[[^\]]*\]), "enterprise"\)', bootstrap)
    assert mint, "identity evidence key mint changed shape"
    assert {"read", "write", "admin"} <= set(re.findall(r'"(\w+)"', mint.group(1)))
    capture = steps["Capture identity continuity evidence"]["if"]
    assert "inputs.identity_provider_proof != 'deferred'" in capture
    deferred = steps["Record deferred identity provider proof evidence"]["run"]
    assert '"Capture identity continuity evidence"' in deferred


def test_every_captured_workflow_dispatch_reports_its_failure():
    # Run 43462809460: `dispatch_output="$(gh workflow run ... 2>&1)"` failed,
    # set -e ended the step inside the substitution, and the captured gh error
    # was never printed. Every dispatch goes through
    # scripts/ci/dispatch_workflow.sh, which prints the failure and exits 1
    # without retrying (tested behaviourally in test_ci_dispatch_helpers.py).
    for name in (LIFECYCLE, "pilot-staging.yml", "staging-business-hours.yml"):
        text = (WORKFLOW_DIR / name).read_text(encoding="utf-8")
        assert "gh workflow run" not in text, f"{name}: dispatch bypasses scripts/ci/dispatch_workflow.sh"
        assert "scripts/ci/dispatch_workflow.sh" in text, name
    for name in ("pilot-staging.yml", "staging-business-hours.yml"):
        steps = [s for job in _workflow_yaml(name)["jobs"].values() for s in job.get("steps") or []]
        users = [s for s in steps if "scripts/ci/" in str(s.get("run", ""))]
        assert users, name
        job = next(j for j in _workflow_yaml(name)["jobs"].values()
                   if any("scripts/ci/" in str(s.get("run", "")) for s in j.get("steps") or []))
        checkout = next(s for s in job["steps"] if "actions/checkout" in str(s.get("uses", "")))
        assert "scripts/ci" in checkout["with"]["sparse-checkout"], name



def test_scheduled_sleep_passes_the_newest_release_digest_and_commit():
    """apply-sleep's state reconcile binds Terraform to an image tagged with the
    reviewed commit and refuses to run without a digest, so the digest-less
    scheduled sleep stopped staging but left Terraform awake (runs 43351450578
    and 43543499827). The sleep now passes the same release a wake would use."""
    doc = _workflow_yaml(BUSINESS_HOURS)
    steps = {step.get("name"): step for job in doc["jobs"].values() for step in job["steps"]}
    release = steps["Find the newest approved release built from staging"]
    assert release["if"] == "steps.choose.outputs.transition != 'skip'"
    assert "jq -r '.artifacts.backend_image.digest // empty' release/release.json" in release["run"]
    assert 'echo "backend_digest=${digest}"' in release["run"]
    sleep = steps["Sleep through the reviewed lifecycle"]
    assert sleep["env"]["BACKEND_DIGEST"] == "${{ steps.release.outputs.backend_digest }}"
    assert sleep["env"]["RELEASE_SHA"] == "${{ steps.release.outputs.release_sha }}"
    assert '-f backend_image_digest="$BACKEND_DIGEST" -f intended_release_sha="$RELEASE_SHA"' in sleep["run"]
    assert '"${release_args[@]}"' in sleep["run"]


@pytest.mark.parametrize("transition, expected_exit", [("sleep", 0), ("wake", 1)])
def test_a_missing_release_never_blocks_the_sleep(tmp_path, transition, expected_exit):
    """Sleep is a cost control: without a release it still dispatches (the
    lifecycle stops staging first); a wake without a release must stop."""
    import os
    import subprocess

    doc = _workflow_yaml(BUSINESS_HOURS)
    run = next(step["run"] for job in doc["jobs"].values() for step in job["steps"]
               if step.get("name") == "Find the newest approved release built from staging")
    fake_gh = tmp_path / "gh"
    fake_gh.write_text("#!/bin/sh\nexit 0\n")  # no runs, no artifacts
    fake_gh.chmod(0o755)
    out = tmp_path / "out"
    result = subprocess.run(
        ["bash", "-c", run], capture_output=True, text=True, cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "TRANSITION": transition,
             "REPO": "o/r", "GITHUB_OUTPUT": str(out)},
    )
    assert result.returncode == expected_exit, result.stdout + result.stderr
    assert "no successful staging delivery run" in result.stdout
    assert not out.exists() or "backend_digest" not in out.read_text()


_RELEASE_SHA = "a" * 40
_GH_STUBS = {
    # The run listing itself fails.
    "listing_error": "#!/bin/sh\nexit 1\n",
    # A release exists but its artifact has no checksum file.
    "missing_checksum": f"""#!/bin/sh
case "$*" in
  *workflows/deploy.yml/runs*) echo "101 {_RELEASE_SHA}" ;;
  *runs/101/artifacts*) echo 7 ;;
  "run download"*) mkdir -p release; echo '{{}}' > release/release.json ;;
esac
""",
    # A release exists but release.json is not JSON.
    "malformed_release": f"""#!/bin/sh
case "$*" in
  *workflows/deploy.yml/runs*) echo "101 {_RELEASE_SHA}" ;;
  *runs/101/artifacts*) echo 7 ;;
  "run download"*) mkdir -p release; echo 'sha256:{"b" * 64}' > release/release.json.sha256; echo '{{not json' > release/release.json ;;
esac
""",
}


@pytest.mark.parametrize("case", sorted(_GH_STUBS))
@pytest.mark.parametrize("transition, expected_exit", [("sleep", 0), ("wake", 1)])
def test_release_lookup_errors_fall_back_for_sleep_and_stop_a_wake(tmp_path, case, transition, expected_exit):
    """Codex review on #872: an unguarded listing, a missing checksum file or
    malformed release JSON failed the lookup step before the fallback, which
    skipped the sleep dispatch entirely."""
    import os
    import subprocess

    doc = _workflow_yaml(BUSINESS_HOURS)
    run = next(step["run"] for job in doc["jobs"].values() for step in job["steps"]
               if step.get("name") == "Find the newest approved release built from staging")
    fake_gh = tmp_path / "gh"
    fake_gh.write_text(_GH_STUBS[case])
    fake_gh.chmod(0o755)
    out = tmp_path / "out"
    result = subprocess.run(
        ["bash", "-c", run], capture_output=True, text=True, cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "TRANSITION": transition,
             "REPO": "o/r", "GITHUB_OUTPUT": str(out)},
    )
    assert result.returncode == expected_exit, result.stdout + result.stderr
    assert not out.exists() or "backend_digest" not in out.read_text()


@pytest.mark.parametrize("written", ["c" * 64, "sha256:" + "c" * 64])
def test_release_lookup_accepts_the_checksum_format_delivery_writes(tmp_path, written):
    """release_manifest.py --write-checksum writes bare hex, but the lookup
    required a sha256: prefix, so every real release was rejected: the scheduled
    wake could not start and the scheduled sleep could not reconcile (business
    hours run 43556251961)."""
    import os
    import subprocess

    digest = "sha256:" + "d" * 64
    stub = f"""#!/bin/sh
case "$*" in
  *workflows/deploy.yml/runs*) echo "101 {_RELEASE_SHA}" ;;
  *runs/101/artifacts*) echo 7 ;;
  "run download"*) mkdir -p release; printf '%s\\n' '{written}' > release/release.json.sha256
                   echo '{{"artifacts":{{"backend_image":{{"digest":"{digest}"}}}}}}' > release/release.json ;;
esac
"""
    doc = _workflow_yaml(BUSINESS_HOURS)
    run = next(step["run"] for job in doc["jobs"].values() for step in job["steps"]
               if step.get("name") == "Find the newest approved release built from staging")
    (tmp_path / "gh").write_text(stub)
    (tmp_path / "gh").chmod(0o755)
    out = tmp_path / "out"
    for transition in ("wake", "sleep"):
        out.unlink(missing_ok=True)
        result = subprocess.run(
            ["bash", "-c", run], capture_output=True, text=True, cwd=tmp_path,
            env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "TRANSITION": transition,
                 "REPO": "o/r", "GITHUB_OUTPUT": str(out)},
        )
        assert result.returncode == 0, result.stdout + result.stderr
        outputs = dict(line.split("=", 1) for line in out.read_text().splitlines())
        assert outputs["checksum"] == "sha256:" + "c" * 64
        assert outputs["backend_digest"] == digest
        assert outputs["release_sha"] == _RELEASE_SHA

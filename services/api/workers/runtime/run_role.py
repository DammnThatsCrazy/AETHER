"""Aether Runtime — role entrypoint (PR 4 / FT-4).

    python -m workers.runtime.run_role <role>

Boots exactly one runtime role:

- ``api``  → the FastAPI HTTP server (``uvicorn main:app``). With
  ``WORKER_ROLES_ENABLED`` on, the API lifespan starts no supervised workers or
  stream consumers (see ``main.py``); this process is the pure request server.
- a worker role (``stream-worker``, ``outbox-relay``, ``materializer``,
  ``maintenance``, …) → the supervised :class:`WorkerSupervisor` filtered to the
  :class:`WorkerSpec` subset that role owns (see
  ``services/api/workers/runtime/roles.py::ROLE_TO_SPEC_NAMES``).
- an execution group (``lean-worker``) → every logical worker role packed into
  one process. Consolidation is a *packing* decision only: each hosted role
  keeps its own queue, consumer group, DLQ, retry policy, backpressure budget,
  metrics label and independent crash/restart behaviour. Nothing runs serially.
- ``all`` → every supervised worker in one process (the single-process default;
  identical worker set to the historical lifespan).

The role is validated, exported as ``AETHER_ROLE`` for the process, and booted.
Heavy imports (uvicorn, the resource registry) are performed lazily inside the
dispatch functions so this module imports cleanly with no side effects.

Consumer-attached roles get one ``EventConsumer`` per distinct
``(role, group_id)`` via ``services/api/workers/runtime/consumer_runner.py``, and each
receive loop is registered with the same :class:`WorkerSupervisor` as the loop
workers so it inherits crash → metric → backoff-restart isolation.

Every worker process also serves a small HTTP health surface (see
:class:`_WorkerHealthServer`), which is what lets an ECS worker task definition
carry a real ``healthCheck`` instead of none at all. Liveness and readiness are
deliberately separate endpoints: a container health check must not kill a task
because one non-critical role degraded, and a rollout gate must not pass because
a doomed task is still able to accept a TCP connection.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import dataclasses
import json
import os
import signal
import sys

from workers.runtime.roles import ALL_ROLES, is_valid_role, roles_in

# Signals an orchestrator uses to ask for a graceful stop. ECS sends SIGTERM and
# then SIGKILL after ``stopTimeout``; SIGINT is the interactive equivalent.
_SHUTDOWN_SIGNALS = (signal.SIGTERM, signal.SIGINT)

# How often the health watch re-reads per-role supervisor state while the
# process is otherwise idle waiting for a shutdown signal.
_HEALTH_WATCH_INTERVAL_S = 30.0

# Health surface configuration. Enabled by default: a worker task with no health
# endpoint is a task ECS cannot check, which is the state this exists to end.
_HEALTH_ENABLED_ENV = "AETHER_WORKER_HEALTH_ENABLED"
_HEALTH_HOST_ENV = "AETHER_WORKER_HEALTH_HOST"
_HEALTH_PORT_ENV = "AETHER_WORKER_HEALTH_PORT"
_DEFAULT_HEALTH_HOST = "0.0.0.0"
_DEFAULT_HEALTH_PORT = 8080

# Bounds on a single health request. The endpoint is reachable from anything
# that can route to the task, so it never reads unboundedly.
_HEALTH_READ_TIMEOUT_S = 5.0
_HEALTH_MAX_HEADERS = 64

_HTTP_REASON = {200: "OK", 404: "Not Found", 405: "Method Not Allowed", 503: "Service Unavailable"}

# Liveness paths: "this process is up". Never reflect degraded roles — a
# container health check wired to a degraded signal kills the task, ECS replaces
# it with one that comes up equally degraded, and the deployment never settles.
_LIVENESS_PATHS = ("/healthz", "/livez")
#: This process's own metrics: a worker's gauges exist nowhere else.
_METRICS_PATH = "/metrics"
# Readiness paths: "every release-critical role this process hosts is working".
_READINESS_PATHS = ("/ready", "/readyz", "/v1/ready")


def _health_enabled() -> bool:
    return os.environ.get(_HEALTH_ENABLED_ENV, "true").strip().lower() not in (
        "0", "false", "no", "off",
    )


class _WorkerHealthServer:
    """Minimal HTTP surface exposing this worker process's health.

    Hand-rolled on ``asyncio.start_server`` rather than mounted on uvicorn: the
    ASGI server installs its own SIGTERM/SIGINT handlers, which would displace
    the ones :func:`_install_shutdown_signals` relies on to reach the drain path.
    Two endpoints and no request body is not worth losing graceful shutdown over.

    Readiness delegates to :func:`evaluate_worker_readiness`, the same evaluator
    the gateway probe uses, so a role can never read healthy here and unhealthy
    there.
    """

    def __init__(self, supervisor, role: str, host: str, port: int) -> None:
        self._supervisor = supervisor
        self._role = role
        self._host = host
        self._port = port
        # Every logical role this process hosts. Unlike the API lifespan, this
        # process registers a supervised worker for each of them (loop specs and
        # consumer receive loops alike), so a hosted role missing from the
        # supervisor is a real fault and must read as unknown, not as absent.
        self._expected_roles = roles_in(role) or frozenset({role})
        self._server = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, self._host, self._port)
        print(
            f"[run_role] health surface role={self._role} "
            f"bind={self._host}:{self._port} "
            f"liveness={','.join(_LIVENESS_PATHS)} "
            f"readiness={','.join(_READINESS_PATHS)}",
            flush=True,
        )

    async def stop(self) -> None:
        if self._server is None:
            return
        self._server.close()
        with contextlib.suppress(Exception):
            await self._server.wait_closed()
        self._server = None

    def _readiness(self) -> tuple[int, dict]:
        from workers.runtime.supervisor import evaluate_worker_readiness

        health = evaluate_worker_readiness(self._supervisor, self._expected_roles)
        payload = {
            "ready": health["ready"],
            "booted_as": self._role,
            "roles": health["roles"],
            "capabilities": health["capabilities"],
            "critical_failures": health["critical_failures"],
            "degraded_roles": health["degraded_roles"],
        }
        return (200 if health["ready"] else 503), payload

    def _route(self, method: str, path: str) -> tuple[int, dict]:
        if method != "GET":
            return 405, {"error": "method not allowed"}
        if path in _LIVENESS_PATHS:
            return 200, {
                "status": "alive",
                "booted_as": self._role,
                "lease_owner": self._supervisor.lease_owner,
            }
        if path in _READINESS_PATHS:
            return self._readiness()
        if path == _METRICS_PATH:  # the body is Prometheus text, written by _handle
            return 200, {}
        return 404, {"error": "not found"}

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request_line = await asyncio.wait_for(
                reader.readline(), _HEALTH_READ_TIMEOUT_S
            )
            if not request_line:
                return
            parts = request_line.decode("latin-1", "replace").split()
            method = parts[0] if parts else ""
            target = parts[1] if len(parts) > 1 else "/"
            # Consume the request headers so the peer is not reset before it has
            # read the response.
            for _ in range(_HEALTH_MAX_HEADERS):
                line = await asyncio.wait_for(reader.readline(), _HEALTH_READ_TIMEOUT_S)
                if line in (b"\r\n", b"\n", b""):
                    break
            status, payload = self._route(method, target.split("?", 1)[0])
            kind = "application/json"
            if status == 200 and target.split("?", 1)[0] == _METRICS_PATH:
                from shared.logger.logger import metrics

                kind, body = "text/plain; charset=utf-8", metrics.prometheus_export()
            else:
                body = json.dumps(payload).encode("utf-8")
            head = (
                f"HTTP/1.1 {status} {_HTTP_REASON.get(status, 'OK')}\r\n"
                f"Content-Type: {kind}\r\n"
                f"Content-Length: {len(body)}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("latin-1")
            writer.write(head + body)
            await writer.drain()
        except (asyncio.TimeoutError, ConnectionResetError, BrokenPipeError):
            # A probe that hung up or stalled tells us nothing about worker
            # health; the next poll decides.
            pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover — defensive
            print(
                f"[run_role] health request failed role={self._role} "
                f"error={type(exc).__name__}: {exc}",
                flush=True,
            )
        finally:
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()


async def _start_health_surface(supervisor, role: str):
    """Bind the health surface, or return None when it is switched off.

    A bind failure is fatal. A worker task whose health endpoint never came up
    is a task the orchestrator cannot distinguish from a healthy one, and
    continuing would reintroduce exactly the blind spot this surface removes.
    """
    if not _health_enabled():
        print(
            f"[run_role] health surface disabled role={role} "
            f"({_HEALTH_ENABLED_ENV} is off) — this task exposes no health endpoint",
            flush=True,
        )
        return None
    host = os.environ.get(_HEALTH_HOST_ENV) or _DEFAULT_HEALTH_HOST
    port = int(os.environ.get(_HEALTH_PORT_ENV) or _DEFAULT_HEALTH_PORT)
    server = _WorkerHealthServer(supervisor, role, host, port)
    await server.start()
    return server


def _run_api() -> int:
    """Boot the FastAPI HTTP server (mirrors main.py's __main__ block)."""
    import uvicorn

    from config.settings import settings

    uvicorn.run(
        "main:app",
        host=os.environ.get("AETHER_API_HOST", "0.0.0.0"),
        port=int(os.environ.get("AETHER_API_PORT", "8000")),
        reload=settings.debug,
        log_level=settings.log_level.lower(),
    )
    return 0


def _stamp_owning_roles(specs: list, booted_as: str) -> list:
    """Return ``specs`` with each entry labelled with its owning logical role.

    ``build_worker_specs`` is role-agnostic, and under an execution group the
    process token (``lean-worker``) is *not* the owning role. Stamping the real
    owner here is what keeps a consolidated process per-role observable: the
    supervisor then carries it into every state entry, crash log and metric.
    Specs no role claims fall back to the booted token rather than being
    silently attributed to a role that does not own them.
    """
    from workers.runtime.roles import owning_role

    return [
        dataclasses.replace(spec, role=owning_role(spec.name) or booted_as)
        for spec in specs
    ]


def _log_role_topology(role: str, specs: list, runners: list) -> None:
    """Print the per-role startup banner and emit per-spec registration metrics.

    A consolidated process must be able to answer "is measurement-worker
    running?" from its own logs, so the banner is grouped by owning role rather
    than printed as one flat list.
    """
    from shared.logger.logger import metrics

    from workers.runtime.roles import roles_in

    by_role: dict[str, dict[str, list[str]]] = {
        member: {"workers": [], "consumers": []} for member in sorted(roles_in(role))
    }
    for spec in specs:
        entry = by_role.setdefault(spec.role or role, {"workers": [], "consumers": []})
        entry["workers"].append(spec.name)
        metrics.increment(
            "runtime_worker_registered",
            labels={"role": spec.role or role, "worker": spec.name, "booted_as": role},
        )
    for runner in runners:
        entry = by_role.setdefault(runner.role, {"workers": [], "consumers": []})
        entry["consumers"].append(f"{runner.group_id}[{','.join(runner.spec_names)}]")
        metrics.increment(
            "runtime_consumer_registered",
            labels={"role": runner.role, "group": runner.group_id, "booted_as": role},
        )

    consolidated = len(by_role) > 1
    print(
        f"[run_role] booted_as={role} "
        f"{'consolidated' if consolidated else 'dedicated'} "
        f"roles={len(by_role)} workers={len(specs)} consumer_pipelines={len(runners)}",
        flush=True,
    )
    for member in sorted(by_role):
        entry = by_role[member]
        print(
            f"[run_role]   role={member} "
            f"workers={', '.join(sorted(entry['workers'])) or '(none)'} "
            f"consumers={', '.join(sorted(entry['consumers'])) or '(none)'}",
            flush=True,
        )
    for runner in runners:
        status = runner.status()
        print(
            f"[run_role]   consumer role={status['role']} group={status['group_id']} "
            f"mode={status['mode']} queue={status['queue_url'] or '(none)'} "
            f"max_concurrent={status['max_concurrent']} "
            f"drain_timeout_s={runner.drain_timeout_s}",
            flush=True,
        )


def _install_shutdown_signals(stop: asyncio.Event, role: str):
    """Make SIGTERM/SIGINT set ``stop``. Returns a callable that uninstalls them.

    Without this the whole drain path is unreachable in the real deployment, and
    every guarantee built on top of it is decorative:

    - ECS sends SIGTERM and then SIGKILL after ``stopTimeout``. With no handler
      installed, a process with the default disposition dies immediately — the
      ``finally`` that calls :func:`_shutdown` never runs, so
      ``drain_consumer_runners`` and every ``drain_timeout_s`` are dead code.
    - **At PID 1 it is worse.** The kernel refuses to deliver a signal to PID 1
      unless that process has installed a handler for it, so an unhandled
      SIGTERM is not merely fatal, it is *ignored* — the container then sits
      untouched until the SIGKILL, and the drain never happens either way. A
      container started without an init shim runs the entrypoint as PID 1, which
      is the normal ECS/Fargate case.

    Installing a handler fixes both: ``loop.add_signal_handler`` registers a real
    C-level handler (via ``signal.set_wakeup_fd``), which is exactly what makes
    the signal deliverable to PID 1, and routes it onto the event loop so the
    coroutine waiting on ``stop`` resumes and runs its ``finally``.

    Uninstalling on the way out matters too: handlers are process-global, so a
    second ``asyncio.run`` in the same process (tests, and any future embedding)
    would otherwise be left holding callbacks bound to a closed loop.
    """
    loop = asyncio.get_running_loop()

    def _request_stop(signame: str) -> None:
        if stop.is_set():
            # A second signal while the drain is already running. Say so rather
            # than appearing to ignore it; the orchestrator's SIGKILL is the
            # real escalation path and it is already counting down.
            print(
                f"[run_role] role={role} {signame} received again — shutdown "
                "already in progress",
                flush=True,
            )
            return
        print(f"[run_role] role={role} {signame} received — draining", flush=True)
        stop.set()

    installed: list = []
    for sig in _SHUTDOWN_SIGNALS:
        try:
            loop.add_signal_handler(sig, _request_stop, sig.name)
        except NotImplementedError:
            # Windows / non-Unix event loops. Fall back to the plain C handler;
            # ``Event.set`` is not thread-safe against the loop, so hop back
            # onto it. Never left as "no handler at all".
            def _threaded(signum, _frame, _sig=sig):
                loop.call_soon_threadsafe(_request_stop, _sig.name)

            previous = signal.signal(sig, _threaded)
            installed.append((sig, previous))
            continue
        installed.append((sig, None))

    def _uninstall() -> None:
        for sig, previous in installed:
            if previous is None:
                with contextlib.suppress(NotImplementedError, RuntimeError):
                    loop.remove_signal_handler(sig)
            else:
                with contextlib.suppress(ValueError, OSError):
                    signal.signal(sig, previous)

    return _uninstall


async def _watch_role_health(supervisor, role: str, interval_s: float) -> None:
    """Log and count any logical role whose workers have permanently failed.

    ``status_by_role()`` was otherwise read in exactly one place — inside
    ``_shutdown`` — so a role that exhausted its restart budget stayed invisible
    for the entire remaining life of the task: a process doing seven-eighths of
    its job reported as fully healthy indefinitely.

    This is the log/metric half of that signal; :class:`_WorkerHealthServer`
    serves the same state to the orchestrator over HTTP. Both are wanted: the
    endpoint answers only when polled, while this emits a counter and a one-shot
    log line the moment a role degrades, which is what an alert can fire on.
    """
    from shared.logger.logger import metrics

    reported: set[str] = set()
    while True:
        await asyncio.sleep(interval_s)
        for member, health in sorted(supervisor.status_by_role().items()):
            if health["healthy"]:
                reported.discard(member)
                continue
            metrics.increment(
                "runtime_role_unhealthy",
                labels={"role": member, "booted_as": role},
            )
            if member not in reported:
                reported.add(member)
                print(
                    f"[run_role] role={member} UNHEALTHY (restarts exhausted) "
                    f"failed={', '.join(health['failed'])} — this process is "
                    f"booted_as={role} and is no longer doing this role's work",
                    flush=True,
                )


async def _shutdown(role: str, registry, supervisor, runners: list) -> None:
    """Drain consumers, stop supervised workers, then close shared resources.

    Ordering is the pre-existing one and is deliberate:

    1. **Drain every consumer runner** — stop acquisition and let in-flight
       handlers finish, each against its own group's ``drain_timeout_s``. Every
       role is drained (concurrently) before anything is cancelled, so a slow
       role cannot cause a faster one to be killed mid-handler.
    2. **Stop the supervisor** — cancels the now-idle receive loops and the
       loop workers.
    3. **Close the registry** — producer/cache/graph/pool, last, because
       draining handlers still need them.
    """
    from workers.runtime.consumer_runner import drain_consumer_runners

    reports: list = []
    try:
        reports = await drain_consumer_runners(runners)
    except Exception as exc:  # pragma: no cover — defensive
        print(f"[run_role] role={role} consumer drain error: {exc}", flush=True)
    for report in reports:
        print(
            f"[run_role] drain role={report['role']} group={report['group_id']} "
            f"drained={report['drained']} "
            f"in_flight_remaining={report['in_flight_remaining']}",
            flush=True,
        )

    await supervisor.stop_all()

    # Per-role exit health: a role whose worker exhausted its restarts must not
    # disappear into an otherwise clean shutdown.
    for member, health in sorted(supervisor.status_by_role().items()):
        if not health["healthy"]:
            print(
                f"[run_role] role={member} UNHEALTHY at shutdown "
                f"failed={', '.join(health['failed'])}",
                flush=True,
            )

    await registry.shutdown()


async def _run_workers(role: str) -> int:
    """Boot the supervised worker subset owned by ``role`` and run forever."""
    from config.settings import settings
    from dependencies.providers import get_registry
    from connectors.provider_runtime.outbox_guard import validate_provider_outbox_delivery
    from shared.logger.logger import get_logger
    from workers.runtime import (
        WorkerSupervisor,
        build_worker_specs,
        consumer_specs_for_role,
        specs_for_role,
    )
    from workers.runtime.consumer_runner import (
        build_consumer_runners,
        start_consumer_runners,
    )

    # Split materializer/consumer processes must honor the same provider
    # ingress/outbox coherence check as the API lifespan before starting work.
    validate_provider_outbox_delivery(settings, logger=get_logger("aether.runtime.run_role"))

    registry = get_registry()
    await registry.startup()

    # Durable job handlers are a per-process registry. The API lifespan
    # registers them for its own process only; a worker process that hosts the
    # job_worker (the maintenance role, e.g. inside lean-worker) must register
    # them too, or every claimed job fails as an unknown job_type.
    from workers.jobs.bootstrap import register_durable_job_handlers

    register_durable_job_handlers(settings)

    all_specs = build_worker_specs(registry=registry, settings=settings)
    specs = _stamp_owning_roles(specs_for_role(role, all_specs), role)
    consumer_specs = consumer_specs_for_role(role, settings)

    # One EventConsumer per distinct (role, group_id): each binds its own queue,
    # pins its own consumer group, and enforces its own backpressure. A single
    # shared consumer cannot express that — see consumer_runner.py.
    runners = build_consumer_runners(registry, consumer_specs)

    supervisor = WorkerSupervisor()
    # Bound before the workers start so the endpoint answers throughout boot:
    # liveness is true from this point, readiness stays 503 until every hosted
    # role is actually supervised and beating.
    health = await _start_health_surface(supervisor, role)
    try:
        await start_consumer_runners(runners)

        for spec in specs:
            supervisor.register(spec)
        # Consumer receive loops are supervised alongside the loop workers, so
        # one logical role's crash is counted, logged with its role label, and
        # restarted with backoff without touching the other roles' tasks.
        # ``telemetry`` hands the supervisor the runner's own counters, which is
        # what turns "the receive loop task is alive" into "this pipeline has
        # acknowledged work recently and holds N dead letters".
        for runner in runners:
            supervisor.register(
                dataclasses.replace(runner.worker_spec(), telemetry=runner.status)
            )
        await supervisor.start_all()
    except Exception:
        # Boot failed after the registry came up (a required consumer could not
        # bind, or a required worker failed its first start under the
        # supervisor's fail-closed policy). Release what we did acquire, then
        # let the failure propagate — never come up half-started.
        if health is not None:
            await health.stop()
        await _shutdown(role, registry, supervisor, runners)
        raise

    _log_role_topology(role, specs, runners)

    # Run until the orchestrator asks us to stop. The signal handlers are what
    # make this wait terminable at all — see _install_shutdown_signals for why a
    # bare Event.wait() left the entire drain path unreachable in ECS.
    stop = asyncio.Event()
    uninstall_signals = _install_shutdown_signals(stop, role)
    health_watch = asyncio.create_task(
        _watch_role_health(supervisor, role, _HEALTH_WATCH_INTERVAL_S),
        name=f"aether-health-watch:{role}",
    )
    try:
        await stop.wait()
    finally:
        uninstall_signals()
        health_watch.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await health_watch
        # Stop answering probes before draining: a task that is on its way down
        # must not keep reporting itself ready while it sheds its consumers.
        if health is not None:
            await health.stop()
        await _shutdown(role, registry, supervisor, runners)
    return 0


def run(role: str) -> int:
    """Validate ``role``, export it, and dispatch to the matching boot path.

    Returns a process exit code. Raises ``SystemExit`` via the CLI wrapper on an
    invalid role; ``run`` itself returns non-zero so it stays unit-testable.
    """
    if not is_valid_role(role):
        print(
            f"[run_role] invalid role {role!r}. Valid roles: "
            f"{', '.join(sorted(ALL_ROLES))}",
            file=sys.stderr,
            flush=True,
        )
        return 2

    os.environ["AETHER_ROLE"] = role

    if role == "api":
        return _run_api()
    return asyncio.run(_run_workers(role))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m workers.runtime.run_role",
        description="Boot a single Aether runtime role.",
    )
    parser.add_argument(
        "role",
        nargs="?",
        default=None,
        choices=sorted(ALL_ROLES),
        help=(
            "Which runtime role to boot (api | all | a worker role). "
            "When omitted, falls back to the AETHER_ROLE environment variable."
        ),
    )
    args = parser.parse_args(argv)
    # Explicit positional wins; AETHER_ROLE is the deployment-env fallback so
    # task/compose definitions that only export the variable still boot the
    # role they declare. run() re-validates either source.
    role = args.role or os.environ.get("AETHER_ROLE", "")
    if not role:
        parser.error("role argument required (or set AETHER_ROLE)")
    return run(role)


if __name__ == "__main__":  # pragma: no cover — process entrypoint
    raise SystemExit(main())

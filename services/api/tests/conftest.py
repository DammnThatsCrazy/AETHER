"""Pytest support for backend test suites.

The root project declares ``pytest-asyncio`` as a development dependency, but
some CI/local environments run the backend tests with only the lightweight test
runtime installed.  These suites use plain ``async def`` tests marked with
``@pytest.mark.asyncio``; without an async plugin pytest reports them as
unsupported before executing the actual assertions.

This fallback intentionally handles only the backend's asyncio-marked coroutine
tests.  If pytest-asyncio is installed, that plugin remains the owner and this
hook does nothing.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import sys
from collections.abc import Mapping
from typing import Any

import pytest

# Credentials are stored via the provider-neutral credential platform. Under the
# test suite default to the non-durable in-memory backend so no DB/encryption
# key is required. An explicit env var still wins.
os.environ.setdefault("AETHER_CREDENTIAL_BACKEND", "in_memory")


# Make backend packages importable even when a sub-suite is executed directly.
BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPO_ROOT = os.path.abspath(os.path.join(BACKEND_ROOT, "..", ".."))
for path in (BACKEND_ROOT, REPO_ROOT):
    if path not in sys.path:
        sys.path.insert(0, path)


def _has_pytest_asyncio(pytestconfig: pytest.Config) -> bool:
    """Return true when pytest-asyncio is installed and registered."""

    return pytestconfig.pluginmanager.hasplugin("asyncio")


def _call_args_for_test(pyfuncitem: pytest.Function) -> Mapping[str, Any]:
    """Select only fixture arguments accepted by the test function."""

    argnames = pyfuncitem._fixtureinfo.argnames  # noqa: SLF001 - pytest hook API
    return {name: pyfuncitem.funcargs[name] for name in argnames}


def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> bool | None:
    """Run asyncio-marked coroutine tests when pytest-asyncio is unavailable."""

    if _has_pytest_asyncio(pyfuncitem.config):
        return None

    test_fn = pyfuncitem.obj
    if not inspect.iscoroutinefunction(test_fn):
        return None

    if pyfuncitem.get_closest_marker("asyncio") is None:
        return None

    asyncio.run(test_fn(**_call_args_for_test(pyfuncitem)))
    return True


@pytest.fixture(autouse=True)
def _restore_config_settings_module():
    """Put ``config.settings`` back after any test that reloads it.

    ``importlib.reload`` rebinds the module's ``settings`` singleton and config
    classes, while every other module keeps the objects it already imported. Left
    as is, later tests see two different ``settings`` objects and fail depending
    on test order. Restoring the original module attributes after each test keeps
    reload-style tests from leaking into the rest of the suite.
    """
    module = sys.modules.get("config.settings")
    if module is None:
        yield
        return
    original = dict(vars(module))
    yield
    module = sys.modules.get("config.settings", module)
    for name in [n for n in vars(module) if n not in original]:
        delattr(module, name)
    for name, value in original.items():
        setattr(module, name, value)


@pytest.fixture(autouse=True)
def _isolate_tenant_fence_resolver():
    """Give the shared tenant fence resolver a fresh store for each test.

    ``governance.policy.fences.fence_resolver`` is a process singleton. Its
    repository keeps the first database pool it sees and the resolver caches
    each tenant's fence raises. A test that patches ``repositories.repos.get_pool``
    with a fake pool would otherwise leak that pool, or a raise, into later tests.
    """
    module = sys.modules.get("governance.policy.fences")
    if module is None:
        yield
        return
    resolver = module.fence_resolver
    original_repo = resolver._repo
    resolver._repo = module.TenantFenceOverrideRepository()
    resolver.clear_cache()
    yield
    resolver._repo = original_repo
    resolver.clear_cache()

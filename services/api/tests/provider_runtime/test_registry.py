"""Tests for the provider registry — honest registration, collisions, loading.

Team C seam: ``connectors.provider_runtime.registry``.
"""

from __future__ import annotations

import pytest

from shared.integration_contracts.plugin import PluginValidationError
from shared.integration_contracts.streams import StreamDescriptor
from shared.privacy.classification import DataClassification

from connectors.provider_runtime.errors import ProviderNotInstalled
from connectors.provider_runtime.legacy import LegacyConnectorPlugin
from connectors.provider_runtime.registry import (
    ProviderRegistry,
    provider_registry,
    registry,
)
from connectors.providers.shopify.plugin import ShopifyOrdersPlugin


@pytest.fixture(autouse=True)
def _isolated_registry():
    """Each test gets a fresh registry with the legacy install disabled where
    the test wants to control registration itself."""
    r = ProviderRegistry(auto_install_legacy=False)
    yield r


def test_register_get_list_manifests_sources(_isolated_registry) -> None:
    r = _isolated_registry
    key = r.register(ShopifyOrdersPlugin(), source="test")
    assert key == "shopify.admin.orders_read"
    assert r.get(key) is not None
    assert key in r
    assert r.require(key) is r.get(key)
    assert r.list() == [r.get(key)]
    assert key in r.manifests()
    assert r.sources() == {key: "test"}
    assert len(r) == 1


def test_require_missing_raises(_isolated_registry) -> None:
    with pytest.raises(ProviderNotInstalled):
        _isolated_registry.require("ghost.product.cap")


def test_registry_exposes_registration_time_stream_declarations(_isolated_registry) -> None:
    descriptor = StreamDescriptor(
        stream_id="orders",
        object_kind="order",
        domain_pack="commerce",
        acquisition_modes=("pull", "webhook"),
        output_contract="bronze.provider_events",
        source_authority_class="commerce_order",
        data_classification=DataClassification.SENSITIVE_PII,
        cursor_scheme="updated_at_and_id",
        webhook_topics=("orders/create",),
        initial_backfill=True,
        incremental=True,
    )

    class DeclaredShopify(ShopifyOrdersPlugin):
        def manifest(self):
            return super().manifest().model_copy(update={"streams": [descriptor]})

    registry = _isolated_registry
    key = registry.register(DeclaredShopify())
    assert registry.streams_for(key) == (descriptor,)
    assert isinstance(registry.streams_for(key), tuple)
    with pytest.raises(ProviderNotInstalled):
        registry.streams_for("ghost.product.cap")


def test_shopify_plugin_declares_mode_scoped_streams(_isolated_registry) -> None:
    key = _isolated_registry.register(ShopifyOrdersPlugin())
    streams = _isolated_registry.streams_for(key)
    assert {stream.stream_id for stream in streams} == {
        "orders_rest",
        "orders_rest_webhook",
        "orders",
        "orders_app",
        "orders_webhook",
    }


def test_register_dishonest_plugin_raises(_isolated_registry) -> None:
    r = _isolated_registry

    class Dishonest(ShopifyOrdersPlugin):
        def webhook(self):
            return None  # manifest claims webhooks.supported

    with pytest.raises(PluginValidationError) as excinfo:
        r.register(Dishonest(), source="bad")
    assert excinfo.value.violations


def test_register_duplicate_key_different_object_raises(_isolated_registry) -> None:
    r = _isolated_registry
    r.register(ShopifyOrdersPlugin(), source="a")
    with pytest.raises(PluginValidationError) as excinfo:
        r.register(ShopifyOrdersPlugin(), source="b")
    assert any("duplicate" in v for v in excinfo.value.violations)


def test_register_same_object_is_idempotent(_isolated_registry) -> None:
    r = _isolated_registry
    plugin = ShopifyOrdersPlugin()
    first = r.register(plugin, source="a")
    second = r.register(plugin, source="b")
    assert first == second
    assert len(r) == 1
    assert r.sources()[first] == "a"  # first registration's source is kept


def test_catalog_byte_identical_collision_is_allowed(_isolated_registry) -> None:
    """A legacy plugin re-derives the catalog manifest byte-for-byte -> allowed."""
    from connectors.integrations.connectors.registry import CONNECTORS

    r = _isolated_registry
    key = r.register(LegacyConnectorPlugin(CONNECTORS["klaviyo"]), source="legacy")
    assert key == "klaviyo.ingestion.connector"


def test_catalog_conflicting_collision_raises(_isolated_registry) -> None:
    """Same identity as a catalog manifest but a different manifest -> rejected."""
    from connectors.integrations.connectors.registry import CONNECTORS

    r = _isolated_registry

    class ConflictingKlaviyo(LegacyConnectorPlugin):
        def manifest(self):
            return super().manifest().model_copy(update={"display_name": "Not Klaviyo"})

    with pytest.raises(PluginValidationError) as excinfo:
        r.register(ConflictingKlaviyo(CONNECTORS["klaviyo"]), source="conflict")
    assert any("catalog" in v for v in excinfo.value.violations)


def test_discover_entry_points_disabled_by_default() -> None:
    assert ProviderRegistry().discover_entry_points() == []


def test_load_all_installs_local_and_legacy() -> None:
    from connectors.integrations.connectors.registry import CONNECTORS
    from connectors.provider_runtime.plugin import LOCAL_PLUGIN_MODULES

    import importlib

    r = ProviderRegistry()  # auto_install_legacy=True by default
    n = r.load_all()
    # Every plugin each local module declares (a module may ship several
    # capabilities, e.g. Shopify orders + products) + every connector in the
    # live registry — asserted against the real lists, never a hardcoded number.
    local = 0
    for name in LOCAL_PLUGIN_MODULES:
        module = importlib.import_module(name)
        declared = [v for k, v in vars(module).items() if k.endswith("_PLUGINS") and isinstance(v, list)]
        local += len(declared[0]) if declared else 1
    assert n == local + len(CONNECTORS)
    assert local > len(LOCAL_PLUGIN_MODULES)
    assert "shopify.admin.orders_read" in r
    assert "klaviyo.ingestion.connector" in r
    assert r.sources()["shopify.admin.orders_read"] == "local"
    assert r.sources()["klaviyo.ingestion.connector"] == "legacy"


def test_load_all_is_idempotent() -> None:
    r = ProviderRegistry()
    first = r.load_all()
    second = r.load_all()
    assert first == second == len(r)


def test_load_all_guards_broken_entry_point_module(monkeypatch) -> None:
    r = ProviderRegistry()
    monkeypatch.setattr(r, "entry_points_enabled", True)
    monkeypatch.setattr(r, "discover_entry_points", lambda: ["totally.bogus.module"])
    # A broken optional plugin module must be logged and skipped — never fatal —
    # and the legacy install still runs.
    n = r.load_all()
    assert "klaviyo.ingestion.connector" in r
    assert n == len(r)


def test_singleton_aliases() -> None:
    assert registry is provider_registry
    assert isinstance(provider_registry, ProviderRegistry)

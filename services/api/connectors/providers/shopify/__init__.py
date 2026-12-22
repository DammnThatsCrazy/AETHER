"""Shopify provider plugin for the Universal Provider Runtime."""

from connectors.providers.shopify.plugin import ShopifyOrdersPlugin, ShopifyProductsPlugin

try:
    from connectors.provider_runtime.plugin import register_provider

    _REGISTRATION_AVAILABLE = True
except ImportError:  # Team C has not landed yet — self-registration degrades to a no-op.
    register_provider = None  # type: ignore[assignment]
    _REGISTRATION_AVAILABLE = False

SHOPIFY_PLUGINS: list[type] = [ShopifyOrdersPlugin, ShopifyProductsPlugin]


def install_shopify_providers(registry) -> None:
    """Registry-friendly install path: register every Shopify plugin once."""
    for cls in SHOPIFY_PLUGINS:
        registry.register(cls(), source="shopify")


# Self-registration at import time (idempotent; the runtime makes
# register_provider idempotent against double-loads from the registry's
# load_all()).
if _REGISTRATION_AVAILABLE:
    try:
        for _cls in SHOPIFY_PLUGINS:
            register_provider(_cls())
    except Exception:  # pragma: no cover - defensive: runtime not yet present
        pass

__all__ = ["SHOPIFY_PLUGINS", "ShopifyOrdersPlugin", "ShopifyProductsPlugin", "install_shopify_providers"]

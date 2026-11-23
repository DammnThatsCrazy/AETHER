"""WooCommerce provider plugin for the Universal Provider Runtime."""

from connectors.providers.woocommerce.plugin import WooCommerceOrdersPlugin, WooCommerceProductsPlugin

try:
    from connectors.provider_runtime.plugin import register_provider

    _REGISTRATION_AVAILABLE = True
except ImportError:  # runtime not present — self-registration degrades to a no-op.
    register_provider = None  # type: ignore[assignment]
    _REGISTRATION_AVAILABLE = False

WOOCOMMERCE_PLUGINS: list[type[WooCommerceOrdersPlugin]] = [WooCommerceOrdersPlugin, WooCommerceProductsPlugin]


def install_woocommerce_providers(registry) -> None:
    """Registry-friendly install path: register every WooCommerce plugin once."""
    for cls in WOOCOMMERCE_PLUGINS:
        registry.register(cls(), source="woocommerce")


# Self-registration at import time (idempotent; the runtime makes
# register_provider idempotent against double-loads from the registry's
# load_all()).
if _REGISTRATION_AVAILABLE:
    try:
        for _cls in WOOCOMMERCE_PLUGINS:
            register_provider(_cls())
    except Exception:  # pragma: no cover - defensive: runtime not yet present
        pass

__all__ = [
    "WOOCOMMERCE_PLUGINS",
    "WooCommerceOrdersPlugin",
    "WooCommerceProductsPlugin",
    "install_woocommerce_providers",
]

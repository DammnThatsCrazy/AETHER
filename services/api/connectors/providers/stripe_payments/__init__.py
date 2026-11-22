"""Stripe provider plugin for the Universal Provider Runtime."""

from connectors.providers.stripe_payments.plugin import StripeChargesPlugin

try:
    from connectors.provider_runtime.plugin import register_provider

    _REGISTRATION_AVAILABLE = True
except ImportError:  # pragma: no cover - runtime not present
    register_provider = None  # type: ignore[assignment]
    _REGISTRATION_AVAILABLE = False

STRIPE_PLUGINS: list[type[StripeChargesPlugin]] = [StripeChargesPlugin]


def install_stripe_providers(registry) -> None:
    for cls in STRIPE_PLUGINS:
        registry.register(cls(), source="stripe")


if _REGISTRATION_AVAILABLE:
    try:
        register_provider(StripeChargesPlugin())
    except Exception:  # pragma: no cover - defensive
        pass

__all__ = ["STRIPE_PLUGINS", "StripeChargesPlugin", "install_stripe_providers"]

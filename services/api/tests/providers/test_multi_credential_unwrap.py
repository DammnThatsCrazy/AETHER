"""Providers read the MultiCredential the platform actually stores.

The credential route stores a multi-field provider secret as a MultiCredential
of named ApiKeyCredential components. Every provider must read its fields from
that shape (not only from flat keys), and must ignore components it does not
own or whose type is unexpected.
"""

from __future__ import annotations

import pytest
from pydantic import SecretStr

from shared.credentials.types import (
    ApiKeyCredential,
    ClientSecretCredential,
    MultiCredential,
    provider_fields,
)
from shared.integration_contracts.acquisition import AcquisitionContext

CASES = {
    "ebay": ("connectors.providers.ebay.auth", ("client_id", "client_secret", "refresh_token")),
    "etsy": ("connectors.providers.etsy.auth", ("shop_id", "client_id", "access_token")),
    "walmart": ("connectors.providers.walmart.auth", ("consumer_id", "private_key")),
}


def _multi(fields: tuple[str, ...]) -> MultiCredential:
    components = {name: ApiKeyCredential(api_key=SecretStr(f"v-{name}")) for name in fields}
    components["unrelated"] = ApiKeyCredential(api_key=SecretStr("ignore-me"))
    return MultiCredential(credentials=components)


@pytest.mark.parametrize("provider", sorted(CASES))
def test_provider_reads_named_components_of_a_stored_multi_credential(provider):
    import importlib

    module_name, fields = CASES[provider]
    module = importlib.import_module(module_name)
    context = AcquisitionContext(
        tenant_id="t", provider_identity=f"{provider}.x.y", credential=_multi(fields)
    )
    read = module._credential_dict(context)
    assert {name: read.get(name) for name in fields} == {name: f"v-{name}" for name in fields}
    assert "unrelated" not in read and "ignore-me" not in read.values()


def test_provider_fields_ignores_components_of_another_type_and_reads_flat_shapes():
    plain = {
        "type": "multi",
        "credentials": {
            "client_id": {"type": "api_key", "api_key": "cid"},
            "client_secret": {"type": "client_secret", "client_id": "x", "client_secret": "y"},
        },
    }
    assert provider_fields(plain, ("client_id", "client_secret")) == {"client_id": "cid"}
    flat = {"type": "client_secret", "client_id": "a", "client_secret": "b"}
    assert provider_fields(flat, ("client_id", "client_secret")) == {
        "client_id": "a",
        "client_secret": "b",
    }
    assert provider_fields({"type": "multi", "credentials": "nope"}, ("client_id",)) == {}


def test_flat_structured_credentials_still_work():
    from connectors.providers.ebay.auth import _credential_dict

    context = AcquisitionContext(
        tenant_id="t",
        provider_identity="ebay.x.y",
        credential=ClientSecretCredential(client_id="cid", client_secret=SecretStr("sec")),
    )
    assert _credential_dict(context) == {"client_id": "cid", "client_secret": "sec"}

from shared.agents.name_registry import CURRENT_MAPPING_VERSION, resolve_agent_name

REG = {"mappingVersion": 2, "entries": [
    {"id": "oc", "match": {"field": "oauth_client_id", "kind": "exact", "value": "cid-123"},
     "provider": "anthropic", "product": "claude", "surface": "desktop", "relay": False, "since": 1, "retired": None},
    {"id": "old", "match": {"field": "client_name", "kind": "token", "value": "legacybot"},
     "provider": "acme", "product": "legacybot", "surface": None, "relay": False, "since": 1, "retired": 2},
]}


def test_unknown_name_is_unknown_with_label():
    r = resolve_agent_name(client_name="Zeta Agent 9")
    assert (r.provider.state, r.product.state, r.surface.state) == ("unknown",) * 3
    assert r.product.value is None and r.reported_label == "zeta agent 9"


def test_vendor_only_label_has_no_product():
    r = resolve_agent_name(client_name="anthropic-sdk")
    assert r.provider.value == "anthropic" and r.provider.state == "reported"
    assert r.product.state == "unknown" and r.product.value is None


def test_relay_label_has_no_product():
    r = resolve_agent_name(user_agent="OpenRouter/1.0")
    assert r.relay is True and r.product.state == "unknown" and r.provider.state == "unknown"


def test_conflicting_signals_preserved():
    r = resolve_agent_name(client_name="Claude Desktop", user_agent="Cursor/0.4")
    assert r.product.state == "conflicting"
    assert set(r.product.conflicting_values) == {"claude", "cursor"}


def test_self_reported_label_is_reported_not_confirmed():
    r = resolve_agent_name(client_name="Claude Desktop")
    assert r.product.state == "reported" and r.product.validation_method == "self_reported_label"


def test_verified_oauth_client_is_confirmed():
    r = resolve_agent_name(oauth_client_id="cid-123", oauth_verified=True, registry=REG)
    assert r.product.state == "confirmed" and r.product.validation_method == "server_authenticated_oauth_client"
    assert resolve_agent_name(oauth_client_id="cid-123", oauth_verified=False, registry=REG).product.state == "reported"


def test_token_matching_variants():
    assert resolve_agent_name(client_name="Claude-Desktop/1.2 (mac)").surface.value == "desktop"
    assert resolve_agent_name(client_name="claude desktop").surface.value == "desktop"
    assert resolve_agent_name(client_name="claudette").provider.state == "unknown"


def test_longest_match_wins_over_shorter():
    r = resolve_agent_name(client_name="claude-code/2.0")
    assert r.product.value == "claude_code" and r.surface.value == "cli"


def test_mapping_version_stamped():
    r = resolve_agent_name(client_name="cursor")
    assert r.mapping_version == CURRENT_MAPPING_VERSION and r.product.mapping_version == CURRENT_MAPPING_VERSION


def test_retired_entry_still_resolves_at_old_version():
    assert resolve_agent_name(client_name="legacybot", registry=REG).product.state == "unknown"
    old = resolve_agent_name(client_name="legacybot", registry=REG, mapping_version=1)
    assert old.product.value == "legacybot" and old.mapping_version == 1


def test_relay_plus_real_signal_resolves_from_real_signal():
    r = resolve_agent_name(client_name="Claude Desktop", user_agent="litellm/1.4")
    assert r.relay is True and r.product.value == "claude"

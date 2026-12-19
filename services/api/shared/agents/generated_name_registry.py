# DO NOT EDIT — generated from packages/shared/contracts/agent-name-registry.json
# Run: python scripts/generate_platform_contracts.py
"""Generated agent name registry (provider, product, surface)."""

from __future__ import annotations

AGENT_NAME_MAPPING_VERSION = 1

AGENT_NAME_ENTRIES: tuple[dict, ...] = (
    {'id': 'anthropic-claude', 'field': 'client_name', 'kind': 'token', 'value': 'claude', 'provider': 'anthropic', 'product': 'claude', 'surface': None, 'relay': False, 'since': 1, 'retired': None},
    {'id': 'anthropic-claude-desktop', 'field': 'client_name', 'kind': 'token', 'value': 'claude desktop', 'provider': 'anthropic', 'product': 'claude', 'surface': 'desktop', 'relay': False, 'since': 1, 'retired': None},
    {'id': 'anthropic-claude-code', 'field': 'client_name', 'kind': 'token', 'value': 'claude code', 'provider': 'anthropic', 'product': 'claude_code', 'surface': 'cli', 'relay': False, 'since': 1, 'retired': None},
    {'id': 'anthropic-vendor', 'field': 'client_name', 'kind': 'token', 'value': 'anthropic', 'provider': 'anthropic', 'product': None, 'surface': None, 'relay': False, 'since': 1, 'retired': None},
    {'id': 'openai-chatgpt', 'field': 'client_name', 'kind': 'token', 'value': 'chatgpt', 'provider': 'openai', 'product': 'chatgpt', 'surface': None, 'relay': False, 'since': 1, 'retired': None},
    {'id': 'openai-vendor', 'field': 'client_name', 'kind': 'token', 'value': 'openai', 'provider': 'openai', 'product': None, 'surface': None, 'relay': False, 'since': 1, 'retired': None},
    {'id': 'openai-codex', 'field': 'client_name', 'kind': 'token', 'value': 'codex', 'provider': 'openai', 'product': 'codex', 'surface': 'cli', 'relay': False, 'since': 1, 'retired': None},
    {'id': 'google-gemini', 'field': 'client_name', 'kind': 'token', 'value': 'gemini', 'provider': 'google', 'product': 'gemini', 'surface': None, 'relay': False, 'since': 1, 'retired': None},
    {'id': 'microsoft-copilot', 'field': 'client_name', 'kind': 'token', 'value': 'copilot', 'provider': 'microsoft', 'product': 'copilot', 'surface': None, 'relay': False, 'since': 1, 'retired': None},
    {'id': 'anysphere-cursor', 'field': 'client_name', 'kind': 'token', 'value': 'cursor', 'provider': 'anysphere', 'product': 'cursor', 'surface': 'ide', 'relay': False, 'since': 1, 'retired': None},
    {'id': 'perplexity', 'field': 'client_name', 'kind': 'token', 'value': 'perplexity', 'provider': 'perplexity', 'product': 'perplexity', 'surface': None, 'relay': False, 'since': 1, 'retired': None},
    {'id': 'relay-openrouter', 'field': 'client_name', 'kind': 'token', 'value': 'openrouter', 'provider': None, 'product': None, 'surface': None, 'relay': True, 'since': 1, 'retired': None},
    {'id': 'relay-litellm', 'field': 'client_name', 'kind': 'token', 'value': 'litellm', 'provider': None, 'product': None, 'surface': None, 'relay': True, 'since': 1, 'retired': None},
)

__all__ = ["AGENT_NAME_MAPPING_VERSION", "AGENT_NAME_ENTRIES"]

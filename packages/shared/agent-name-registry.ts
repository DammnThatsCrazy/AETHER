/**
 * DO NOT EDIT — generated from packages/shared/contracts/agent-name-registry.json
 * Run: python scripts/generate_platform_contracts.py
 */

export const agentNameMappingVersion = 1 as const;

/** One agent name registry entry (Python twin: shared/agents/generated_name_registry.py). */
export interface AgentNameEntry {
  id: string;
  field: 'client_name' | 'user_agent' | 'oauth_client_id';
  kind: 'exact' | 'token';
  value: string;
  provider?: string | null;
  product?: string | null;
  surface?: string | null;
  relay: boolean;
  since: number;
  retired?: number | null;
}

export const agentNameEntries: readonly AgentNameEntry[] = [
  {"id": "anthropic-claude", "field": "client_name", "kind": "token", "value": "claude", "provider": "anthropic", "product": "claude", "surface": null, "relay": false, "since": 1, "retired": null},
  {"id": "anthropic-claude-desktop", "field": "client_name", "kind": "token", "value": "claude desktop", "provider": "anthropic", "product": "claude", "surface": "desktop", "relay": false, "since": 1, "retired": null},
  {"id": "anthropic-claude-code", "field": "client_name", "kind": "token", "value": "claude code", "provider": "anthropic", "product": "claude_code", "surface": "cli", "relay": false, "since": 1, "retired": null},
  {"id": "anthropic-vendor", "field": "client_name", "kind": "token", "value": "anthropic", "provider": "anthropic", "product": null, "surface": null, "relay": false, "since": 1, "retired": null},
  {"id": "openai-chatgpt", "field": "client_name", "kind": "token", "value": "chatgpt", "provider": "openai", "product": "chatgpt", "surface": null, "relay": false, "since": 1, "retired": null},
  {"id": "openai-vendor", "field": "client_name", "kind": "token", "value": "openai", "provider": "openai", "product": null, "surface": null, "relay": false, "since": 1, "retired": null},
  {"id": "openai-codex", "field": "client_name", "kind": "token", "value": "codex", "provider": "openai", "product": "codex", "surface": "cli", "relay": false, "since": 1, "retired": null},
  {"id": "google-gemini", "field": "client_name", "kind": "token", "value": "gemini", "provider": "google", "product": "gemini", "surface": null, "relay": false, "since": 1, "retired": null},
  {"id": "microsoft-copilot", "field": "client_name", "kind": "token", "value": "copilot", "provider": "microsoft", "product": "copilot", "surface": null, "relay": false, "since": 1, "retired": null},
  {"id": "anysphere-cursor", "field": "client_name", "kind": "token", "value": "cursor", "provider": "anysphere", "product": "cursor", "surface": "ide", "relay": false, "since": 1, "retired": null},
  {"id": "perplexity", "field": "client_name", "kind": "token", "value": "perplexity", "provider": "perplexity", "product": "perplexity", "surface": null, "relay": false, "since": 1, "retired": null},
  {"id": "relay-openrouter", "field": "client_name", "kind": "token", "value": "openrouter", "provider": null, "product": null, "surface": null, "relay": true, "since": 1, "retired": null},
  {"id": "relay-litellm", "field": "client_name", "kind": "token", "value": "litellm", "provider": null, "product": null, "surface": null, "relay": true, "since": 1, "retired": null},
] as const;

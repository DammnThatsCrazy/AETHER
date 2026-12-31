// =============================================================================
// Aether agent operation catalog
// DO NOT EDIT — generated from the live MCP server factory.
// Run: node packages/access-kit/scripts/generate-agent-catalog.mjs
// =============================================================================

export type AgentHarnessStatus = 'certified' | 'conformant' | 'documented';

export const AGENT_CATALOG = {
  "schema_version": "1",
  "catalog_kind": "aether_agent_operation_catalog",
  "authorization": "server_decides_per_request",
  "endpoints": {
    "mcp_url": "https://api.olympuslabsml.com/v1/access/mcp",
    "api_url": "https://api.olympuslabsml.com",
    "docs_url": "https://docs.olympuslabsml.com"
  },
  "transports": {
    "hosted_streamable_http": {
      "path": "/v1/access/mcp",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "auth": [
        "bearer_api_key",
        "bearer_human_session",
        "oauth_access_kit_read"
      ],
      "stateful_sessions": false,
      "availability": "pending_enablement"
    },
    "local_stdio": {
      "command": "npx",
      "args": [
        "-y",
        "-p",
        "@olympuslabs/aether-access-kit",
        "aether-mcp"
      ],
      "env": [
        "AETHER_API_URL",
        "AETHER_API_KEY"
      ],
      "availability": "pending_npm_release"
    },
    "rest": {
      "availability": "live"
    }
  },
  "caller_classes": [
    {
      "id": "api_key",
      "description": "Tenant API key or human session bearer. Reads, continuations and agent behavior reads (agent:manage is checked by the API).",
      "tools": [
        "access_diagnose",
        "access_find",
        "access_invoke_read",
        "access_operations_list",
        "account_context",
        "ads_sources",
        "agent_access_capabilities_list",
        "agent_access_capabilities_overview",
        "agent_communication_analysis",
        "agent_communication_contacts",
        "agent_communication_get",
        "agent_communication_interpretations",
        "agent_communication_message",
        "agent_communication_run",
        "agent_communications_list",
        "agents_behavior",
        "agents_choices",
        "agents_decision",
        "agents_work",
        "attribute_profitability",
        "attribution_campaign_graph",
        "attribution_conversions",
        "attribution_coverage",
        "attribution_explain_conversion",
        "attribution_finding_get",
        "attribution_findings_list",
        "attribution_task_chain",
        "attribution_timeline",
        "campaigns_list",
        "campaigns_show",
        "campaigns_web3",
        "campaigns_web3_finance",
        "check_source_completeness",
        "compare_agent_performance",
        "continuations_create",
        "continuations_get",
        "detect_financial_anomalies",
        "devices_list",
        "entities_get",
        "entities_list",
        "entities_neighborhood",
        "execution_explain",
        "explain_financial_outcome",
        "get_agent_costs",
        "get_agent_financial_footprint",
        "get_delegation_evidence",
        "get_economic_dependencies",
        "get_human_agent_relationships",
        "get_market_context_at_time",
        "get_observation_gaps",
        "get_ownership_and_control",
        "get_payment_lifecycle",
        "get_portfolio_exposure",
        "get_wallet_exposure",
        "governed_connection",
        "governed_coverage",
        "governed_graph_changes",
        "governed_lineage",
        "governed_sources",
        "model_liquidation_risk",
        "model_risk_propagation",
        "origin_coverage",
        "origin_explain",
        "profile360_evidence_get",
        "profile360_get",
        "profile360_search",
        "profile360_slot_get",
        "reconcile_financial_reports",
        "record_entity_get",
        "record_relationship_get",
        "replay_financial_history",
        "trace_capital_movement",
        "trace_payment_lineage",
        "trading_activity",
        "trading_agent",
        "trading_classify",
        "trading_coverage",
        "trading_platforms",
        "trading_reconciliation",
        "usage_summary",
        "visibility_gaps",
        "visibility_overview"
      ]
    },
    {
      "id": "api_key_with_intake",
      "description": "As api_key, plus a site-bound publishable intake key in X-Aether-Observe-Key and X-Aether-Site-Id, which adds the observe tool.",
      "tools": [
        "access_diagnose",
        "access_find",
        "access_invoke_read",
        "access_operations_list",
        "account_context",
        "ads_sources",
        "agent_access_capabilities_list",
        "agent_access_capabilities_overview",
        "agent_communication_analysis",
        "agent_communication_contacts",
        "agent_communication_get",
        "agent_communication_interpretations",
        "agent_communication_message",
        "agent_communication_run",
        "agent_communications_list",
        "agents_behavior",
        "agents_choices",
        "agents_decision",
        "agents_work",
        "attribute_profitability",
        "attribution_campaign_graph",
        "attribution_conversions",
        "attribution_coverage",
        "attribution_explain_conversion",
        "attribution_finding_get",
        "attribution_findings_list",
        "attribution_task_chain",
        "attribution_timeline",
        "campaigns_list",
        "campaigns_show",
        "campaigns_web3",
        "campaigns_web3_finance",
        "check_source_completeness",
        "compare_agent_performance",
        "continuations_create",
        "continuations_get",
        "detect_financial_anomalies",
        "devices_list",
        "entities_get",
        "entities_list",
        "entities_neighborhood",
        "execution_explain",
        "explain_financial_outcome",
        "get_agent_costs",
        "get_agent_financial_footprint",
        "get_delegation_evidence",
        "get_economic_dependencies",
        "get_human_agent_relationships",
        "get_market_context_at_time",
        "get_observation_gaps",
        "get_ownership_and_control",
        "get_payment_lifecycle",
        "get_portfolio_exposure",
        "get_wallet_exposure",
        "governed_connection",
        "governed_coverage",
        "governed_graph_changes",
        "governed_lineage",
        "governed_sources",
        "model_liquidation_risk",
        "model_risk_propagation",
        "observe",
        "origin_coverage",
        "origin_explain",
        "profile360_evidence_get",
        "profile360_get",
        "profile360_search",
        "profile360_slot_get",
        "reconcile_financial_reports",
        "record_entity_get",
        "record_relationship_get",
        "replay_financial_history",
        "trace_capital_movement",
        "trace_payment_lineage",
        "trading_activity",
        "trading_agent",
        "trading_classify",
        "trading_coverage",
        "trading_platforms",
        "trading_reconciliation",
        "usage_summary",
        "visibility_gaps",
        "visibility_overview"
      ]
    },
    {
      "id": "delegated_oauth",
      "description": "Delegated OAuth token for the MCP resource with the access_kit:read scope. Named read routes only; no continuations, agent behavior or observe.",
      "tools": [
        "access_diagnose",
        "access_find",
        "access_invoke_read",
        "access_operations_list",
        "account_context",
        "agent_access_capabilities_list",
        "agent_access_capabilities_overview",
        "attribution_finding_get",
        "attribution_findings_list",
        "attribution_task_chain",
        "attribution_timeline",
        "devices_list",
        "entities_get",
        "entities_list",
        "entities_neighborhood",
        "execution_explain",
        "governed_connection",
        "governed_coverage",
        "governed_graph_changes",
        "governed_lineage",
        "governed_sources",
        "origin_coverage",
        "origin_explain",
        "profile360_evidence_get",
        "profile360_get",
        "profile360_search",
        "profile360_slot_get",
        "record_entity_get",
        "record_relationship_get",
        "usage_summary"
      ]
    }
  ],
  "tools": [
    {
      "name": "access_diagnose",
      "title": "Diagnose Access Kit readiness",
      "description": "Run the governed source-health and coverage reads once and reduce them to an outcome (clean, attention or error), counts, findings and the read to call next. Carries no source IDs or tenant ID; both reads are authorized by the API as usual.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {},
        "additionalProperties": false
      }
    },
    {
      "name": "access_find",
      "title": "Find the Access Kit read for a question",
      "description": "Rank the supported read operations this caller is offered against a short plain-language query, with each match’s CLI command, MCP tool and input schema. Local search only: it calls no API and grants nothing; the owning API authorizes every invocation.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "query": {
            "type": "string",
            "minLength": 2,
            "maxLength": 200
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 5
          }
        },
        "required": [
          "query"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "access_invoke_read",
      "title": "Invoke a supported Access Kit read",
      "description": "Invoke one closed-list read operation through its owning Aether tenant API. Operation metadata is adapter support only; it does not grant access. The server resolves tenant and actor, checks the operation’s declared required_server_permission, and returns the authoritative result and interaction references.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "operation_id": {
            "type": "string",
            "enum": [
              "financial.footprint",
              "financial.relationships",
              "financial.wallet",
              "financial.trace",
              "financial.compare",
              "financial.delegation",
              "financial.market",
              "financial.gaps",
              "financial.outcome",
              "financial.cost",
              "financial.exposure",
              "financial.reconcile",
              "financial.portfolio",
              "financial.liquidation",
              "financial.lifecycle",
              "financial.profitability",
              "financial.capital",
              "financial.control",
              "financial.replay",
              "financial.anomalies",
              "financial.propagation",
              "financial.completeness",
              "account.context",
              "entities.list",
              "entities.get",
              "entities.neighborhood",
              "agent_access.observed.list",
              "agent_access.observed.overview",
              "agent_access.observed.get",
              "agents.behavior",
              "agents.decision",
              "agents.choices",
              "agents.work",
              "experience360.frame.get",
              "profile360.get",
              "profile360.slot.get",
              "profile360.evidence.get",
              "profile360.search",
              "records.entity.get",
              "records.relationship.get",
              "governed.sources",
              "governed.connection",
              "governed.coverage",
              "governed.lineage",
              "governed.graph_changes",
              "attribution.timeline",
              "attribution.task_chain",
              "attribution.findings",
              "attribution.finding",
              "origins.explain",
              "origins.coverage",
              "communications.observations",
              "communications.observation",
              "communications.message",
              "communications.contacts",
              "communications.run",
              "communications.analysis",
              "communications.interpretations",
              "usage.summary",
              "ads.sources",
              "campaigns.list",
              "campaigns.show",
              "campaigns.web3",
              "campaigns.web3_finance",
              "visibility.overview",
              "visibility.gaps",
              "executions.explain",
              "devices.list",
              "attribution.explain_conversion",
              "attribution.conversions",
              "attribution.campaign_graph",
              "attribution.coverage",
              "trading.activity",
              "trading.agent",
              "trading.reconciliation",
              "trading.coverage",
              "trading.platforms",
              "trading.classify"
            ]
          },
          "input": {
            "type": "object",
            "propertyNames": {
              "type": "string"
            },
            "additionalProperties": {}
          }
        },
        "required": [
          "operation_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "access_operations_list",
      "title": "List supported Access Kit read operations",
      "description": "List this adapter’s closed set of supported read operations. This static list is not a tenant grant or an Aether server capability registry; the owning API authorizes every invocation.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50
          },
          "cursor": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "account_context",
      "title": "Read account context",
      "description": "Read the authenticated account name, plan limits, billing status, API key count, and caller admin flag. Uses the existing read-protected /v1/me route; tenant identity comes only from one explicit AETHER_API_KEY or AETHER_SESSION_TOKEN, or the local OS credential store after aether auth login. Omits tenant and graph IDs, contact email, and payment-provider IDs. This is account context, not a readiness or diagnostic assessment.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {},
        "additionalProperties": false
      }
    },
    {
      "name": "ads_sources",
      "title": "Read connected ad sources",
      "description": "The connected ad sources with family, masked account (last four characters), state, health and sync times. Never returns names, connector IDs, configuration or secret state. Check degraded: true means the overview could not be read.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {},
        "additionalProperties": false
      }
    },
    {
      "name": "agent_access_capabilities_list",
      "title": "List observed agent access capabilities",
      "description": "Read this tenant’s observed third-party agent access inventory. These records are evidence, not grants or executable Aether tools. Tenant scope comes from one explicit AETHER_API_KEY or AETHER_SESSION_TOKEN, or from the local OS credential store after aether auth login.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "provider": {
            "type": "string"
          },
          "server_name": {
            "type": "string"
          },
          "tool_name": {
            "type": "string"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "offset": {
            "type": "integer",
            "minimum": 0,
            "maximum": 100000
          }
        }
      }
    },
    {
      "name": "agent_access_capabilities_overview",
      "title": "Summarize observed capabilities",
      "description": "Read this tenant’s observed third-party agent access inventory summary. This does not grant or invoke any Aether capability.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "properties": {}
      }
    },
    {
      "name": "agent_communication_analysis",
      "title": "Read the latest communication analysis",
      "description": "The latest structural analysis for this tenant: run trees, declared and inferred swarms, payload clusters and dark channels. An inferred swarm or cluster is a labelled interpretation with a confidence, never a verdict. Running a new analysis is not offered here.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {},
        "additionalProperties": false
      }
    },
    {
      "name": "agent_communication_contacts",
      "title": "Read an agent's communication contacts",
      "description": "The Agent 360 view for one canonical Agent: peers, messages per peer, channels, decode states, languages, tool calls, contact assessments (rostered, off roster, unknown authority) and swarms. Observed metadata only: what was seen, never what a message meant, who authorized it, or who wrote it.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "agent_entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 500
          }
        },
        "required": [
          "agent_entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "agent_communication_get",
      "title": "Read one agent communication observation",
      "description": "One observed message's stored metadata record, never the body. Observed metadata only: what was seen, never what a message meant, who authorized it, or who wrote it.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "observation_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "observation_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "agent_communication_interpretations",
      "title": "List communication interpretations",
      "description": "Interpretations of agent communication (method, statement, confidence, evidence refs, review state), optionally by method or review state. Reviewing an interpretation is not offered here.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "method": {
            "type": "string",
            "enum": [
              "translation_model",
              "behavioural_correlation",
              "structural_cluster",
              "model_family_fingerprint",
              "swarm_inference",
              "covert_text_heuristic"
            ]
          },
          "review_state": {
            "type": "string",
            "enum": [
              "correct",
              "wrong",
              "partly",
              "unreviewed"
            ]
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 500
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "agent_communication_message",
      "title": "Read an agent message detail",
      "description": "The Communication 360 view of one message: resolved sender and recipients, layers, the structural fingerprint and any interpretations with their method and confidence. The body and translation are not included. Observed metadata only: what was seen, never what a message meant, who authorized it, or who wrote it.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "observation_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "observation_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "agent_communication_run",
      "title": "Read a run's agent communication",
      "description": "The Execution 360 view of one run: its messages and tool calls in event-time order with evidence refs. Observed metadata only: what was seen, never what a message meant, who authorized it, or who wrote it.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "run_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 500
          }
        },
        "required": [
          "run_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "agent_communications_list",
      "title": "List agent communication observations",
      "description": "Agent ↔ agent messages for this tenant, filtered by run, sender, channel or transport: sender, recipients, channel, payload kind, decode state and language, never the body. Observed metadata only: what was seen, never what a message meant, who authorized it, or who wrote it.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "run_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "sender": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "channel": {
            "type": "string",
            "enum": [
              "direct_message",
              "tool_call",
              "shared_resource",
              "queue",
              "inbound_surface",
              "discovery"
            ]
          },
          "transport": {
            "type": "string",
            "enum": [
              "mcp",
              "a2a",
              "http",
              "provider",
              "otel_genai"
            ]
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 500
          },
          "offset": {
            "type": "integer",
            "minimum": 0,
            "maximum": 100000
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "agents_behavior",
      "title": "Read an agent behavior read model",
      "description": "Read the Agent360 behavior read model for one source-reported agent ref through GET /v1/agent/agents/{agent_ref}/behavior. Every section states available, partial, or unavailable and keeps its evidence; inferred behavior is never verified fact and the agent ref is not an identity resolution. The API requires agent:manage and decides tenant scope.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "agent_ref": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "agent_ref"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "agents_choices",
      "title": "Read a pattern across the workspace’s agents",
      "description": "Read how the tenant’s own tracked agents selected options, ran standing instructions, met corrected sources, shared dependencies, kept outside commitments, or worked for several people (assignments), through GET /v1/choice360/patterns/{about}. Everything is reported by agents and not verified; a rate without its denominator is withheld with the reason, and no person is named. The API requires agent:manage and decides tenant scope.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "about": {
            "type": "string",
            "enum": [
              "selection",
              "instructions",
              "corrections",
              "dependencies",
              "commitments",
              "assignments"
            ]
          },
          "option": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "agent": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "used": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "after": {
            "type": "string",
            "minLength": 1,
            "maxLength": 2048
          },
          "from": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "to": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          }
        },
        "required": [
          "about"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "agents_decision",
      "title": "Read one reconstructed agent decision",
      "description": "Read one reconstructed decision envelope with attribution, responsibility roles, and a labelled counterfactual through GET /v1/agent/agents/{agent_ref}/decisions/{decision_id}. A decision owned by another agent or tenant is not found. The API requires agent:manage.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "agent_ref": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "decision_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "agent_ref",
          "decision_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "agents_work",
      "title": "Find the agent runs behind a payment, order, task or person",
      "description": "Find agent runs from one exact reference (run, task, action, event, object, payment, agent, model or person) through GET /v1/agent/agents/work. Each run shows separately that it ran, that it was allowed, that money moved and that the result was accepted, with the IDs of the facts that say so. Several runs for one payment are ambiguous and nothing is matched by name or time. A person is withheld unless the caller may read people. The API requires agent:manage and decides tenant scope.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "by": {
            "type": "string",
            "enum": [
              "run",
              "task",
              "action",
              "event",
              "object",
              "payment",
              "agent",
              "model",
              "person"
            ]
          },
          "ref": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "version": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "before": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          }
        },
        "required": [
          "by",
          "ref"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "attribute_profitability",
      "title": "attribute profitability",
      "description": "Attribute booked revenue, costs and trading profit to each source, per unit.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "attribution_campaign_graph",
      "title": "Read the campaign attribution graph",
      "description": "The four-layer (H2H, H2A, A2H, A2A) graph around a conversion's credited touchpoints and agent proof, or the campaign's credited touchpoints. Edges with counted false (cross-source correlation, credits) are shown but not counted. Pass continuation_token back as cursor for the next page.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "campaign_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "conversion_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "model": {
            "type": "string",
            "minLength": 1,
            "maxLength": 64
          },
          "start": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          },
          "end": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          },
          "layers": {
            "minItems": 1,
            "maxItems": 4,
            "type": "array",
            "items": {
              "type": "string",
              "enum": [
                "H2H",
                "H2A",
                "A2H",
                "A2A"
              ]
            }
          },
          "depth": {
            "type": "integer",
            "minimum": 1,
            "maximum": 3
          },
          "max_nodes": {
            "type": "integer",
            "minimum": 1,
            "maximum": 500
          },
          "max_edges": {
            "type": "integer",
            "minimum": 1,
            "maximum": 1500
          },
          "roles": {
            "minItems": 1,
            "maxItems": 2,
            "type": "array",
            "items": {
              "type": "string",
              "enum": [
                "human",
                "agent"
              ]
            }
          },
          "channels": {
            "minItems": 1,
            "maxItems": 20,
            "type": "array",
            "items": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            }
          },
          "payment_states": {
            "minItems": 1,
            "maxItems": 20,
            "type": "array",
            "items": {
              "type": "string",
              "minLength": 1,
              "maxLength": 64
            }
          },
          "min_confidence": {
            "type": "number",
            "minimum": 0,
            "maximum": 1
          },
          "focus": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "cursor": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4096
          }
        },
        "required": [
          "campaign_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "attribution_conversions",
      "title": "List attributed conversions",
      "description": "Conversions with an active credit for the campaign, oldest first. Pass next_cursor back as cursor; a 409 ATTRIBUTION_CURSOR_STALE means the data changed, so start again.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "campaign_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "model": {
            "type": "string",
            "minLength": 1,
            "maxLength": 64
          },
          "start": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          },
          "end": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 200
          },
          "cursor": {
            "type": "string",
            "minLength": 1,
            "maxLength": 2048
          }
        },
        "required": [
          "campaign_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "attribution_coverage",
      "title": "Read attribution coverage and ROAS",
      "description": "Spend coverage, gross and net ROAS (only with complete single-currency spend), attributed conversion and credit counts, and proof counts. Each block has a state and reason; unavailable is not zero. Never starts an attribution run.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "campaign_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "model": {
            "type": "string",
            "minLength": 1,
            "maxLength": 64
          },
          "start": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          },
          "end": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          }
        },
        "required": [
          "campaign_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "attribution_explain_conversion",
      "title": "Explain an attributed conversion",
      "description": "Every credit on the conversion's active attribution run (this campaign's and the others'), its money as decimal strings with currency, and the agent proof. proof.state is proven only when linked evidence reaches the agent side; a declared principal is never proof. state unavailable means the read failed or no run exists for the model, not zero.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "campaign_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "conversion_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "model": {
            "type": "string",
            "minLength": 1,
            "maxLength": 64
          }
        },
        "required": [
          "campaign_id",
          "conversion_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "attribution_finding_get",
      "title": "Read a suspicious-activity finding",
      "description": "One finding: observations with their evidence, competing hypotheses, proven actions, gaps and any reviewer conclusions. Do not describe unusual or unexplained activity as malicious unless a reviewer concluded so.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "finding_id": {
            "type": "string",
            "pattern": "^asaf_[0-9a-f]{16}$"
          }
        },
        "required": [
          "finding_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "attribution_findings_list",
      "title": "List suspicious-activity findings",
      "description": "Findings for this tenant, optionally for one person. Each shows evidence and open competing hypotheses labelled unusual or unexplained. A finding is never a verdict; only a named reviewer records a conclusion, outside this tool.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "principal_entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "attribution_task_chain",
      "title": "Read an agent task chain",
      "description": "One agent task's evidence-graded correlation chain: observations, link proof classes and gaps.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "task_ref": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "task_ref"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "attribution_timeline",
      "title": "Read an agent attribution timeline",
      "description": "What a person's agents did (principal_entity_id) or what one agent did (agent_entity_id): proven links, reported-but-unverified records, records near in time but not linked, and gaps. A wallet is controlled by the person only with a signed proof; otherwise it was only used. Near in time is never caused by.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "principal_entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "agent_entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "campaigns_list",
      "title": "List campaigns",
      "description": "Campaigns oldest first, filtered by status or channel. Pass next_cursor back as cursor for the next page; has_more says whether one exists.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 200
          },
          "cursor": {
            "type": "string",
            "minLength": 1,
            "maxLength": 512
          },
          "status": {
            "type": "string",
            "minLength": 1,
            "maxLength": 64
          },
          "channel": {
            "type": "string",
            "minLength": 1,
            "maxLength": 64
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "campaigns_show",
      "title": "Show a campaign",
      "description": "One campaign’s Campaign 360 frame for campaign_identity, source_classification and signal_sources. Read each slot’s state: unknown or degraded means the join behind it is not available yet, not that the value is empty.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "campaign_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "slots": {
            "minItems": 1,
            "maxItems": 3,
            "type": "array",
            "items": {
              "type": "string",
              "enum": [
                "campaign_identity",
                "source_classification",
                "signal_sources"
              ]
            }
          },
          "as_of": {
            "type": "string",
            "maxLength": 64
          }
        },
        "required": [
          "campaign_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "campaigns_web3",
      "title": "Read verified on-chain campaign results",
      "description": "Connected, active and converting wallets, verified actions by kind, network and app, priced volume, and what was excluded and why. Only actions the workspace approved and a chain confirmed are counted. state empty means no matching evidence in the window; excluded and ambiguous actions are never counted as results.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "campaign_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "start": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          },
          "end": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          }
        },
        "required": [
          "campaign_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "campaigns_web3_finance",
      "title": "Read what campaign wallets did next",
      "description": "Reported payments, receipts and agents funded by the campaign's wallets after their first verified action. This is a sequence in time and never proves that the campaign caused the activity. Wallets without consent are only counted. gaps lists every limit that applied; amounts in different units are never added together.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "campaign_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "start": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          },
          "end": {
            "type": "string",
            "maxLength": 64,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}(T\\d{2}:\\d{2}(:\\d{2}(\\.\\d+)?)?(Z|[+-]\\d{2}:\\d{2}))?$"
          },
          "followup_days": {
            "type": "integer",
            "minimum": 1,
            "maximum": 180
          }
        },
        "required": [
          "campaign_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "check_source_completeness",
      "title": "check source completeness",
      "description": "Check each source’s freshness, gaps, missing units and references. Omit the subject to check public sources.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "compare_agent_performance",
      "title": "compare agent performance",
      "description": "Compare two subjects’ reported activity, shared exposures and unit-separated costs in the same window.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          },
          "compare_to": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject",
          "compare_to"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "continuations_create",
      "title": "Save an entity continuation",
      "description": "Create a tenant-owned, principal-owned continuation for one entity. This is a governed state write through /v1/continuations, not an external action. Requires server write permission and a caller-stable idempotency key; returns a durable handle and replay marker.",
      "read_only": false,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "title": {
            "type": "string",
            "minLength": 1,
            "maxLength": 120
          },
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "idempotency_key": {
            "type": "string",
            "pattern": "^[A-Za-z0-9._:-]{1,128}$"
          }
        },
        "required": [
          "title",
          "entity_id",
          "idempotency_key"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "continuations_get",
      "title": "Read a saved continuation",
      "description": "Read back a continuation owned by the authenticated tenant principal. Returns only a bounded title, entity references, state revision, and server request evidence.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "continuation_id": {
            "type": "string",
            "pattern": "^cont_[a-f0-9]{32}$"
          }
        },
        "required": [
          "continuation_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "detect_financial_anomalies",
      "title": "detect financial anomalies",
      "description": "Find values, timing and counterparties that differ from earlier reports. Signals are not evidence of fraud.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "devices_list",
      "title": "List my devices",
      "description": "Your own registered app installations (revoked ones too) with platform, app version, roles seen in the window (reporter, executor, requester) and last evidence time, plus coverage over non-revoked installations. ratio is null when either count cannot be known. Never returns device names or push tokens. Default window: the last seven days.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "start": {
            "type": "string",
            "maxLength": 64
          },
          "end": {
            "type": "string",
            "maxLength": 64
          },
          "cursor": {
            "type": "string",
            "minLength": 1,
            "maxLength": 64
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 200
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "entities_get",
      "title": "Get a tenant entity",
      "description": "Read one entity through the existing tenant-scoped /v1/entities/{entity_id} API. Tenant scope comes from one explicit AETHER_API_KEY or AETHER_SESSION_TOKEN, or from the local OS credential store after aether auth login; tenant IDs and arbitrary metadata are omitted.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "entities_list",
      "title": "List tenant entities",
      "description": "List a bounded page of entities belonging to the authenticated tenant. Explicit offset enables stable paging through the read-protected /v1/entities API. Results omit tenant IDs and arbitrary metadata.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_type": {
            "type": "string",
            "minLength": 1,
            "maxLength": 64
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50
          },
          "offset": {
            "type": "integer",
            "minimum": 0,
            "maximum": 100000
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "entities_neighborhood",
      "title": "Read a bounded entity neighborhood",
      "description": "Read at most 50 one-hop neighbors of one entity through the authenticated tenant graph API. Returns only entity IDs, types, display names, and relationship types. Tenant and permission decisions remain with the API; this tool cannot traverse further or select a tenant.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50
          }
        },
        "required": [
          "entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "execution_explain",
      "title": "Explain one action's runtime",
      "description": "One action in one run: its model-call attempts in retry order (requested model, served model and version, where it ran, status, cost), the agent's creator, owner, operator and parent, the grant it ran under and its gaps. Every field has a grade: observed (server fact), declared (client report or configuration) or unavailable. cost_total is null unless every attempt has an observed cost in one currency; read total_state.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "action_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "run": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "action_id",
          "run"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "explain_financial_outcome",
      "title": "explain financial outcome",
      "description": "Inspect a reported outcome and its receipt chain without inferring causation.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          },
          "receipt": {
            "type": "string",
            "pattern": "^[a-f0-9]{32}$"
          }
        },
        "required": [
          "receipt"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_agent_costs",
      "title": "get agent costs",
      "description": "Read reported cost components, savings and revenue by unit. Repeated claims are excluded.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_agent_financial_footprint",
      "title": "get agent financial footprint",
      "description": "Read financial activity, providers, instruments and reported cost components for a graph subject.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_delegation_evidence",
      "title": "get delegation evidence",
      "description": "Compare reported actions with recorded delegations: the period, amounts, daily limits and assets each grant allows. Missing evidence stays unknown.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_economic_dependencies",
      "title": "get economic dependencies",
      "description": "Read reported tools, providers and instruments linked to an entity.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_human_agent_relationships",
      "title": "get human agent relationships",
      "description": "Inspect co-reported participant roles. Association alone establishes no delegation.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_market_context_at_time",
      "title": "get market context at time",
      "description": "Read public samples known by the cutoff. A receipt restricts the read to its instrument and execution time.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          },
          "receipt": {
            "type": "string",
            "pattern": "^[a-f0-9]{32}$"
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "get_observation_gaps",
      "title": "get observation gaps",
      "description": "Find stale reports, missing evidence and conflicting measurements for one subject.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_ownership_and_control",
      "title": "get ownership and control",
      "description": "Read recorded ownership and authority up to three steps away, the wallets, funders and payees that connect several agents, and actors that only share a report.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_payment_lifecycle",
      "title": "get payment lifecycle",
      "description": "Follow a payment from authorization to capture, settlement, refund or chargeback, with inconsistent phases listed.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_portfolio_exposure",
      "title": "get portfolio exposure",
      "description": "Read the latest reported positions and balances, with totals and concentration inside each unit.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "get_wallet_exposure",
      "title": "get wallet exposure",
      "description": "Read a wallet’s reported balances, activities and dependencies.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "const": "wallet"
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "governed_connection",
      "title": "Read a connection",
      "description": "One provider connection and its health report. Credential references and configuration values are never returned.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "connection_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "connection_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "governed_coverage",
      "title": "Read coverage gaps",
      "description": "Which product 360 surfaces are missing required slots or could not be measured, and which readiness stages are not ready.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {},
        "additionalProperties": false
      }
    },
    {
      "name": "governed_graph_changes",
      "title": "Read graph changes",
      "description": "Mutation ledger rows for one graph subject (offset, operation, times and structural keys, never fact properties). Page with since_offset.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "subject_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 512
          },
          "since_offset": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9007199254740991
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 200
          }
        },
        "required": [
          "subject_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "governed_lineage",
      "title": "Traverse agent lineage",
      "description": "An agent's ancestors and direct children (sub-agents) from the persisted lineage fold, with the fold's disclosure. Agent ids of sub-agents look like orchestrator/child.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "agent_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 512
          }
        },
        "required": [
          "agent_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "governed_sources",
      "title": "Read source health",
      "description": "Every SDK app and provider connection for this tenant with its state and last evidence time, plus readiness blocking reasons. Read the state and limitations: a degraded answer means part of the picture could not be read.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {},
        "additionalProperties": false
      }
    },
    {
      "name": "model_liquidation_risk",
      "title": "model liquidation risk",
      "description": "Measure the distance to each venue’s reported liquidation price and test a price change.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          },
          "shock": {
            "description": "Percent price change to model, from -100 to 1000. For example -20.",
            "type": "string",
            "pattern": "^-?\\d{1,4}(\\.\\d{1,4})?$"
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "model_risk_propagation",
      "title": "model risk propagation",
      "description": "Model how a price change, or the failure of one provider, could reach the subject through holdings, booked transfers and ownership. Give an instrument or an outage. A scenario, not a forecast.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          },
          "shock": {
            "description": "Percent price change to model, from -100 to 1000. For example -20.",
            "type": "string",
            "pattern": "^-?\\d{1,4}(\\.\\d{1,4})?$"
          },
          "outage": {
            "description": "Provider whose failure to model, without instrument, provider or shock.",
            "type": "string",
            "pattern": "^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}$"
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "observe",
      "title": "Send a canonical observation",
      "description": "Send one custom application track event through Aether POST /v1/batch. For local stdio, configure AETHER_PUBLISHABLE_KEY and its bound AETHER_SITE_ID. For hosted MCP, provide request-scoped X-Aether-Observe-Key and X-Aether-Site-ID headers on each MCP request. Aether validates the key/site binding and returns accepted, duplicate, or rejected decisions; no tenant override is accepted.",
      "read_only": false,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "event_name": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "event_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "session_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "anonymous_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "sequence": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9007199254740991
          },
          "properties": {
            "type": "object",
            "propertyNames": {
              "type": "string"
            },
            "additionalProperties": {}
          }
        },
        "required": [
          "event_name",
          "event_id",
          "session_id",
          "anonymous_id",
          "sequence"
        ]
      }
    },
    {
      "name": "origin_coverage",
      "title": "Read origin coverage",
      "description": "For a window of at most 31 days: per hop, how many requests have each evidence state, plus missing initiations, unknown users, children without their own model, replayed receipts and unrecognized client labels, and whether origins still arrive while agents work.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "from": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "to": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "origin_explain",
      "title": "Explain a request's origin",
      "description": "One request (request ID, entry record ID or receipt ID): its origin chain hop by hop, each field with its own evidence state, and the gaps. Report reported, candidate, conflicting and unknown fields as such; never present them as confirmed, and never infer a person from a name.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "request_ref": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "request_ref"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "profile360_evidence_get",
      "title": "Read Profile360 evidence",
      "description": "Read the evidence trace behind a Profile360 frame or selected slots: evidence references, provenance, claim evidence, freshness and reason codes. Slot content is omitted; use it to audit or cite a profile claim.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "slots": {
            "minItems": 1,
            "maxItems": 19,
            "type": "array",
            "items": {
              "type": "string",
              "enum": [
                "identity_spine",
                "known_unknown_resolution",
                "session_history",
                "journey_participation",
                "agent_delegations",
                "communications",
                "syndicates",
                "relationships",
                "value_summary",
                "risk_summary",
                "location_temporal",
                "likely_next_states",
                "evidence_trace",
                "entity_identity",
                "observed_state_and_activity",
                "evidence_and_limitations",
                "relationship_context",
                "risk_context",
                "economic_value_context"
              ]
            }
          },
          "subject_kind": {
            "type": "string",
            "enum": [
              "entity",
              "agent"
            ]
          },
          "as_of": {
            "type": "string",
            "maxLength": 64
          }
        },
        "required": [
          "entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "profile360_get",
      "title": "Read a Profile360 frame",
      "description": "Read the governed Profile360 frame for one entity: identity, sessions, journeys, delegations, communications, relationships, value, risk, location and predictions. Each slot carries its server-reported state, a freshness verdict (fresh, stale or unknown) and evidence. Partial, unknown and suppressed slots are returned as-is and must not be read as complete.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "subject_kind": {
            "type": "string",
            "enum": [
              "entity",
              "agent"
            ]
          },
          "as_of": {
            "type": "string",
            "maxLength": 64
          },
          "include_evidence": {
            "type": "boolean"
          }
        },
        "required": [
          "entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "profile360_search",
      "title": "Find a Profile360 entity by identifier",
      "description": "Resolve exactly one identifier (email, wallet, device, session, social or customer) to the canonical entity ID for this tenant. Use the returned entity_id with profile360_get. Returns 404 when nothing resolves; never guesses.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "email": {
            "type": "string",
            "minLength": 1,
            "maxLength": 320
          },
          "wallet": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "device": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "session": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "social": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "customer": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "profile360_slot_get",
      "title": "Read selected Profile360 slots",
      "description": "Read up to 8 named Profile360 slots with evidence (for example risk_summary, value_summary, relationships). Cheaper than a full frame when only a few facets are needed.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "slots": {
            "minItems": 1,
            "maxItems": 8,
            "type": "array",
            "items": {
              "type": "string",
              "enum": [
                "identity_spine",
                "known_unknown_resolution",
                "session_history",
                "journey_participation",
                "agent_delegations",
                "communications",
                "syndicates",
                "relationships",
                "value_summary",
                "risk_summary",
                "location_temporal",
                "likely_next_states",
                "evidence_trace",
                "entity_identity",
                "observed_state_and_activity",
                "evidence_and_limitations",
                "relationship_context",
                "risk_context",
                "economic_value_context"
              ]
            }
          },
          "subject_kind": {
            "type": "string",
            "enum": [
              "entity",
              "agent"
            ]
          },
          "as_of": {
            "type": "string",
            "maxLength": 64
          }
        },
        "required": [
          "entity_id",
          "slots"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "reconcile_financial_reports",
      "title": "reconcile financial reports",
      "description": "Compare reports with explicit event references and matching units.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "record_entity_get",
      "title": "Read an Entity or Agent Record",
      "description": "Read everything known about one entity (or an agent, with subject_kind agent) in one governed read: sections composed from 360 frames with each slot's server-reported state and evidence, and activity split into direct, delegated (through an agent) and downstream. Partial and unknown slots are returned as-is and must not be read as complete.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 512
          },
          "subject_kind": {
            "type": "string",
            "enum": [
              "entity",
              "agent"
            ]
          }
        },
        "required": [
          "entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "record_relationship_get",
      "title": "Read a Relationship Record",
      "description": "Read what connects two entities, in one governed read: relationship graph, influence and risk sections from 360 frames, grants in both directions and lineage attribution between them. The pair is directed: source then target.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "source_entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 512
          },
          "target_entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 512
          }
        },
        "required": [
          "source_entity_id",
          "target_entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "replay_financial_history",
      "title": "replay financial history",
      "description": "Step through reported history, with what Aether had received by each time.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "trace_capital_movement",
      "title": "trace capital movement",
      "description": "Read booked transfers between named parties, bridge crossings with a shared reference, and who requested, approved or operated them.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "cursor": {
            "description": "Pass next_cursor with the unchanged query to continue. Results and totals cover this page only.",
            "type": "string",
            "minLength": 1,
            "maxLength": 1024
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          }
        },
        "required": [
          "subject"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "trace_payment_lineage",
      "title": "trace payment lineage",
      "description": "Trace explicit prior receipts for a payment, up to twelve steps.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "since": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "until": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "as_of": {
            "type": "string",
            "format": "date-time",
            "pattern": "^(?:(?:\\d\\d[2468][048]|\\d\\d[13579][26]|\\d\\d0[48]|[02468][048]00|[13579][26]00)-02-29|\\d{4}-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\\d|30)|(?:02)-(?:0[1-9]|1\\d|2[0-8])))T(?:(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d+)?(?:Z|([+-](?:[01]\\d|2[0-3]):[0-5]\\d)))$"
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
          },
          "instrument": {
            "type": "string",
            "maxLength": 64
          },
          "provider": {
            "type": "string",
            "maxLength": 96
          },
          "subject": {
            "type": "object",
            "properties": {
              "kind": {
                "type": "string",
                "enum": [
                  "human",
                  "agent",
                  "wallet",
                  "organization"
                ]
              },
              "id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 256,
                "pattern": "^[^\\u0000-\\u001f\\u007f]+$"
              }
            },
            "required": [
              "kind",
              "id"
            ],
            "additionalProperties": false
          },
          "receipt": {
            "type": "string",
            "pattern": "^[a-f0-9]{32}$"
          }
        },
        "required": [
          "receipt"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "trading_activity",
      "title": "Read reported trading activity",
      "description": "Up to 50 recent trading observations where the entity is the actor, the owner or the principal: kind, mode (backtest, practice, paper, live), market family, route platforms and outcome. state suppressed means consent no longer holds; unavailable is not empty. execution_by_aether is always false.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "trading_agent",
      "title": "Read an agent's trading profile",
      "description": "An agent's reported trading decisions with their gates and review state, strategies, desk roles, the principals it acts for (with delegation IDs) and the platforms its routes touched. A decision marked inconsistent was approved while a gate failed or was stale.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          }
        },
        "required": [
          "entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "trading_classify",
      "title": "Classify a trading route",
      "description": "Classify one step, or a route of up to 16 steps, against the visible labels. Name each step by exactly one of platform_id, hostname, or chain_id with contract_address. Each step is known, unknown or ambiguous (with candidates). Changes nothing.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "step": {
            "type": "object",
            "properties": {
              "role": {
                "type": "string",
                "enum": [
                  "wallet_app",
                  "aggregator",
                  "venue",
                  "pool",
                  "protocol",
                  "bridge",
                  "broker",
                  "launchpad",
                  "reporting_source",
                  "other"
                ]
              },
              "platform_id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 128
              },
              "hostname": {
                "type": "string",
                "minLength": 1,
                "maxLength": 253
              },
              "chain_id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 64
              },
              "contract_address": {
                "type": "string",
                "minLength": 1,
                "maxLength": 128
              }
            },
            "additionalProperties": false
          },
          "route": {
            "minItems": 1,
            "maxItems": 16,
            "type": "array",
            "items": {
              "type": "object",
              "properties": {
                "role": {
                  "type": "string",
                  "enum": [
                    "wallet_app",
                    "aggregator",
                    "venue",
                    "pool",
                    "protocol",
                    "bridge",
                    "broker",
                    "launchpad",
                    "reporting_source",
                    "other"
                  ]
                },
                "platform_id": {
                  "type": "string",
                  "minLength": 1,
                  "maxLength": 128
                },
                "hostname": {
                  "type": "string",
                  "minLength": 1,
                  "maxLength": 253
                },
                "chain_id": {
                  "type": "string",
                  "minLength": 1,
                  "maxLength": 64
                },
                "contract_address": {
                  "type": "string",
                  "minLength": 1,
                  "maxLength": 128
                }
              },
              "additionalProperties": false
            }
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "trading_coverage",
      "title": "Read trading observation coverage",
      "description": "Per provider over 1 to 90 days: accepted, duplicate, conflict, consent-denied and invalid counts; missing actor evidence; unknown and ambiguous route steps. Every rate carries its numerator and denominator. Also data age and the platform label feed states.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "days": {
            "type": "integer",
            "minimum": 1,
            "maximum": 90
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "trading_platforms",
      "title": "Search trading platform labels",
      "description": "Search the platform labels this tenant can see (built-in registry, tenant registry, granted Dune labels) by name, alias or hostname. A label identifies a platform only; it is not a trade, an integration or an ownership claim.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "q": {
            "type": "string",
            "maxLength": 128
          },
          "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 200
          }
        },
        "additionalProperties": false
      }
    },
    {
      "name": "trading_reconciliation",
      "title": "Reconcile reported orders and fills",
      "description": "For an entity, optionally one portfolio and a window (from and to are ISO-8601 instants, both exclusive): each reported order with its quantity, filled quantity from the fills naming it, fees by asset, protection (broker-held stop with its order ID, intended only or none) and named issues. Fills naming no reported order are orphan_fills. Modes are never summed together; amounts are as reported and not verified.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "entity_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "portfolio_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256
          },
          "from": {
            "type": "string",
            "minLength": 10,
            "maxLength": 40,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}T[^\\s]+(Z|[+-]\\d{2}:\\d{2})$"
          },
          "to": {
            "type": "string",
            "minLength": 10,
            "maxLength": 40,
            "pattern": "^\\d{4}-\\d{2}-\\d{2}T[^\\s]+(Z|[+-]\\d{2}:\\d{2})$"
          }
        },
        "required": [
          "entity_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "usage_summary",
      "title": "Read Access Kit usage summary",
      "description": "Read the authenticated tenant’s non-billable Access Kit interaction count for the current billing period. This is a read-only projection of Aether billing usage and does not expose other usage dimensions or tenant identifiers.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {},
        "additionalProperties": false
      }
    },
    {
      "name": "visibility_gaps",
      "title": "Read AI visibility gaps",
      "description": "Gaps for one question set from its latest completed probe run, site checks and listings. Never starts a probe run.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "set_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          }
        },
        "required": [
          "set_id"
        ],
        "additionalProperties": false
      }
    },
    {
      "name": "visibility_overview",
      "title": "Read the AI visibility overview",
      "description": "Stored AI visibility results. synthetic_probes are AI engine answers to a question set (model output, not real users); first_party_referrals are your own analytics; read basis before quoting a number. Never starts a probe run.",
      "read_only": true,
      "destructive": false,
      "input_schema": {
        "type": "object",
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "properties": {
          "set_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128
          },
          "days": {
            "type": "integer",
            "minimum": 1,
            "maximum": 365
          }
        },
        "additionalProperties": false
      }
    }
  ],
  "operations": [
    {
      "id": "financial.footprint",
      "description": "Read financial activity, providers, instruments and reported cost components for a graph subject.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.footprint",
      "mcp": "get_agent_financial_footprint",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.relationships",
      "description": "Inspect co-reported participant roles. Association alone establishes no delegation.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.relationships",
      "mcp": "get_human_agent_relationships",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.wallet",
      "description": "Read a wallet’s reported balances, activities and dependencies.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.wallet",
      "mcp": "get_wallet_exposure",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.trace",
      "description": "Trace explicit prior receipts for a payment, up to twelve steps.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.trace",
      "mcp": "trace_payment_lineage",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.compare",
      "description": "Compare two subjects’ reported activity, shared exposures and unit-separated costs in the same window.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.compare",
      "mcp": "compare_agent_performance",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.delegation",
      "description": "Compare reported actions with recorded delegations: the period, amounts, daily limits and assets each grant allows. Missing evidence stays unknown.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.delegation",
      "mcp": "get_delegation_evidence",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.market",
      "description": "Read public samples known by the cutoff. A receipt restricts the read to its instrument and execution time.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.market",
      "mcp": "get_market_context_at_time",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.gaps",
      "description": "Find stale reports, missing evidence and conflicting measurements for one subject.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.gaps",
      "mcp": "get_observation_gaps",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.outcome",
      "description": "Inspect a reported outcome and its receipt chain without inferring causation.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.outcome",
      "mcp": "explain_financial_outcome",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.cost",
      "description": "Read reported cost components, savings and revenue by unit. Repeated claims are excluded.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.cost",
      "mcp": "get_agent_costs",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.exposure",
      "description": "Read reported tools, providers and instruments linked to an entity.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.exposure",
      "mcp": "get_economic_dependencies",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.reconcile",
      "description": "Compare reports with explicit event references and matching units.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.reconcile",
      "mcp": "reconcile_financial_reports",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.portfolio",
      "description": "Read the latest reported positions and balances, with totals and concentration inside each unit.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.portfolio",
      "mcp": "get_portfolio_exposure",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.liquidation",
      "description": "Measure the distance to each venue’s reported liquidation price and test a price change.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.liquidation",
      "mcp": "model_liquidation_risk",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.lifecycle",
      "description": "Follow a payment from authorization to capture, settlement, refund or chargeback, with inconsistent phases listed.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.lifecycle",
      "mcp": "get_payment_lifecycle",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.profitability",
      "description": "Attribute booked revenue, costs and trading profit to each source, per unit.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.profitability",
      "mcp": "attribute_profitability",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.capital",
      "description": "Read booked transfers between named parties, bridge crossings with a shared reference, and who requested, approved or operated them.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.capital",
      "mcp": "trace_capital_movement",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.control",
      "description": "Read recorded ownership and authority up to three steps away, the wallets, funders and payees that connect several agents, and actors that only share a report.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.control",
      "mcp": "get_ownership_and_control",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.replay",
      "description": "Step through reported history, with what Aether had received by each time.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.replay",
      "mcp": "replay_financial_history",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.anomalies",
      "description": "Find values, timing and counterparties that differ from earlier reports. Signals are not evidence of fraud.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.anomalies",
      "mcp": "detect_financial_anomalies",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.propagation",
      "description": "Model how a price change, or the failure of one provider, could reach the subject through holdings, booked transfers and ownership. Give an instrument or an outage. A scenario, not a forecast.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.propagation",
      "mcp": "model_risk_propagation",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "financial.completeness",
      "description": "Check each source’s freshness, gaps, missing units and references. Omit the subject to check public sources.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/observability/mcp/intelligence",
      "owner": "agentic_observability",
      "cli": "aether access invoke financial.completeness",
      "mcp": "check_source_completeness",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "account.context",
      "description": "Read the authenticated account context.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/me",
      "owner": "tenancy",
      "cli": "aether account context",
      "mcp": "account_context",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "entities.list",
      "description": "Read a bounded tenant entity page; explicit offset uses stable ordering.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/entities",
      "owner": "identity",
      "cli": "aether entities list",
      "mcp": "entities_list",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "entities.get",
      "description": "Read one entity through the tenant identity API.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/entities/{entity_id}",
      "owner": "identity",
      "cli": "aether entities show",
      "mcp": "entities_get",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "entities.neighborhood",
      "description": "Read up to 50 one-hop neighbors of one tenant entity.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/entities/{entity_id}/neighborhood",
      "owner": "identity",
      "cli": "aether entities neighborhood",
      "mcp": "entities_neighborhood",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "agent_access.observed.list",
      "description": "Read observed third-party agent access inventory; records are not executable grants.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/capability-catalog",
      "owner": "agent_access_intelligence",
      "cli": "aether agents capabilities list",
      "mcp": "agent_access_capabilities_list",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "agent_access.observed.overview",
      "description": "Read a summary of observed third-party agent access.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/capability-catalog/overview",
      "owner": "agent_access_intelligence",
      "cli": "aether agents capabilities overview",
      "mcp": "agent_access_capabilities_overview",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "agent_access.observed.get",
      "description": "Read one observed third-party agent access record.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/capability-catalog/{capability_id}",
      "owner": "agent_access_intelligence",
      "cli": "aether agents capabilities show",
      "mcp": null,
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "agents.behavior",
      "description": "Read the evidence-qualified Agent360 behavior read model for one source-reported agent ref; not an identity resolution.",
      "operation": "query",
      "required_server_permission": "agent:manage",
      "api": "GET /v1/agent/agents/{agent_ref}/behavior",
      "owner": "agent_behavior",
      "cli": "aether agents behavior show",
      "mcp": "agents_behavior",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "agents.decision",
      "description": "Read one reconstructed agent decision with attribution, responsibility roles, and a labelled counterfactual.",
      "operation": "query",
      "required_server_permission": "agent:manage",
      "api": "GET /v1/agent/agents/{agent_ref}/decisions/{decision_id}",
      "owner": "agent_behavior",
      "cli": "aether agents decisions show",
      "mcp": "agents_decision",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "agents.choices",
      "description": "Read one pattern across the tenant’s own tracked agents: selection, instructions, corrections, dependencies, commitments or assignments; reported by agents, not verified, and withheld rates say why.",
      "operation": "query",
      "required_server_permission": "agent:manage",
      "api": "GET /v1/choice360/patterns/{about}",
      "owner": "agent_behavior",
      "cli": "aether agents choices show",
      "mcp": "agents_choices",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "agents.work",
      "description": "Find the agent runs behind one exact reference: a run, task, action, event, object, payment, agent, model or person; each run keeps its evidence and gaps, and several runs for one payment are ambiguous.",
      "operation": "query",
      "required_server_permission": "agent:manage",
      "api": "GET /v1/agent/agents/work",
      "owner": "agent_behavior",
      "cli": "aether agents work find",
      "mcp": "agents_work",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "experience360.frame.get",
      "description": "Read one governed 360 frame for a subject; slot status, evidence, and partial or unknown results are returned exactly as the server reports them.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/experience360/frames",
      "owner": "experience360_projection",
      "cli": "aether experience360 frame get",
      "mcp": null,
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "profile360.get",
      "description": "Read the full governed Profile360 frame for one entity: every slot with its server-reported state, per-slot freshness verdict, evidence and limitations.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/experience360/frames",
      "owner": "experience360_projection",
      "cli": "aether profile360 get",
      "mcp": "profile360_get",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "profile360.slot.get",
      "description": "Read up to 8 named Profile360 slots (for example risk_summary or value_summary) with evidence, without composing the whole frame.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/experience360/frames",
      "owner": "experience360_projection",
      "cli": "aether profile360 slots",
      "mcp": "profile360_slot_get",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "profile360.evidence.get",
      "description": "Read the evidence trace for a Profile360 frame or selected slots: evidence references, provenance, claim evidence, freshness and reason codes as reported by the server; slot content is omitted.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/experience360/frames",
      "owner": "experience360_projection",
      "cli": "aether profile360 evidence",
      "mcp": "profile360_evidence_get",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "profile360.search",
      "description": "Resolve exactly one known identifier (email, wallet, device, session, social or customer) to the canonical entity ID to open with profile360.get. The identifier is sent in the request body.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/profile/resolve",
      "owner": "identity_profile",
      "cli": "aether profile360 search",
      "mcp": "profile360_search",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "records.entity.get",
      "description": "Read the Entity Record (or Agent Record with subject_kind agent) for one subject: identity, relationships, communications, journeys, delegation, value, outcomes and risk sections composed from governed 360 frames, each slot with its server-reported state and evidence, plus activity split direct / delegated / downstream.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/profile/{entity_id}/record",
      "owner": "identity_records",
      "cli": "aether records entity",
      "mcp": "record_entity_get",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "records.relationship.get",
      "description": "Read the Relationship Record for a directed pair of entities: relationship graph, influence and risk sections composed from governed 360 frames, grants both ways and lineage attribution between them.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/relationships/{source_entity_id}/{target_entity_id}/record",
      "owner": "identity_records",
      "cli": "aether records relationship",
      "mcp": "record_relationship_get",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "governed.sources",
      "description": "Read the health of every source: each SDK app and provider connection with its state and last evidence time, plus readiness blocking reasons. Reports its own state and limitations.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/governed-reads/sources",
      "owner": "governed_reads",
      "cli": "aether governed sources",
      "mcp": "governed_sources",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "governed.connection",
      "description": "Read one provider connection and its health report. Credential references and configuration values are never returned (only config keys).",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/governed-reads/sources/{connection_id}",
      "owner": "governed_reads",
      "cli": "aether governed connection",
      "mcp": "governed_connection",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "governed.coverage",
      "description": "Read coverage gaps: per product 360 surface, the required slots missing and the authorities that could not be measured, plus readiness stages that are not ready.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/governed-reads/coverage",
      "owner": "governed_reads",
      "cli": "aether governed coverage",
      "mcp": "governed_coverage",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "governed.lineage",
      "description": "Traverse agent lineage: an agent's ancestors and direct children (sub-agents) from the persisted lineage fold, with its disclosure.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/governed-reads/lineage/agents/{agent_id}",
      "owner": "governed_reads",
      "cli": "aether governed lineage",
      "mcp": "governed_lineage",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "governed.graph_changes",
      "description": "Read graph changes for one subject from the mutation ledger: offset, operation, times and structural keys only (no fact properties), paged by ledger offset.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/governed-reads/graph/changes",
      "owner": "governed_reads",
      "cli": "aether governed graph-changes",
      "mcp": "governed_graph_changes",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "attribution.timeline",
      "description": "Read the WO-13 agent attribution timeline for a person across their agents (principal_entity_id) or for one agent (agent_entity_id): proven links, reported-but-unverified records, records near in time but not linked, and gaps, side by side. Read-only.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/observability/agent/correlation/timeline",
      "owner": "agent_correlation",
      "cli": "aether attribution timeline",
      "mcp": "attribution_timeline",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "attribution.task_chain",
      "description": "Read one agent task's evidence-graded correlation chain: the observations joined to it, each link's proof class, and explicit gaps. Read-only.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/observability/agent/correlation/tasks/{task_ref}/chain",
      "owner": "agent_correlation",
      "cli": "aether attribution chain",
      "mcp": "attribution_task_chain",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "attribution.findings",
      "description": "List suspicious-activity findings for this tenant, optionally for one person. A finding shows evidence and open competing hypotheses labelled unusual or unexplained, never a verdict. Opening and reviewing findings are not offered here.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/observability/agent/correlation/findings",
      "owner": "agent_correlation",
      "cli": "aether attribution findings",
      "mcp": "attribution_findings_list",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "attribution.finding",
      "description": "Read one suspicious-activity finding: its observations with evidence, competing hypotheses, proven actions, gaps and any reviewer conclusions. Read-only.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/observability/agent/correlation/findings/{finding_id}",
      "owner": "agent_correlation",
      "cli": "aether attribution finding",
      "mcp": "attribution_finding_get",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "origins.explain",
      "description": "Explain one request's origin: who started it, how it ran, which model produced it, how it entered the application and what it changed. Every field carries its own evidence state (confirmed, reported, candidate, conflicting, unknown or withheld) and the chain lists its gaps. Read-only.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/observability/agent/origins/requests/{request_ref}/explain",
      "owner": "agent_correlation",
      "cli": "aether origins explain",
      "mcp": "origin_explain",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "origins.coverage",
      "description": "Origin coverage for a window of at most 31 days (default 7): per hop, how many requests have each evidence state, plus requests with no initiation, unknown users, children with no model of their own, replayed receipts and unrecognized client labels. Read-only.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/observability/agent/origins/coverage",
      "owner": "agent_correlation",
      "cli": "aether origins coverage",
      "mcp": "origin_coverage",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "communications.observations",
      "description": "List observed agent ↔ agent messages (WO-15) by run, sender, channel or transport: metadata, decode state and language, never the body. Read-only.",
      "operation": "query",
      "required_server_permission": "agent_behavior",
      "api": "GET /v1/agent-communications/observations",
      "owner": "agent_communication",
      "cli": "aether communications list",
      "mcp": "agent_communications_list",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "communications.observation",
      "description": "Read one observed agent message's metadata record, never the body. Read-only.",
      "operation": "query",
      "required_server_permission": "agent_behavior",
      "api": "GET /v1/agent-communications/observations/{observation_id}",
      "owner": "agent_communication",
      "cli": "aether communications get",
      "mcp": "agent_communication_get",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "communications.message",
      "description": "Read the Communication 360 detail of one agent message: resolved ends, layers, structural fingerprint and interpretations, without the body or translation. Read-only.",
      "operation": "query",
      "required_server_permission": "agent_behavior",
      "api": "GET /v1/agent-communications/observations/{observation_id}/detail",
      "owner": "agent_communication",
      "cli": "aether communications message",
      "mcp": "agent_communication_message",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "communications.contacts",
      "description": "Read the Agent 360 communication view for one canonical Agent: peers, channels, decode states, tool calls, contact assessments and swarms. Read-only.",
      "operation": "query",
      "required_server_permission": "agent_behavior",
      "api": "GET /v1/agent-communications/agents/{agent_entity_id}/contacts",
      "owner": "agent_communication",
      "cli": "aether communications contacts",
      "mcp": "agent_communication_contacts",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "communications.run",
      "description": "Read the Execution 360 communication view for one run: messages and tool calls in event-time order. Read-only.",
      "operation": "query",
      "required_server_permission": "agent_behavior",
      "api": "GET /v1/agent-communications/runs/{run_id}",
      "owner": "agent_communication",
      "cli": "aether communications run",
      "mcp": "agent_communication_run",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "communications.analysis",
      "description": "Read the latest structural communication analysis: run trees, swarms, payload clusters and dark channels, as labelled interpretations. Running an analysis is not offered here.",
      "operation": "query",
      "required_server_permission": "agent_behavior",
      "api": "GET /v1/agent-communications/analysis",
      "owner": "agent_communication",
      "cli": "aether communications analysis",
      "mcp": "agent_communication_analysis",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "communications.interpretations",
      "description": "List agent communication interpretations with method, confidence, evidence refs and review state. Reviewing is not offered here.",
      "operation": "query",
      "required_server_permission": "agent_behavior",
      "api": "GET /v1/agent-communications/interpretations",
      "owner": "agent_communication",
      "cli": "aether communications interpretations",
      "mcp": "agent_communication_interpretations",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "usage.summary",
      "description": "Read the current non-billable Access Kit interaction count.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/billing/usage/summary",
      "owner": "billing_usage",
      "cli": "aether usage summary",
      "mcp": "usage_summary",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "ads.sources",
      "description": "Read the connected ad sources: family, masked account (last four characters), state, health and sync times. Names, connector IDs, configuration and secret state are never returned; non-ad sources are excluded.",
      "operation": "query",
      "required_server_permission": "campaign:read",
      "api": "GET /v1/campaign-sources/overview",
      "owner": "campaign",
      "cli": "aether ads sources",
      "mcp": "ads_sources",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "campaigns.list",
      "description": "List campaigns, oldest first, with cursor paging and optional status and channel filters. Returns identity, channel, status, origin, dates, budget and UTM parameters; never the tenant or free-form properties.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/campaigns",
      "owner": "campaign",
      "cli": "aether campaigns list",
      "mcp": "campaigns_list",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "campaigns.show",
      "description": "Read one campaign's Campaign 360 frame limited to its identity, source classification and signal sources, each with its own state, evidence and limitations. Conversions, journeys and attribution are not offered.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/experience360/frames",
      "owner": "experience360",
      "cli": "aether campaigns show",
      "mcp": "campaigns_show",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "campaigns.web3",
      "description": "Read a campaign's verified on-chain results: connected, active and converting wallets, bridges, transfers, swaps, mints and stakes, priced volume, and what was excluded and why. Counts only actions the workspace approved and a chain confirmed. Read-only.",
      "operation": "query",
      "required_server_permission": "campaign:read",
      "api": "GET /v1/campaigns/{campaign_id}/web3",
      "owner": "campaign",
      "cli": "aether campaigns web3",
      "mcp": "campaigns_web3",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "campaigns.web3_finance",
      "description": "Read what a campaign's wallets did after their first verified action: reported payments, receipts and the agents they paid. Uses recorded wallet links and people who consented to financial activity; the rest are only counted. A sequence in time, never proof the campaign caused it. Read-only.",
      "operation": "query",
      "required_server_permission": "campaign:read",
      "api": "GET /v1/campaigns/{campaign_id}/web3/finance",
      "owner": "campaign",
      "cli": "aether campaigns web3-finance",
      "mcp": "campaigns_web3_finance",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "visibility.overview",
      "description": "Read the stored AI visibility overview: synthetic probe results (question sets, claims, cited sources, agents), first-party AI referrals, site checks and gaps, each with its state and a label for what kind of evidence it is. Never starts a probe run.",
      "operation": "query",
      "required_server_permission": "analytics",
      "api": "GET /v1/ai-visibility/overview",
      "owner": "ai_visibility",
      "cli": "aether visibility overview",
      "mcp": "visibility_overview",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "visibility.gaps",
      "description": "Read the AI visibility gaps for one question set from its latest completed probe run, site checks and listings. Never starts a probe run.",
      "operation": "query",
      "required_server_permission": "analytics",
      "api": "GET /v1/ai-visibility/gaps",
      "owner": "ai_visibility",
      "cli": "aether visibility gaps",
      "mcp": "visibility_gaps",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "executions.explain",
      "description": "Explain one action in one run: its model-call attempts in retry order (requested and served model, where it ran, status, cost), the agent's creator, owner, operator and parent, the grant it ran under and the gaps. Every field is graded observed, declared or unavailable; cost_total is null unless every attempt has an observed cost in one currency. Read-only.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/executions/{action_id}/explain",
      "owner": "agent_runtime",
      "cli": "aether executions explain",
      "mcp": "execution_explain",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "devices.list",
      "description": "List your own registered app installations with platform, app version, the roles each played in the window and its last evidence time, plus coverage over non-revoked installations. Never returns device names or push tokens. Read-only.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/devices",
      "owner": "agent_runtime",
      "cli": "aether devices list",
      "mcp": "devices_list",
      "delegated": true,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "attribution.explain_conversion",
      "description": "Explain one attributed conversion: every credit on its active run (this campaign's and others'), its gross, net, refund and chargeback money, and the exact agent proof joined through the tenant's account binding. Never starts a run.",
      "operation": "query",
      "required_server_permission": "campaign:read",
      "api": "GET /v1/campaigns/{campaign_id}/attribution/conversions/{conversion_id}",
      "owner": "campaign",
      "cli": "aether attribution explain",
      "mcp": "attribution_explain_conversion",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "attribution.conversions",
      "description": "List conversions with an active attribution credit for a campaign, oldest first, with a cursor bound to the filters and data snapshot.",
      "operation": "query",
      "required_server_permission": "campaign:read",
      "api": "GET /v1/campaigns/{campaign_id}/attribution/conversions",
      "owner": "campaign",
      "cli": "aether attribution conversions",
      "mcp": "attribution_conversions",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "attribution.campaign_graph",
      "description": "Read the four-layer attribution graph (H2H, H2A, A2H, A2A) around a conversion or a campaign's credited touchpoints, bounded by depth, nodes and edges, with a resumable cursor. With focus, also explain one event, one link or campaign:<id>: its links in order, every path from the conversion, every other possible source and where the view stops. Excluded edges are shown but not counted.",
      "operation": "query",
      "required_server_permission": "campaign:read",
      "api": "POST /v1/campaigns/{campaign_id}/graph",
      "owner": "campaign",
      "cli": "aether attribution graph",
      "mcp": "attribution_campaign_graph",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "attribution.coverage",
      "description": "Read a campaign's attribution coverage: spend coverage, gross and net ROAS under Campaign 360's rules, attributed conversion and credit counts, and agent proof counts, each with a state and reason. Never starts a run.",
      "operation": "query",
      "required_server_permission": "campaign:read",
      "api": "GET /v1/campaigns/{campaign_id}/attribution/coverage",
      "owner": "campaign",
      "cli": "aether attribution coverage",
      "mcp": "attribution_coverage",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "trading.activity",
      "description": "Read a person's or agent's recent reported trading activity (up to 50 observations as actor, owner or principal): kind, mode, market family, route platforms and outcome. Rows whose consent no longer holds are suppressed; state unavailable is not empty.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/profile/{entity_id}/trading-activity",
      "owner": "trading_observability",
      "cli": "aether trading activity",
      "mcp": "trading_activity",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "trading.agent",
      "description": "Read an agent's trading profile: reported decisions with their gates and review state, strategies, desk roles, the principals it acts for and the platforms its routes touched. Observation only; Aether never executes.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/profile/{entity_id}/agent/trading",
      "owner": "trading_observability",
      "cli": "aether trading agent",
      "mcp": "trading_agent",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "trading.reconciliation",
      "description": "Reconcile an entity's reported orders with their reported fills over an optional window (from, to; optional portfolio): quantity against filled, fees by asset, the broker-held protective stop and its order ID, and named issues such as overfilled, fills short of a filled status, missing protection and fills naming no reported order. Modes are never summed; amounts are as reported.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/profile/{entity_id}/trading-reconciliation",
      "owner": "trading_observability",
      "cli": "aether trading reconciliation",
      "mcp": "trading_reconciliation",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "trading.coverage",
      "description": "Read trading observation coverage per provider over a window of 1 to 90 days: accepted, duplicate, conflict, consent-denied and invalid counts, missing actor evidence, unknown and ambiguous route steps, each rate with its numerator and denominator, data age and platform label feed states.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/observability/external-accounts/trading-observations/coverage",
      "owner": "trading_observability",
      "cli": "aether trading coverage",
      "mcp": "trading_coverage",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "trading.platforms",
      "description": "Search the trading platform labels visible to this tenant (the built-in registry, the tenant registry, granted Dune labels) by name, alias or hostname, with each label source's state. A label identifies a platform; it creates no trade, integration or ownership claim.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "GET /v1/web3/trading-platforms",
      "owner": "trading_observability",
      "cli": "aether trading platforms",
      "mcp": "trading_platforms",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    },
    {
      "id": "trading.classify",
      "description": "Classify one route step or a route of up to 16 steps against the visible platform labels. Each step is named by exactly one of platform_id, hostname or chain_id plus contract_address, and comes back known, unknown or ambiguous with its sources. Changes nothing.",
      "operation": "query",
      "required_server_permission": "read",
      "api": "POST /v1/web3/classify/trading-platform",
      "owner": "trading_observability",
      "cli": "aether trading classify",
      "mcp": "trading_classify",
      "delegated": false,
      "mcp_invoke": "access_invoke_read",
      "authorization": "server_decides_per_request"
    }
  ],
  "harnesses": [
    {
      "id": "claude_code",
      "name": "Claude Code",
      "vendor": "Anthropic",
      "kind": "cli",
      "status": "conformant",
      "transport": "hosted",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "shell",
        "snippet": "claude mcp add --transport http aether {{MCP_URL}} --header \"Authorization: Bearer $AETHER_API_KEY\""
      },
      "stdio": {
        "format": "shell",
        "snippet": "claude mcp add --transport stdio aether --env AETHER_API_KEY=$AETHER_API_KEY -- npx -y -p @olympuslabs/aether-access-kit aether-mcp"
      },
      "note": null,
      "doc_url": "https://code.claude.com/docs/en/mcp"
    },
    {
      "id": "claude_desktop",
      "name": "Claude (desktop and web)",
      "vendor": "Anthropic",
      "kind": "desktop",
      "status": "conformant",
      "transport": "hosted",
      "auth": "oauth",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "ui",
        "snippet": "Settings → Connectors → Add custom connector (Team/Enterprise: Organization settings → Connectors) → URL {{MCP_URL}}. Authentication: sign in (OAuth, access_kit:read), or add a request header Authorization: Bearer <your Aether API key>. Connections come from Anthropic's cloud over public HTTPS on port 443."
      },
      "stdio": {
        "format": "json",
        "path": "claude_desktop_config.json (Settings → Developer → Edit Config)",
        "snippet": {
          "mcpServers": {
            "aether": {
              "command": "npx",
              "args": [
                "-y",
                "-p",
                "@olympuslabs/aether-access-kit",
                "aether-mcp"
              ],
              "env": {
                "AETHER_API_URL": "{{API_URL}}",
                "AETHER_API_KEY": "<your Aether API key>"
              },
              "availability": "pending_npm_release"
            }
          }
        }
      },
      "note": null,
      "doc_url": "https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors-using-remote-mcp"
    },
    {
      "id": "chatgpt",
      "name": "ChatGPT (connectors)",
      "vendor": "OpenAI",
      "kind": "web_connector",
      "status": "conformant",
      "transport": "hosted",
      "auth": "oauth",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "ui",
        "snippet": "Developer mode: chatgpt.com/plugins → + → Add custom MCP server → Server URL {{MCP_URL}}, authentication OAuth (static headers are not offered)."
      },
      "stdio": null,
      "note": null,
      "doc_url": "https://developers.openai.com/api/docs/guides/developer-mode"
    },
    {
      "id": "openai_responses",
      "name": "OpenAI Responses API (remote MCP tool)",
      "vendor": "OpenAI",
      "kind": "api",
      "status": "conformant",
      "transport": "hosted",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "json",
        "snippet": {
          "tools": [
            {
              "type": "mcp",
              "server_label": "aether",
              "server_url": "{{MCP_URL}}",
              "authorization": "<your Aether API key>",
              "require_approval": "never"
            }
          ]
        }
      },
      "stdio": null,
      "note": "authorization is sent as the bearer on every request and is not stored by the API.",
      "doc_url": "https://developers.openai.com/api/docs/guides/tools-connectors-mcp"
    },
    {
      "id": "codex_cli",
      "name": "Codex CLI",
      "vendor": "OpenAI",
      "kind": "cli",
      "status": "conformant",
      "transport": "hosted",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "toml",
        "path": "~/.codex/config.toml",
        "snippet": "[mcp_servers.aether]\nurl = \"{{MCP_URL}}\"\nbearer_token_env_var = \"AETHER_API_KEY\""
      },
      "stdio": {
        "format": "toml",
        "path": "~/.codex/config.toml",
        "snippet": "[mcp_servers.aether]\ncommand = \"npx\"\nargs = [\"-y\", \"-p\", \"@olympuslabs/aether-access-kit\", \"aether-mcp\"]\nenv = { AETHER_API_KEY = \"<your Aether API key>\" }"
      },
      "note": null,
      "doc_url": "https://learn.chatgpt.com/docs/config-file/config-reference"
    },
    {
      "id": "gemini_cli",
      "name": "Gemini CLI",
      "vendor": "Google",
      "kind": "cli",
      "status": "conformant",
      "transport": "hosted",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "json",
        "path": "~/.gemini/settings.json",
        "snippet": {
          "mcpServers": {
            "aether": {
              "httpUrl": "{{MCP_URL}}",
              "headers": {
                "Authorization": "Bearer $AETHER_API_KEY"
              }
            }
          }
        }
      },
      "stdio": {
        "format": "json",
        "path": "~/.gemini/settings.json",
        "snippet": {
          "mcpServers": {
            "aether": {
              "command": "npx",
              "args": [
                "-y",
                "-p",
                "@olympuslabs/aether-access-kit",
                "aether-mcp"
              ],
              "env": {
                "AETHER_API_URL": "{{API_URL}}",
                "AETHER_API_KEY": "<your Aether API key>"
              },
              "availability": "pending_npm_release"
            }
          }
        }
      },
      "note": null,
      "doc_url": "https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md"
    },
    {
      "id": "gemini_custom",
      "name": "Gemini API (custom agent with an MCP client)",
      "vendor": "Google",
      "kind": "api",
      "status": "conformant",
      "transport": "hosted",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "text",
        "snippet": "Open an MCP client session to {{MCP_URL}} with header Authorization: Bearer <key> (Streamable HTTP), then pass the session to the Gemini SDK as a tool."
      },
      "stdio": null,
      "note": null,
      "doc_url": "https://ai.google.dev/gemini-api/docs/function-calling#mcp"
    },
    {
      "id": "copilot_vscode",
      "name": "GitHub Copilot in VS Code",
      "vendor": "Microsoft / GitHub",
      "kind": "ide",
      "status": "conformant",
      "transport": "hosted",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "json",
        "path": ".mcp.json (workspace) or ~/.copilot/mcp-config.json",
        "snippet": {
          "mcpServers": {
            "aether": {
              "type": "http",
              "url": "{{MCP_URL}}",
              "headers": {
                "Authorization": "Bearer ${AETHER_API_KEY}"
              }
            }
          }
        }
      },
      "stdio": {
        "format": "json",
        "path": ".mcp.json",
        "snippet": {
          "mcpServers": {
            "aether": {
              "type": "stdio",
              "command": "npx",
              "args": [
                "-y",
                "-p",
                "@olympuslabs/aether-access-kit",
                "aether-mcp"
              ],
              "env": {
                "AETHER_API_URL": "{{API_URL}}",
                "AETHER_API_KEY": "<your Aether API key>"
              },
              "availability": "pending_npm_release"
            }
          }
        }
      },
      "note": "The editor-managed .vscode/mcp.json (servers) form is deprecated.",
      "doc_url": "https://code.visualstudio.com/docs/agents/reference/mcp-configuration"
    },
    {
      "id": "copilot_studio",
      "name": "Microsoft Copilot Studio",
      "vendor": "Microsoft",
      "kind": "web_connector",
      "status": "conformant",
      "transport": "hosted",
      "auth": "header_api_key",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "ui",
        "snippet": "Agent → Tools → Add a tool → New tool → Model Context Protocol. Server URL {{MCP_URL}} (Copilot Studio uses Streamable HTTP). Authentication: API key, Type Header, header name X-API-Key, value your Aether API key (no Bearer prefix). When hosted OAuth is enabled, OAuth 2.0 dynamic discovery also works."
      },
      "stdio": null,
      "note": null,
      "doc_url": "https://learn.microsoft.com/en-us/microsoft-copilot-studio/agent-extend-action-mcp"
    },
    {
      "id": "grok_api",
      "name": "Grok (xAI API remote MCP tools)",
      "vendor": "xAI",
      "kind": "api",
      "status": "conformant",
      "transport": "hosted",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "json",
        "snippet": {
          "tools": [
            {
              "type": "mcp",
              "server_label": "aether",
              "server_url": "{{MCP_URL}}",
              "headers": {
                "Authorization": "Bearer <your Aether API key>"
              }
            }
          ]
        }
      },
      "stdio": null,
      "note": "The headers object is used so the Bearer prefix is explicit; the native SDK calls it extra_headers.",
      "doc_url": "https://docs.x.ai/docs/guides/tools/remote-mcp-tools"
    },
    {
      "id": "muse",
      "name": "Muse agent harness",
      "vendor": "Muse",
      "kind": "cli",
      "status": "documented",
      "transport": "stdio",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "text",
        "snippet": "Register an MCP server named aether in the harness config: Streamable HTTP URL {{MCP_URL}} with header Authorization: Bearer <key>, or the local stdio command below."
      },
      "stdio": {
        "format": "json",
        "snippet": {
          "aether": {
            "command": "npx",
            "args": [
              "-y",
              "-p",
              "@olympuslabs/aether-access-kit",
              "aether-mcp"
            ],
            "env": {
              "AETHER_API_URL": "{{API_URL}}",
              "AETHER_API_KEY": "<your Aether API key>"
            },
            "availability": "pending_npm_release"
          }
        }
      },
      "note": null,
      "doc_url": null
    },
    {
      "id": "cursor",
      "name": "Cursor",
      "vendor": "Anysphere",
      "kind": "ide",
      "status": "conformant",
      "transport": "hosted",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "json",
        "path": "~/.cursor/mcp.json (project: .cursor/mcp.json)",
        "snippet": {
          "mcpServers": {
            "aether": {
              "url": "{{MCP_URL}}",
              "headers": {
                "Authorization": "Bearer ${env:AETHER_API_KEY}"
              }
            }
          }
        }
      },
      "stdio": {
        "format": "json",
        "path": "~/.cursor/mcp.json",
        "snippet": {
          "mcpServers": {
            "aether": {
              "command": "npx",
              "args": [
                "-y",
                "-p",
                "@olympuslabs/aether-access-kit",
                "aether-mcp"
              ],
              "env": {
                "AETHER_API_URL": "{{API_URL}}",
                "AETHER_API_KEY": "<your Aether API key>"
              },
              "availability": "pending_npm_release"
            }
          }
        }
      },
      "note": "Cursor resolves ${env:AETHER_API_KEY} from your environment.",
      "doc_url": "https://cursor.com/docs/context/mcp"
    },
    {
      "id": "devin_windsurf",
      "name": "Devin (formerly Windsurf)",
      "vendor": "Cognition",
      "kind": "ide",
      "status": "conformant",
      "transport": "hosted",
      "auth": "bearer",
      "protocol_versions": [
        "2026-07-28",
        "2025-11-25",
        "2025-06-18",
        "2025-03-26"
      ],
      "setup": {
        "format": "json",
        "path": "~/.config/devin/mcp_config.json (project: .devin/mcp_config.json)",
        "snippet": {
          "mcpServers": {
            "aether": {
              "url": "{{MCP_URL}}",
              "transport": "http",
              "headers": {
                "Authorization": "Bearer <your Aether API key>"
              }
            }
          }
        }
      },
      "stdio": {
        "format": "json",
        "path": "~/.config/devin/mcp_config.json",
        "snippet": {
          "mcpServers": {
            "aether": {
              "command": "npx",
              "args": [
                "-y",
                "-p",
                "@olympuslabs/aether-access-kit",
                "aether-mcp"
              ],
              "env": {
                "AETHER_API_URL": "{{API_URL}}",
                "AETHER_API_KEY": "<your Aether API key>"
              },
              "availability": "pending_npm_release"
            }
          }
        }
      },
      "note": null,
      "doc_url": "https://docs.devin.ai/desktop/cascade/mcp"
    }
  ]
} as const;

export type AgentCatalog = typeof AGENT_CATALOG;
export type AgentHarness = AgentCatalog['harnesses'][number];

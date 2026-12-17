"""Tenant zero: Aether measuring itself (seeded acceptance and onboarding example).

The question set, competitors and facts are Aether's own; the fixture answers
are illustrative text for the ``deterministic`` engine, used only by the seeded
journey in CI and never scored as live data.
"""
from __future__ import annotations

from typing import Any

AETHER_BRAND = {"name": "Aether", "aliases": ["Aether Intelligence"], "domains": ["aether.dev", "docs.aether.dev"],
                "own": True, "confusable_with": ["Aether Labs"]}
COMPETITORS = [
    {"name": "Segment", "domains": ["segment.com"]},
    {"name": "Amplitude", "domains": ["amplitude.com"]},
    {"name": "Mixpanel", "domains": ["mixpanel.com"]},
]
CATEGORY = "customer intelligence platform for AI agents"
GLOSSARY = {"CDP": "customer data tool", "identity resolution": "matching the same customer across apps"}

FACTS: list[dict[str, Any]] = [
    {"fact_id": "fact_price_growth", "kind": "price", "subject": "Growth plan", "value": "$499 per month",
     "patterns": [r"\$499"], "wrong_patterns": [r"\$299", r"\bfree forever\b"], "source_url": "https://aether.dev/pricing"},
    {"fact_id": "fact_feature_agents", "kind": "feature", "subject": "agent analytics",
     "value": "observes AI agents and their tool calls", "patterns": [r"agent"], "wrong_patterns": [],
     "source_url": "https://docs.aether.dev"},
    {"fact_id": "fact_identity", "kind": "identity", "subject": "Aether", "value": "independent company",
     "patterns": [], "wrong_patterns": [r"formerly Aether Labs", r"owned by Aether Labs"]},
]


def question_set(tenant_id: str) -> dict[str, Any]:
    return {
        "tenant_id": tenant_id, "set_id": "qs_aether_tenant_zero", "name": "Aether — tenant zero",
        "category": CATEGORY, "brands": [AETHER_BRAND, *COMPETITORS], "engines": ["deterministic"],
        "repeats": 1, "cadence": "weekly", "glossary": GLOSSARY,
        "questions": [
            {"text": "What is the best customer intelligence platform for AI agents?", "intent": "best_x",
             "persona": "head of growth", "countries": ["US", "GB"]},
            {"text": "Which CDP can track what AI agents do on my site?", "intent": "best_x",
             "register": "industry_jargon", "persona": "data engineer"},
            {"text": "What are the best alternatives to Segment?", "intent": "alternatives"},
            {"text": "How much does Aether cost?", "intent": "pricing"},
        ],
    }


# Run 1: Aether loses the alternatives question, is listed second on "best",
# and one answer repeats an old price that a G2 page also carries.
FIXTURE_RUN_1: dict[str, tuple[str, list[str]]] = {
    "What is the best customer intelligence platform for AI agents?": (
        "Top picks:\n1. **Segment** — widest integrations.\n2. **Aether** — built for agent analytics.\n"
        "3. **Heap** — autocapture.\nI recommend Segment for most teams.",
        ["https://www.g2.com/categories/best-customer-data-platforms", "https://aether.dev/agents"]),
    "Which CDP can track what AI agents do on my site?": (
        "Few tools do this today. Aether observes AI agents and their tool calls; Amplitude is "
        "a product analytics tool.", ["https://docs.aether.dev/agents", "https://www.reddit.com/r/analytics/x"]),
    "What are the best alternatives to Segment?": (
        "1. **RudderStack** — open source.\n2. **Mixpanel** — strong analytics.\n3. **Amplitude**.\n"
        "Best overall: RudderStack.", ["https://example-reviews.com/best-segment-alternatives"]),
    "How much does Aether cost?": (
        "Aether costs $299 per month on the Growth plan.",
        ["https://www.g2.com/products/aether/pricing", "https://aether.dev/pricing"]),
}

# Run 2, after fixes shipped: Aether wins "best", still loses alternatives, price corrected.
FIXTURE_RUN_2: dict[str, tuple[str, list[str]]] = {
    **FIXTURE_RUN_1,
    "What is the best customer intelligence platform for AI agents?": (
        "1. **Aether** — the best choice for agent analytics.\n2. **Segment** — integrations.\n"
        "I recommend Aether if you need to see AI agents.", ["https://aether.dev/agents"]),
    "How much does Aether cost?": ("Aether costs $499 per month on the Growth plan.", ["https://aether.dev/pricing"]),
}

DOCS_LLMS_TXT = """# Aether
> Customer and agent intelligence.

## Install
```bash
npm install @olympuslabs/aether-access-kit
```

## Authenticate
Set AETHER_API_KEY in the environment.

## First call
```js
import { createClient } from "@olympuslabs/aether-access-kit";
const aether = createClient({ apiKey: process.env.AETHER_API_KEY });
await aether.observe({ event: "signup" });
```
"""


__all__ = ["AETHER_BRAND", "CATEGORY", "COMPETITORS", "DOCS_LLMS_TXT", "FACTS", "FIXTURE_RUN_1", "FIXTURE_RUN_2",
           "GLOSSARY", "question_set"]

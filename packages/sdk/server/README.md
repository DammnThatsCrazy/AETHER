# @olympuslabs/aether-server

Aether Server SDK for Node.js. It sends server-side observations to Aether's
canonical ingestion endpoint (`POST /v1/batch`) with batching, retries, consent
gating, sensitive-field scrubbing and per-event idempotency.

> Alpha (`0.1.0-alpha.0`). Pin the exact version until 1.0.

## Install

```bash
npm install @olympuslabs/aether-server@0.1.0-alpha.0
```

Requires Node.js 18 or later.

## Quick start

```ts
import { AetherServerSDK } from '@olympuslabs/aether-server';

// Server-side only: the write key is a secret. Never ship it to a browser or app.
const aether = new AetherServerSDK({
  writeKey: process.env.AETHER_WRITE_KEY!,
  // order_completed requires the `commerce` purpose (see the event registry);
  // grant only purposes you have actually collected consent for.
  consent: { analytics: true, commerce: true },
  application: { name: 'checkout-api', environment: 'production' },
});

aether.track({
  type: 'order_completed',
  userId: 'usr_4f21a9',
  properties: { orderId: 'ord_1029', total: 49.0, currency: 'USD' },
});

// Flush buffered events before the process exits.
process.on('SIGTERM', async () => {
  await aether.shutdown();
  process.exit(0);
});
```

Each event gets a stable `id` (generated if you don't supply one). Retries reuse
it, so the backend de-duplicates instead of double-counting.

## Delivery

Events are buffered in memory and sent in batches (`flushAt`, default 100;
`flushInterval`, default 5000 ms). Every event keeps its `id` across retries,
so a resend is de-duplicated by the backend rather than double-counted.

What survives a crash depends on where you run:

| Hosting model | Guarantee | Configure |
|---|---|---|
| Long-running Node server (VM, bare metal) | In-memory by default: events not yet sent are lost if the process dies. With a spool, they are replayed on the next start. | `spoolPath` on local disk that persists, e.g. `/var/lib/myapp/aether-spool.jsonl` |
| ECS / Fargate, Kubernetes | Container disk is discarded on restart, so a spool only helps on a mounted volume. | `spoolPath` on an EFS / persistent volume mount; call `await aether.shutdown()` on `SIGTERM` |
| AWS Lambda and other serverless | No durable local disk: the instance can be recycled at any time. The SDK warns if you configure a spool here. | Don't rely on a spool; `await aether.flush()` before each handler returns |
| Scripts, cron jobs | In-memory | `await aether.shutdown()` before exit |

```ts
const aether = new AetherServerSDK({
  writeKey: process.env.AETHER_WRITE_KEY!,
  spoolPath: '/mnt/aether/spool.jsonl', // enables the durable disk queue
  maxSpoolBytes: 5 * 1024 * 1024,       // default; new events are rejected (onSpoolDrop) past this
});
```

Setting `spoolPath` turns on the durable queue. `durable: true` without a
`spoolPath` throws: the SDK does not fall back to the OS temp directory,
because that directory is usually discarded on exactly the restarts a spool is
meant to survive.

## Agent and crawler evidence

AI agents and crawlers that never run JavaScript are invisible to the browser
SDK. Forward what your server saw on the incoming request and Aether can
verify them:

```ts
import { captureRequestEvidence } from '@olympuslabs/aether-server';

aether.track({
  type: 'page',
  properties: { path: req.url },
  context: { requestEvidence: captureRequestEvidence(req) },
});
```

`captureRequestEvidence` accepts a Node `IncomingMessage` (Express, Fastify,
Next.js pages API) or a Fetch API `Request` (route handlers, Workers, Bun,
Deno). It reads only the user-agent, client IP, method, host, path, query and
the three HTTP Message Signature headers (`Signature`, `Signature-Input`,
`Signature-Agent`): never bodies, cookies or authorization headers.

Aether checks a declared agent user-agent against the provider's published IP
ranges and verifies Web Bot Auth (RFC 9421) signatures, then discards the raw
values: the client IP and signature headers are not stored. Evidence your
server forwarded is labelled as observed by your server.

Pass `clientIp` if your framework has already resolved it (for example Express
`req.ip` with `trust proxy`). Set `trustForwardedFor: true` only behind a proxy
you control; otherwise any client can choose the IP Aether checks.

## MCP and A2A caller identity

If your server is an MCP server or an A2A agent, tell Aether who is calling:

```ts
import { captureMcpClientIdentity, captureA2aCallerIdentity } from '@olympuslabs/aether-server';

// MCP tool handler: `extra.authInfo` is set only after your auth middleware
// verified the bearer token.
aether.track({
  type: 'agent_tool_called',
  context: { agentProtocol: captureMcpClientIdentity({
    clientInfo: server.getClientVersion(),
    authInfo: extra.authInfo,
  }) },
});

// A2A: after your server authenticated the caller against your Agent Card.
aether.track({
  type: 'agent_task_received',
  context: { agentProtocol: captureA2aCallerIdentity({
    agentCard: callerCard,
    authenticated: true,
    cardSignatureVerified: false,
    authScheme: 'oauth2',
  }) },
});
```

Tokens are never sent. The OAuth subject (the user who authorized the client)
is SHA-256-hashed before it leaves your server, and only identity fields of an
Agent Card are kept. A client your server authenticated is graded
`server_observed`; `clientInfo` or an Agent Card alone is `declared`.

## Report where agent work comes from

`OriginReporter` reports a task from its start to what it changed: who started
it, each agent that worked on it, which model answered, every request and its
result. Wrap the request; the record is made for you.

```ts
import { AETHER_API, OriginReporter } from '@olympuslabs/aether-server';

const origins = new OriginReporter({
  endpoint: 'https://api.example.com',
  apiKey: process.env.AETHER_API_KEY!,
  namespace: 'shop-bot/prod-1',        // this installation, and no other
  spoolFile: '/var/lib/shop-bot/origins.jsonl', // one file per process
});

const run = origins.start({ issuer: 'https://idp.example.com', producer: 'shop-bot', triggerKind: 'schedule', agent: 'buyer' });
const askedBy = run.model({ actionId: 'a1', invocationId: 'i1', requestedModel: 'model-a', servedModel: answer.model });
const { value, entry } = await run.call({ destination: 'shop', protocol: 'https', askedBy },
  (requestId) => fetch(url, { method: 'POST', headers: { 'X-Correlation-ID': requestId } }));
run.effect(entry, { resourceNamespace: 'shop:orders', objectId: 'o-1', result: 'created' });

await origins.flush();   // call it on a timer and before you exit
origins.health();        // { sent, waiting, refused, dropped }
```

- **Another agent in the same process:** `run.child({ agent: 'reviewer' })`. In
  another process, pass it `run.context` and call `origins.join(context, …)`.
- **An MCP tool or the Access Kit:** give `run.call` the tool call. For a request
  to Aether itself use `destination: AETHER_API`; the receipt in the answer is
  attached, and it is what makes the caller `confirmed`.
- **A second try:** pass `attempt: 2`. Each try is its own record.
- Reports that cannot be sent wait in order, up to 10,000. Sending one twice
  changes nothing. Past that the oldest is dropped and `dropped` counts it.
- An effect is your application's own word. It becomes confirmed only when the
  system holding the object reports it.
- No prompts, answers, arguments or error texts are taken.

Python has the same reporter: `from aether_agentic import OriginReporter`. A
client without a reporter shows as `silent` in
`GET /v1/observability/agent/origins/coverage`.

## Consent

Purposes are the canonical set from `@olympuslabs/aether-shared/consent`.
Explicit-opt-in purposes (`credit`, `location`, `financial_activity`,
`economic_observability`, `cross_chain_observability`, `fraud_prevention`) are
never granted implicitly; set them only after you have collected that consent.

## License

Apache-2.0. See [LICENSE](LICENSE).

## Read financial evidence from MCP

Use `mapFinancialPage(feed, data, scope)` for a reviewed JSON mapping or
`pullFinancialMcp(session, feed, scope, args)` for an authorized read-only
MCP tool. The scope contains `tenantId` and approved actor aliases under
`subjects`. Send decimal strings for private values. Map public data without
actors. Review the returned records before calling
`submitFinancialReports(records, tenantId, authenticatedPost)`.

Run `node ../python/examples/mcp/node-feed.mjs` from this package with
Node 24+ for an offline round trip. To use the fixed history adapters or
manage a checkpoint from Node, install the Python starter and use
`runFinancialWorkflow({ starterRoot, plan, python, mode: 'check' })`.
Provide trusted paths. The helper launches the local driver without a shell.
List a metric in `optional_metrics` when a source may leave it empty. For a
checkpoint, pass `corrections: true` in `history` to submit reviewed source
changes as linked reports, or `mode: 'accept-schema'` after reviewing a changed
schema. Use the [integration guide](../../../docs/product/public/developers/mcp-feeds.md)
for history, monitoring and explicit submission. Provider access stays local.

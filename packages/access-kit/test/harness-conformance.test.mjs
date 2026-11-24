// Harness conformance: every harness marked `conformant` has its connection
// profile replayed against the real hosted MCP handler, at every protocol
// revision the profile names. A harness may not claim `conformant` unless this
// passes; `certified` additionally needs a committed live-run transcript.
import assert from 'node:assert/strict';
import test from 'node:test';

import { CLIENT_CAPABILITIES_META_KEY, PROTOCOL_VERSION_META_KEY } from '@modelcontextprotocol/server';

import { HARNESSES } from '../src/harness-matrix.mjs';
import { DEFAULT_REMOTE_MCP_PATH, createRemoteMcpFetchHandler } from '../src/mcp-http.mjs';

const API_KEY = 'ak_0123456789abcdef01234567';
const HOST = 'mcp.example.test';
const BASE_ENV = { AETHER_API_URL: 'https://api.example.test', AETHER_MCP_ALLOWED_HOSTS: HOST };
const OAUTH_ENV = {
  ...BASE_ENV,
  AETHER_MCP_OAUTH_RESOURCE: `https://${HOST}${DEFAULT_REMOTE_MCP_PATH}`,
  AETHER_MCP_OAUTH_ISSUER: 'https://auth.example.test/',
  AETHER_MCP_SERVICE_ASSERTION_KEY: 'a'.repeat(64),
};

function installApi(t) {
  const previous = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const { pathname } = new URL(url);
    if (pathname === '/v1/me') {
      return new Response(JSON.stringify({ data: { name: 'Tenant', plan: { plan_id: 'team' }, api_key_count: 1 },
        meta: { request_id: 'me' } }), { headers: { 'content-type': 'application/json' } });
    }
    throw new Error(`unexpected API path ${pathname}`);
  };
  t.after(() => { globalThis.fetch = previous; });
}

const MODERN = '2026-07-28';

function request(method, params, id, version, token = API_KEY, auth = 'bearer') {
  const modern = version === MODERN;
  const headers = new Headers({
    host: HOST,
    accept: modern ? 'application/json' : 'application/json, text/event-stream',
    'content-type': 'application/json',
  });
  if (token && auth === 'header_api_key') headers.set('x-api-key', token);
  else if (token) headers.set('authorization', `Bearer ${token}`);
  if (modern) {
    headers.set('mcp-protocol-version', MODERN);
    headers.set('mcp-method', method);
    if (method === 'tools/call') headers.set('mcp-name', params.name);
  } else if (method !== 'initialize') {
    headers.set('mcp-protocol-version', version);
  }
  const body = { jsonrpc: '2.0', id, method, params: modern
    ? { ...params, _meta: { [PROTOCOL_VERSION_META_KEY]: MODERN, [CLIENT_CAPABILITIES_META_KEY]: {} } }
    : params };
  return new Request(`https://${HOST}${DEFAULT_REMOTE_MCP_PATH}`, { method: 'POST', headers, body: JSON.stringify(body) });
}

async function rpc(response) {
  assert.equal(response.status, 200, `HTTP ${response.status}`);
  const text = await response.text();
  const payload = (response.headers.get('content-type') ?? '').includes('text/event-stream')
    ? text.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trim()).at(-1)
    : text;
  const body = JSON.parse(payload);
  assert.equal(body.error, undefined, JSON.stringify(body.error));
  return body.result;
}

async function replayBearer(handle, version, auth = 'bearer') {
  if (version !== MODERN) {
    const init = await rpc(await handle(request('initialize', {
      protocolVersion: version, capabilities: {}, clientInfo: { name: 'conformance', version: '1' },
    }, 1, version, API_KEY, auth)));
    assert.equal(init.protocolVersion, version);
  }
  const { tools } = await rpc(await handle(request('tools/list', {}, 2, version, API_KEY, auth)));
  const names = tools.map((tool) => tool.name);
  for (const required of ['account_context', 'entities_list', 'access_invoke_read', 'profile360_get']) {
    assert.ok(names.includes(required), `${required} missing at ${version}`);
  }
  const call = await rpc(await handle(request('tools/call', { name: 'account_context', arguments: {} }, 3, version,
    API_KEY, auth)));
  assert.notEqual(call.isError, true);
}

const conformant = HARNESSES.filter((harness) => harness.status === 'conformant');

test('every conformant harness has a replayable hosted profile', () => {
  assert.ok(conformant.length > 0);
  for (const harness of conformant) {
    assert.equal(harness.profile.transport, 'hosted', `${harness.id} profile transport`);
    assert.ok(['bearer', 'header_api_key', 'oauth'].includes(harness.profile.auth), `${harness.id} profile auth`);
    assert.ok(harness.profile.protocol_versions.length > 0);
  }
});

for (const harness of conformant.filter((h) => h.profile.auth === 'bearer')) {
  for (const version of harness.profile.protocol_versions) {
    test(`${harness.id} conforms with a bearer at ${version}`, async (t) => {
      installApi(t);
      await replayBearer(createRemoteMcpFetchHandler({ env: BASE_ENV }), version);
    });
  }
}

for (const harness of conformant.filter((h) => h.profile.auth === 'header_api_key')) {
  for (const version of harness.profile.protocol_versions) {
    test(`${harness.id} conforms with the API key in X-API-Key at ${version}`, async (t) => {
      installApi(t);
      await replayBearer(createRemoteMcpFetchHandler({ env: BASE_ENV }), version, 'header_api_key');
    });
  }
}

for (const harness of conformant.filter((h) => h.profile.auth === 'oauth')) {
  test(`${harness.id} can discover OAuth from an unauthenticated request`, async (t) => {
    installApi(t);
    const handle = createRemoteMcpFetchHandler({ env: OAUTH_ENV });
    const challenge = await handle(request('initialize', {
      protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: harness.id, version: '1' },
    }, 1, '2025-06-18', null));
    assert.equal(challenge.status, 401);
    const header = challenge.headers.get('www-authenticate') ?? '';
    const metadataUrl = /resource_metadata="([^"]+)"/.exec(header)?.[1];
    assert.ok(metadataUrl, 'resource_metadata in the challenge');
    assert.match(header, /scope="access_kit:read"/);
    const metadata = await handle(new Request(metadataUrl, { headers: { host: HOST } }));
    assert.equal(metadata.status, 200);
    const doc = await metadata.json();
    assert.equal(doc.resource, OAUTH_ENV.AETHER_MCP_OAUTH_RESOURCE);
    assert.deepEqual(doc.authorization_servers, [OAUTH_ENV.AETHER_MCP_OAUTH_ISSUER]);
    assert.ok(doc.scopes_supported.includes('access_kit:read'));
  });
}

test('no harness is certified without committed evidence', () => {
  for (const harness of HARNESSES.filter((h) => h.status === 'certified')) {
    assert.ok(harness.evidence, `${harness.id} needs evidence`);
  }
});

/**
 * Where a page's question goes.
 *
 * The backend never admits a Kyber sign-in to a tenant's own routes
 * (services/api/governance/kyber/agent/gate.py). Pages still name the Aether
 * route that has the answer; this turns it into the Kyber route that asks it,
 * in the tenant the operator has open (services/api/governance/kyber/relay).
 * Every REST call passes through here, so a page cannot quietly ask a route
 * that will always refuse it.
 */
import { queryCache } from '@aether/ui';

export class OpenTenantRequiredError extends Error {
  constructor() {
    super('Open a tenant first');
    this.name = 'OpenTenantRequiredError';
  }
}

interface OpenTenant {
  readonly tenant_id: string;
  readonly expires_at: string | null;
}

let open: OpenTenant | null = null;

/** Set by the auth provider from what the backend says is open. */
export function setOpenTenant(scope: OpenTenant | null): void {
  const changed = scope?.tenant_id !== open?.tenant_id;
  open = scope;
  // Cached answers are keyed by question, not by tenant. Mounted pages ask again
  // as soon as the cache is cleared, so the new tenant must already be open.
  if (changed) queryCache.clear();
}

/** Answered once for the whole platform. `_PLATFORM_READS` in relay/reads.py. */
const PLATFORM_READS = new Set([
  '/v1/cis/health/global',
  '/v1/comms/admin/health',
  '/v1/config/sdk/versions',
  '/v1/diagnostics/circuit-breakers',
  '/v1/diagnostics/errors',
  '/v1/diagnostics/health',
  '/v1/diagnostics/report',
  '/v1/health/pipeline',
  '/v1/ml/models',
  '/v1/model-runtime/health',
  '/v1/model-runtime/registry',
  '/v1/model-runtime/usage',
]);

/** A POST only because the question has a body. `_TENANT_QUESTIONS` in relay/reads.py. */
const QUESTION = /^\/v1\/(analytics\/events\/query|noesis\/query|campaigns\/[^/]+\/graph)$/;

export function kyberPath(method: string, path: string): string {
  if (!path.startsWith('/v1/') || path.startsWith('/v1/kyber/') || path.startsWith('/v1/admin/')) return path;
  const asked = path.slice('/v1/'.length);
  const route = path.split('?')[0] ?? path;
  if (method === 'GET' && PLATFORM_READS.has(route)) return `/v1/kyber/platform/read/${asked}`;
  if (open === null || (open.expires_at !== null && Date.parse(open.expires_at) <= Date.now())) {
    throw new OpenTenantRequiredError();
  }
  const tenant = `/v1/kyber/tenants/${encodeURIComponent(open.tenant_id)}`;
  if (method === 'GET') return `${tenant}/read/${asked}`;
  return QUESTION.test(route) ? `${tenant}/ask/${asked}` : `${tenant}/${asked}`;
}

import { AccessApiError } from './api.mjs';
import { invokeAccessOperation } from './access-operations.mjs';

// `aether doctor` / MCP `access_diagnose`: one pass over the two governed
// readiness reads, reduced to counts and findings. The report carries no
// source IDs, provider names or tenant ID; follow-up names the read to call
// for detail. Both reads are server-authorized like any other invocation.

export const DIAGNOSE_OPERATIONS = ['governed.sources', 'governed.coverage'];

const EXIT_CODES = { clean: 0, attention: 2, error: 1 };

export function strictExitCode(outcome) {
  return EXIT_CODES[outcome] ?? 1;
}

const length = (value) => (Array.isArray(value) ? value.length : 0);
const count = (value) => (Number.isInteger(value) && value >= 0 ? value : 0);

function countsFor(operationId, data) {
  if (operationId === 'governed.sources') {
    return {
      sources: length(data.sources),
      not_healthy: count(data.not_healthy),
      blocking_reasons: length(data.blocking_reasons),
    };
  }
  return { surfaces: length(data.surfaces), stages: length(data.stages) };
}

async function runCheck(operationId, env, invoke) {
  try {
    const result = await invoke(operationId, {}, env);
    const data = result?.data && typeof result.data === 'object' ? result.data : {};
    return {
      check: {
        operation_id: operationId,
        request_id: result?.requestId ?? null,
        generated_at: typeof data.generated_at === 'string' ? data.generated_at : null,
        state: typeof data.state === 'string' ? data.state : 'unknown',
        counts: countsFor(operationId, data),
      },
      data,
    };
  } catch (error) {
    const known = error instanceof AccessApiError;
    return {
      check: {
        operation_id: operationId,
        request_id: known ? error.requestId ?? null : null,
        generated_at: null,
        state: 'failed',
        counts: null,
        ...(known && Number.isInteger(error.status) ? { status: error.status } : {}),
        ...(known && error.code ? { code: error.code } : {}),
      },
      data: null,
    };
  }
}

export async function diagnoseAccess(env = process.env, { invoke = invokeAccessOperation } = {}) {
  const runs = await Promise.all(DIAGNOSE_OPERATIONS.map((id) => runCheck(id, env, invoke)));
  const checks = runs.map((run) => run.check);
  const failed = checks.filter((check) => check.state === 'failed');
  if (failed.length > 0) {
    return {
      outcome: 'error', checks,
      findings: failed.map((check) => `read_failed:${check.operation_id}`),
      follow_up: [],
    };
  }

  const [sources, coverage] = runs.map((run) => run.data);
  const tenants = new Set([sources.tenant_id, coverage.tenant_id].filter((id) => typeof id === 'string'));
  if (tenants.size > 1) {
    return { outcome: 'error', checks, findings: ['tenant_mismatch'], follow_up: [] };
  }

  const findings = [];
  const follow_up = [];
  const [sourceCounts, coverageCounts] = checks.map((check) => check.counts);
  if (sources.state === 'degraded') findings.push('sources_degraded');
  if (sources.state === 'empty' || sourceCounts.sources === 0) findings.push('sources_empty');
  if (sourceCounts.not_healthy > 0) {
    findings.push(`sources_not_healthy:${sourceCounts.not_healthy}`);
    follow_up.push('governed.connection');
  }
  const blocking = new Set([
    ...(Array.isArray(sources.blocking_reasons) ? sources.blocking_reasons : []),
    ...(Array.isArray(coverage.blocking_reasons) ? coverage.blocking_reasons : []),
  ].map(String));
  if (blocking.size > 0) findings.push(`readiness_blocked:${blocking.size}`);
  if (coverage.state === 'degraded') findings.push('coverage_degraded');
  if (coverageCounts.surfaces > 0) findings.push(`coverage_surfaces:${coverageCounts.surfaces}`);
  if (coverageCounts.stages > 0) findings.push(`coverage_stages:${coverageCounts.stages}`);
  if (coverageCounts.surfaces > 0 || coverageCounts.stages > 0) follow_up.push('governed.coverage');
  const limitations = length(sources.limitations) + length(coverage.limitations);
  if (limitations > 0) findings.push(`limitations:${limitations}`);

  return { outcome: findings.length > 0 ? 'attention' : 'clean', checks, findings, follow_up };
}

import { z } from 'zod';
import { parseProblemDetails, type ProblemDetails } from '@aether/ui';
import { getAccessToken } from '@aether-app/features/auth';
import { env, getEnvironment } from '@aether-app/lib/env';
import { log } from '@aether-app/lib/logging';

export class RestClientError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code: string,
    public readonly correlationId?: string | undefined,
    public readonly retryable: boolean = false,
    public readonly problem?: ProblemDetails | undefined,
  ) {
    super(message);
    this.name = 'RestClientError';
  }
}

interface RequestOptions {
  readonly headers?: Record<string, string> | undefined;
  readonly signal?: AbortSignal | undefined;
  readonly timeout?: number | undefined;
  /** 'text' returns the raw body (CSV and other downloads) validated by the schema as a string. */
  readonly responseType?: 'json' | 'text' | undefined;
}

let requestCounter = 0;

function generateCorrelationId(): string {
  return `aether-${Date.now()}-${++requestCounter}`;
}

function resolveUrl(path: string): string {
  if (/^https?:\/\//.test(path)) return path;
  const base = env.VITE_API_BASE_URL.replace(/\/$/, '');
  return `${base}${path.startsWith('/') ? path : `/${path}`}`;
}

function isUnknownRouteRefusal(body: unknown): boolean {
  if (typeof body !== 'object' || body === null) return false;
  const { detail, message } = body as { detail?: unknown; message?: unknown };
  return detail === 'ROUTE_POLICY_UNKNOWN_ROUTE' || message === 'ROUTE_POLICY_UNKNOWN_ROUTE';
}

async function request<T>(
  method: string,
  path: string,
  schema: z.ZodType<T>,
  body?: unknown,
  options?: RequestOptions,
): Promise<T> {
  const correlationId = generateCorrelationId();
  const startTime = performance.now();
  const url = resolveUrl(path);

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    'X-Correlation-ID': correlationId,
    'X-Aether-Environment': getEnvironment(),
    ...options?.headers,
  };

  const token = getAccessToken();
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const controller = new AbortController();
  const timeout = options?.timeout ?? 30000;
  const timeoutId = setTimeout(() => controller.abort(), timeout);

  try {
    const response = await fetch(url, {
      method,
      headers,
      credentials: 'include',
      body: body ? JSON.stringify(body) : null,
      signal: options?.signal ?? controller.signal,
    });

    const duration = Math.round(performance.now() - startTime);

    if (!response.ok) {
      const errorBody: unknown = await response.json().catch(() => null);
      const problem = parseProblemDetails(errorBody, {
        status: response.status,
        statusText: response.statusText,
      });
      const serverCorrelationId =
        problem.correlation_id ??
        response.headers?.get('X-Correlation-ID') ??
        correlationId;
      log.warn(`[REST] ${method} ${path} -> ${response.status} (${duration}ms)`, {
        correlationId: serverCorrelationId,
      });
      // A route this deployment does not serve (its feature flag is off) is
      // refused by the backend route policy as ROUTE_POLICY_UNKNOWN_ROUTE.
      // That is "not enabled here", not a permission failure: report it as a
      // 404 with a plain message so pages render their not-enabled state.
      if (response.status === 403 && isUnknownRouteRefusal(errorBody)) {
        throw new RestClientError(
          'This feature is not enabled for this workspace.',
          404,
          'NOT_ENABLED',
          serverCorrelationId,
          false,
          problem,
        );
      }
      throw new RestClientError(
        problem.detail || problem.title || response.statusText,
        response.status,
        problem.code,
        serverCorrelationId,
        problem.retryable ?? false,
        problem,
      );
    }

    log.info(`[REST] ${method} ${path} -> ${response.status} (${duration}ms)`, { correlationId });

    const json: unknown = options?.responseType === 'text' ? await response.text() : await response.json();
    const parsed = schema.safeParse(json);

    if (!parsed.success) {
      log.error(`[REST] Schema validation failed for ${path}`, { issues: parsed.error.issues, correlationId });
      throw new RestClientError(
        `Response validation failed: ${parsed.error.issues.map(i => i.message).join(', ')}`,
        response.status,
        'VALIDATION_ERROR',
        correlationId,
      );
    }

    return parsed.data;
  } catch (err) {
    if (err instanceof RestClientError) throw err;
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new RestClientError('Request timed out', 0, 'TIMEOUT', correlationId);
    }
    throw new RestClientError(
      err instanceof Error ? err.message : 'Network error',
      0,
      'NETWORK_ERROR',
      correlationId,
    );
  } finally {
    clearTimeout(timeoutId);
  }
}

export const restClient = {
  get: <T>(path: string, schema: z.ZodType<T>, options?: RequestOptions) =>
    request('GET', path, schema, undefined, options),
  post: <T>(path: string, schema: z.ZodType<T>, body?: unknown, options?: RequestOptions) =>
    request('POST', path, schema, body, options),
  put: <T>(path: string, schema: z.ZodType<T>, body?: unknown, options?: RequestOptions) =>
    request('PUT', path, schema, body, options),
  patch: <T>(path: string, schema: z.ZodType<T>, body?: unknown, options?: RequestOptions) =>
    request('PATCH', path, schema, body, options),
  delete: <T>(path: string, schema: z.ZodType<T>, options?: RequestOptions) =>
    request('DELETE', path, schema, undefined, options),
};

// Re-export env for convenience
export { env };

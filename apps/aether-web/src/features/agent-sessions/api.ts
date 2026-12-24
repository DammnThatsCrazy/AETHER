import { z } from 'zod';
import { getAccessToken } from '@aether-app/features/auth';
import { restClient, RestClientError } from '@aether-app/lib/api/rest/client';
import { env, getEnvironment } from '@aether-app/lib/env';

const BASE = '/v1/agent-sessions';
export const MAX_FILE_BYTES = 5 * 1024 * 1024;

const countedSchema = z.array(z.object({ name: z.string(), count: z.number() }));

const summarySchema = z.object({
  session_ref: z.string(),
  agent_product: z.string(),
  agent_version: z.string().nullable(),
  environment: z.string(),
  repository: z.string().nullable(),
  started_at: z.string(),
  last_event_at: z.string(),
  ended: z.boolean(),
  event_count: z.number(),
  tools: countedSchema,
  programs: countedSchema,
  models: z.array(z.string()),
  /** Which instruction files the agent had, by digest and never their text. Null: the file does not say. */
  instructions: z.array(z.object({ name: z.string(), digest: z.string().nullable() })).nullish(),
  failures: z.number(),
  after_failure: z.object({ same_tool: z.number(), other_tool: z.number() }),
  permission_denied: z.number(),
  forks: z.object({ gave_up: z.number(), switched: z.number() }),
  test_results: z.object({ failed: z.number(), passed: z.number(), unknown: z.number() }),
  pull_requests: z.array(z.number()),
  gaps: z.array(z.object({ kind: z.string(), count: z.number() })),
  expires_at: z.string(),
});

const eventSchema = z.object({ seq: z.number(), at: z.string(), kind: z.string() }).passthrough();

const inspectionSchema = z.object({
  digest: z.string(),
  would: z.enum([
    'imported', 'replaced', 'unchanged', 'older_than_stored', 'conflict', 'import_blocked', 'too_many_sessions',
  ]),
  summary: summarySchema,
  record: z.object({ format: z.string(), events: z.array(eventSchema) }).passthrough(),
});

const importedSchema = z.object({
  result: z.enum(['imported', 'replaced', 'unchanged', 'older_than_stored']),
  summary: summarySchema,
});

const pageSchema = z.object({
  sessions: z.array(z.object({ imported_at: z.string(), summary: summarySchema }).passthrough()),
  next_cursor: z.string().nullable(),
});

export type SessionSummary = z.infer<typeof summarySchema>;
export type SessionEvent = z.infer<typeof eventSchema>;
export type Inspection = z.infer<typeof inspectionSchema>;
export type ImportResult = z.infer<typeof importedSchema>;
export type SavedSessions = z.infer<typeof pageSchema>;

/** The server's reason for refusing: a fixed code, and the field it concerns. */
export class SessionRefused extends Error {
  constructor(readonly code: string, readonly where = '') {
    super(code);
    this.name = 'SessionRefused';
  }
}

const refusalSchema = z.object({ detail: z.object({ code: z.string(), where: z.string() }) });

/** The shared client keeps only text details, and this API answers with a code. */
async function send(method: string, path: string, body?: string): Promise<Response> {
  const headers: Record<string, string> = { 'X-Aether-Environment': getEnvironment() };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const token = getAccessToken();
  if (token) headers['Authorization'] = `Bearer ${token}`;
  const response = await fetch(`${env.VITE_API_BASE_URL.replace(/\/$/, '')}${path}`, {
    method, headers, credentials: 'include', body: body ?? null,
  });
  if (response.ok) return response;
  const refusal = refusalSchema.safeParse(await response.json().catch(() => null));
  if (refusal.success) throw new SessionRefused(refusal.data.detail.code, refusal.data.detail.where);
  throw new SessionRefused(({ 401: 'signed_out', 403: 'not_allowed', 413: 'too_large' } as Record<number, string>)[response.status] ?? 'unavailable');
}

export async function inspectSession(text: string): Promise<Inspection> {
  return inspectionSchema.parse(await (await send('POST', `${BASE}/inspect`, text)).json());
}

export async function importSession(text: string, digest: string): Promise<ImportResult> {
  const path = `${BASE}?confirmed_digest=${encodeURIComponent(digest)}`;
  return importedSchema.parse(await (await send('POST', path, text)).json());
}

export async function deleteSession(sessionRef: string): Promise<void> {
  await send('DELETE', `${BASE}/${encodeURIComponent(sessionRef)}`);
}

/** One page of saved sessions, or `'off'` where import is turned off. */
export async function fetchSessions(cursor: string | null): Promise<SavedSessions | 'off'> {
  try {
    return await restClient.get(`${BASE}${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ''}`, pageSchema);
  } catch (error) {
    if (error instanceof RestClientError && error.status === 404) return 'off';
    throw error;
  }
}

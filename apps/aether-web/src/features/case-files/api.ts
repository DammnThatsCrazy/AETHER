import { z } from 'zod';
import { restClient, RestClientError } from '@aether-app/lib/api/rest/client';
import { explainedSchema, type ExplainedDecision } from '../choice-360/api';

const FILES = '/v1/choice360/case-files';

const summary = {
  file_ref: z.string(), sealed_at: z.string(), agent: z.string(), decision: z.string(), digest: z.string(),
};
const summarySchema = z.object(summary);
const personSchema = z.object({ state: z.enum(['known', 'withheld', 'erased', 'not_recorded']), ref: z.string().nullable() });
const releaseSchema = z.object({
  release_ref: z.string(), email: z.string(), show_person: z.boolean(), released_at: z.string(), expires_at: z.string(),
  state: z.enum(['open', 'expired', 'withdrawn']), openings: z.number(), last_opened_at: z.string().nullable(),
});
const fileSchema = z.object({
  ...summary, seal: z.enum(['intact', 'changed', 'unchecked']), content: z.unknown(), person: personSchema,
  releases: z.array(releaseSchema).nullable(), can_release: z.boolean(),
});
const sharedSchema = z.object({
  sealed_at: z.string(), digest: z.string(), content: z.unknown(), person: personSchema, expires_at: z.string(), shared_by: z.string().nullable(),
});
const contentSchema = z.object({ decision: explainedSchema, scope: z.object({ all_facts_read: z.boolean() }) });

export type CaseFileSummary = z.infer<typeof summarySchema>;
export type CaseFile = z.infer<typeof fileSchema>;
export type Release = z.infer<typeof releaseSchema>;
export type SharedCaseFile = z.infer<typeof sharedSchema>;
export type FilePerson = z.infer<typeof personSchema>;
export interface SealedDecision { readonly decision: ExplainedDecision; readonly allRead: boolean }

/** The sealed decision, or null where the content was damaged beyond reading. */
export function sealedDecision(content: unknown, person: FilePerson): SealedDecision | null {
  const read = contentSchema.safeParse(content);
  if (!read.success) return null;
  const { decision, scope } = read.data;
  const named = person.state !== 'known' ? decision : {
    ...decision,
    asked_by: decision.asked_by.map(item => (item.kind === 'person' ? { ...item, ref: person.ref, state: 'known' as const } : item)),
  };
  return { decision: named, allRead: scope.all_facts_read };
}

const GONE = [401, 403, 404, 422];
async function orGone<T>(read: Promise<T>): Promise<T | 'gone'> {
  try {
    return await read;
  } catch (error) {
    if (error instanceof RestClientError && GONE.includes(error.status)) return 'gone';
    throw error;
  }
}

const one = (fileRef: string) => `${FILES}/${encodeURIComponent(fileRef)}`;

export const fetchFiles = (offset: number) => orGone(restClient.get(offset ? `${FILES}?offset=${offset}` : FILES, z.object({ files: z.array(summarySchema), more: z.boolean() })));
export const fetchFile = (fileRef: string) => orGone(restClient.get(one(fileRef), fileSchema));
/** The new file, or why it was refused. Any other failure throws: it is then not known whether the file was kept. */
export async function sealFile(body: { agent: string; decision: string; run?: string }): Promise<CaseFileSummary | 'names_person' | 'refused'> {
  try {
    return await restClient.post(FILES, summarySchema, body);
  } catch (error) {
    if (!(error instanceof RestClientError) || error.status < 400 || error.status >= 500) throw error;
    // The shared client drops the code of these answers. This body is always well formed, so 422 has one meaning.
    return error.status === 422 ? 'names_person' : 'refused';
  }
}
export const deleteFile = (fileRef: string) => restClient.delete(one(fileRef), z.object({ deleted: z.boolean() }));
export const releaseFile = (fileRef: string, body: { email: string; days: number; show_person: boolean }) =>
  restClient.post(`${one(fileRef)}/releases`, releaseSchema, body);
export const withdrawRelease = (fileRef: string, releaseRef: string) =>
  restClient.delete(`${one(fileRef)}/releases/${encodeURIComponent(releaseRef)}`, z.object({ state: z.string() }));

/** A file that somebody shared with this person, `'gone'`, or `'broken'` when its seal no longer checks. */
export async function fetchShared(releaseRef: string): Promise<SharedCaseFile | 'gone' | 'broken'> {
  try {
    return await orGone(restClient.get(`/v1/choice360/shared/${encodeURIComponent(releaseRef)}`, sharedSchema));
  } catch (error) {
    if (error instanceof RestClientError && error.status === 409) return 'broken';
    throw error;
  }
}

/** The page that the named outside person opens. */
export const sharedPage = (releaseRef: string) => `/shared-case/${encodeURIComponent(releaseRef)}`;
export const filePage = (fileRef: string) => `/case-files/${encodeURIComponent(fileRef)}`;

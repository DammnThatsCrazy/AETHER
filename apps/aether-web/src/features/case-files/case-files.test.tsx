import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { queryCache } from '@aether/ui';
import { Choice360 } from '@aether-app/features/choice-360';
import { CaseFilePage, CaseFilesPage, SharedCasePage } from '@aether-app/pages/case-files';

const API = 'http://localhost:8000/v1/choice360';
const FILE = 'f'.repeat(32);
const RELEASE = 'e'.repeat(32);
const AT = '2026-03-04T09:00:00.000Z';
const none = { state: 'unknown', options: [], evidence: [] };
const DECISION = {
  decision_ref: 'd-1', source: 'tracked_agent', state: 'available', decided_at: AT, trigger: 'selected_action',
  asked_by: [{ kind: 'person', ref: null, state: 'withheld' }, { kind: 'agent', ref: 'buyer', state: 'known' }],
  facts: { available: none, permitted: none, recommended: none, selected: none, attempted: none, replaced: none, fulfilled: none },
  free_choice: 'not_shown', options: [], path: [], reason: null, permission: null, gaps: [],
  result: { state: 'unknown', tests: [], pull_request: null, held: 'not_recorded', later: [] },
  evidence_count: { present: 1, expected: 9 }, fingerprint: { version: 1, options: 0, retries: 0, switches: 0, reversals: 0 },
};
const SUMMARY = { file_ref: FILE, sealed_at: AT, agent: 'buyer', decision: 'd-1', digest: 'abc123' };
const CONTENT = { schema: 'aether.case-file.v1', decision: DECISION, scope: { all_facts_read: true }, person_commitment: 'x' };
const OPEN = { release_ref: RELEASE, email: 'rita@outside.example', show_person: false, released_at: AT, expires_at: '2026-03-18T09:00:00.000Z', state: 'open', openings: 2, last_opened_at: AT };

type Json = Record<string, unknown>;
let file: Json;
let canSeal: boolean;
let shared: () => Response;
const sent: { method: string; path: string; body: unknown }[] = [];
const note = async (request: Request) => {
  sent.push({ method: request.method, path: new URL(request.url).pathname.replace('/v1/choice360', ''), body: await request.json().catch(() => null) });
};
const server = setupServer(
  http.get(`${API}/case-files`, () => HttpResponse.json({ files: [SUMMARY], more: false })),
  http.post(`${API}/case-files`, async ({ request }) => { await note(request); return HttpResponse.json(SUMMARY, { status: 201 }); }),
  http.get(`${API}/case-files/${FILE}`, () => HttpResponse.json(file)),
  http.delete(`${API}/case-files/${FILE}`, async ({ request }) => { await note(request); return HttpResponse.json({ file_ref: FILE, deleted: true }); }),
  http.post(`${API}/case-files/${FILE}/releases`, async ({ request }) => { await note(request); return HttpResponse.json(OPEN, { status: 201 }); }),
  http.delete(`${API}/case-files/${FILE}/releases/${RELEASE}`, async ({ request }) => { await note(request); return HttpResponse.json({ release_ref: RELEASE, state: 'withdrawn' }); }),
  http.get(`${API}/shared/${RELEASE}`, () => shared()),
  http.get(`${API}/decisions/d-1`, () => HttpResponse.json({
    decision: DECISION, arrivals: [], source_truncated: false, people: 'work_only', people_ceiling: 'work_only', group: null, journey: null, can_seal: canSeal,
  })),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => {
  file = { ...SUMMARY, seal: 'intact', content: CONTENT, person: { state: 'known', ref: 'sam' }, releases: [OPEN], can_release: true };
  shared = () => HttpResponse.json({ sealed_at: AT, digest: 'abc123', content: CONTENT, person: { state: 'withheld', ref: null }, expires_at: OPEN.expires_at, shared_by: 'Harborlight', seal: 'intact' });
  canSeal = true;
  sent.length = 0;
  queryCache.clear();
  vi.spyOn(console, 'error').mockImplementation(() => {});
});
afterEach(() => { server.resetHandlers(); vi.restoreAllMocks(); });

const visit = (path: string) => render(
  <MemoryRouter initialEntries={[path]}>
    <Routes>
      <Route path="/case-files" element={<CaseFilesPage />} />
      <Route path="/case-files/:fileRef" element={<CaseFilePage />} />
      <Route path="/shared-case/:releaseRef" element={<SharedCasePage />} />
      <Route path="/decision" element={<Choice360 decisionRef="d-1" agent="buyer" run="r-1" />} />
    </Routes>
  </MemoryRouter>,
);
const LIMIT = /does not show that what the agent reported is true/;

describe('Sealing a decision', () => {
  it('keeps the decision and opens the file', async () => {
    visit('/decision');
    await userEvent.click(await screen.findByRole('button', { name: 'Seal a case file' }));
    await userEvent.click(await screen.findByRole('link', { name: 'Open the case file' }));
    expect(await screen.findByText(/The seal checks/)).toBeInTheDocument();
    expect(sent).toEqual([{ method: 'POST', path: '/case-files', body: { agent: 'buyer', decision: 'd-1', run: 'r-1' } }]);
  });

  it('is not offered to a person who may not', async () => {
    canSeal = false;
    visit('/decision');
    await screen.findByText(/^Asked by/);
    expect(screen.queryByRole('button', { name: 'Seal a case file' })).not.toBeInTheDocument();
  });

  it.each([
    ['refused', 409, 'too_many_case_files', /could not be sealed. Nothing was kept/],
    ['refused for naming the person', 422, 'person_in_content', /names the person elsewhere.*Nothing was kept/],
    ['not answered', 503, 'case_file_log_unavailable', /could not be confirmed. Look in all case files/],
  ])('says what is known when it is %s', async (_, status, code, words) => {
    server.use(http.post(`${API}/case-files`, () => HttpResponse.json({ detail: { code } }, { status })));
    visit('/decision');
    await userEvent.click(await screen.findByRole('button', { name: 'Seal a case file' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(words);
  });
});

describe('A case file in its workspace', () => {
  it('is listed', async () => {
    visit('/case-files');
    expect(await screen.findByRole('link', { name: 'd-1' })).toHaveAttribute('href', `/case-files/${FILE}`);
  });

  it('leads to the older files', async () => {
    server.use(http.get(`${API}/case-files`, ({ request }) => {
      const offset = new URL(request.url).searchParams.get('offset');
      return HttpResponse.json(offset === '1' ? { files: [{ ...SUMMARY, file_ref: RELEASE, decision: 'd-0' }], more: false } : { files: [SUMMARY], more: true });
    }));
    visit('/case-files');
    await userEvent.click(await screen.findByRole('button', { name: 'Older files' }));
    expect(await screen.findByRole('link', { name: 'd-0' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Older files' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Newest files' }));
    expect(await screen.findByRole('link', { name: 'd-1' })).toBeInTheDocument();
  });

  it('says so when there is none yet, and when the list cannot be read', async () => {
    server.use(http.get(`${API}/case-files`, () => HttpResponse.json({ files: [], more: false })));
    const { unmount } = visit('/case-files');
    expect(await screen.findByText(/^No case file yet/)).toBeInTheDocument();
    unmount();
    queryCache.clear();
    server.use(http.get(`${API}/case-files`, () => HttpResponse.json({}, { status: 500 })));
    visit('/case-files');
    expect(await screen.findByText('The case files could not be loaded')).toBeInTheDocument();
  });

  it.each([[404, 'There is nothing to show here'], [500, 'The case file could not be loaded']])('says so when the file cannot be opened (%i)', async (status, words) => {
    server.use(http.get(`${API}/case-files/${FILE}`, () => HttpResponse.json({}, { status })));
    visit(`/case-files/${FILE}`);
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it('says that its seal checks, and what a seal does not show', async () => {
    visit(`/case-files/${FILE}`);
    expect(await screen.findByText(/The seal checks/)).toBeInTheDocument();
    expect(screen.getByText(LIMIT)).toBeInTheDocument();
    expect(screen.getByText('Asked by: sam → buyer')).toBeInTheDocument();
  });

  it.each([['changed', /was changed after it was sealed/], ['unchecked', /could not be checked right now/]])('warns when the seal is %s', async (seal, words) => {
    file = { ...file, seal };
    visit(`/case-files/${FILE}`);
    expect(await screen.findByRole('alert')).toHaveTextContent(words);
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
    expect(screen.getByText(/only while its seal checks/)).toBeInTheDocument();
  });

  it('still opens when its content is damaged', async () => {
    file = { ...file, seal: 'changed', content: {} };
    visit(`/case-files/${FILE}`);
    expect(await screen.findByText('The content of this file cannot be read.')).toBeInTheDocument();
  });

  it('is shown without controls to a person who is not an admin', async () => {
    file = { ...file, releases: null, can_release: false, person: { state: 'erased', ref: null } };
    visit(`/case-files/${FILE}`);
    expect(await screen.findByText(/was erased on request/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Delete|Let them|End it/ })).not.toBeInTheDocument();
  });

  it('is released to one named person, with the person hidden unless chosen', async () => {
    visit(`/case-files/${FILE}`);
    const go = await screen.findByRole('button', { name: 'Let them open it' });
    expect(go).toBeDisabled();
    const days = screen.getByLabelText('Days, 1 to 90');
    await userEvent.type(screen.getByLabelText('Their email address'), 'ann@outside.example');
    await userEvent.clear(days);
    await userEvent.type(days, '91');
    expect(go).toBeDisabled();
    await userEvent.clear(days);
    await userEvent.type(days, '7');
    await userEvent.click(go);
    await waitFor(() => expect(sent[0]).toEqual({ method: 'POST', path: `/case-files/${FILE}/releases`, body: { email: 'ann@outside.example', days: 7, show_person: false } }));
  });

  it('reads the releases again when a release was not confirmed', async () => {
    file = { ...file, releases: [] };
    server.use(http.post(`${API}/case-files/${FILE}/releases`, () => { file = { ...file, releases: [OPEN] }; return HttpResponse.json({}, { status: 500 }); }));
    visit(`/case-files/${FILE}`);
    await userEvent.type(await screen.findByLabelText('Their email address'), 'rita@outside.example');
    await userEvent.click(screen.getByRole('button', { name: 'Let them open it' }));
    expect(await screen.findByRole('row', { name: /rita@outside.example/ })).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('could not be confirmed');
    expect(screen.queryByText(/Nobody else can open it/)).not.toBeInTheDocument();
  });

  it('shows who opened it, copies the page address and ends a release', async () => {
    const user = userEvent.setup();
    const write = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
    visit(`/case-files/${FILE}`);
    const row = await screen.findByRole('row', { name: /rita@outside.example/ });
    expect(row).toHaveTextContent('2×');
    await user.click(within(row).getByRole('button', { name: /Copy the page address/ }));
    expect(write).toHaveBeenCalledWith(`${window.location.origin}/shared-case/${RELEASE}`);
    await user.click(within(row).getByRole('button', { name: 'End it for rita@outside.example' }));
    expect(sent).toEqual([]);
    await user.click(within(row).getByRole('button', { name: 'End it' }));
    await waitFor(() => expect(sent).toEqual([{ method: 'DELETE', path: `/case-files/${FILE}/releases/${RELEASE}`, body: null }]));
  });

  it('is deleted only after a question', async () => {
    visit(`/case-files/${FILE}`);
    await userEvent.click(await screen.findByRole('button', { name: 'Delete case file' }));
    const question = screen.getByRole('group', { name: /Delete this file for good/ });
    expect(sent).toEqual([]);
    await userEvent.click(within(question).getByRole('button', { name: 'Delete case file' }));
    expect(await screen.findByRole('status')).toHaveTextContent('are deleted');
  });
});

describe('A case file that another workspace shares', () => {
  it('says who shares it and until when, and has no controls', async () => {
    visit(`/shared-case/${RELEASE}`);
    expect(await screen.findByText(/^Harborlight sealed it/)).toHaveTextContent('Mar 18, 2026');
    expect(screen.getByText(LIMIT)).toBeInTheDocument();
    expect(screen.getByText('The person is not shown.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Delete|End it|Let them|Seal/ })).not.toBeInTheDocument();
  });

  it.each([401, 403, 404])('says the same for every refusal (%i)', async status => {
    shared = () => HttpResponse.json({ detail: { code: 'x' } }, { status });
    visit(`/shared-case/${RELEASE}`);
    expect(await screen.findByText('There is nothing to show here')).toBeInTheDocument();
  });

  it('shows nothing of a file whose seal is broken', async () => {
    shared = () => HttpResponse.json({ detail: { code: 'seal_broken' } }, { status: 409 });
    visit(`/shared-case/${RELEASE}`);
    expect(await screen.findByText('This file is not shown')).toBeInTheDocument();
    expect(screen.queryByText(/^Asked by/)).not.toBeInTheDocument();
  });

  it('shows nothing when the opening could not be recorded', async () => {
    shared = () => HttpResponse.json({ detail: { code: 'case_file_log_unavailable' } }, { status: 503 });
    visit(`/shared-case/${RELEASE}`);
    expect(await screen.findByText('The case file cannot be shown right now')).toBeInTheDocument();
  });
});

describe('A case file that cannot be read again', () => {
  it.each([['/case-files/', FILE, 'The case file could not be loaded'], ['/shared-case/', RELEASE, 'The case file cannot be shown right now']])('is not shown from memory at %s', async (path, ref, words) => {
    const first = visit(path + ref);
    await screen.findByText(LIMIT);
    first.unmount();
    server.use(http.get(`${API}/*`, () => HttpResponse.json({}, { status: 503 })));
    visit(path + ref);
    expect(await screen.findByText(words)).toBeInTheDocument();
    expect(screen.queryByText(LIMIT)).not.toBeInTheDocument();
  });
});

import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ToastProvider, queryCache } from '@aether/ui';
import { AgentSessionsPage } from '@aether-app/pages/imports';

const API = 'http://localhost:8000/v1/agent-sessions';
const REF = 'a'.repeat(32);
const DIGEST = 'd'.repeat(64);

const RECORD = {
  format: 'aether.agent_session/1', session_ref: REF, agent_product: 'claude_code', agent_version: '2.1.0',
  environment: 'cloud', repository: 'acme/shop', started_at: '2026-12-22T09:00:00.000Z',
  last_event_at: '2026-12-22T09:30:00.000Z', ended: false,
  events: [
    { seq: 1, at: '2026-12-22T09:00:00.000Z', kind: 'session_started' },
    { seq: 2, at: '2026-12-22T09:01:00.000Z', kind: 'tool_started', call_ref: 'b'.repeat(32), tool: 'Bash', programs: ['pytest', 'tail'] },
    { seq: 3, at: '2026-12-22T09:30:00.000Z', kind: 'tool_failed', call_ref: 'b'.repeat(32), tool: 'Bash', duration_ms: 1200 },
  ],
  gaps: [{ kind: 'built_in_tools_not_recorded', count: 1 }, { kind: 'call_without_result', count: 2 }],
};
const SUMMARY = {
  session_ref: REF, agent_product: 'claude_code', agent_version: '2.1.0', environment: 'cloud', repository: 'acme/shop',
  started_at: RECORD.started_at, last_event_at: RECORD.last_event_at, ended: false, event_count: 3,
  tools: [{ name: 'Bash', count: 7 }], programs: [{ name: 'pytest', count: 4 }], models: ['claude-haiku-5-5'], failures: 1,
  instructions: [{ name: 'CLAUDE.md', digest: 'ab12cd34'.repeat(4) }, { name: 'AGENTS.md', digest: null }],
  after_failure: { same_tool: 1, other_tool: 0 }, permission_denied: 0, forks: { gave_up: 0, switched: 1 },
  test_results: { failed: 1, passed: 3, unknown: 0 }, pull_requests: [42], gaps: RECORD.gaps,
  expires_at: '2027-03-22T09:30:00.000Z',
};
const SAVED = {
  digest: DIGEST, imported_at: '2026-12-22T10:00:00.000Z', replaced_at: null, expires_at: SUMMARY.expires_at, summary: SUMMARY,
};

let would = 'imported';
let saved: (typeof SAVED)[] = [];
const calls: { method: string; digest?: string | null; body?: string }[] = [];
const server = setupServer(
  http.post(`${API}/inspect`, async ({ request }) => {
    calls.push({ method: 'inspect', body: await request.text() });
    return HttpResponse.json({ digest: DIGEST, summary: SUMMARY, record: RECORD, would });
  }),
  http.post(API, async ({ request }) => {
    calls.push({ method: 'import', digest: new URL(request.url).searchParams.get('confirmed_digest'), body: await request.text() });
    saved = [SAVED];
    return HttpResponse.json({ result: would, summary: SUMMARY });
  }),
  http.get(API, () => HttpResponse.json({ sessions: saved, next_cursor: null })),
  http.delete(`${API}/${REF}`, () => {
    calls.push({ method: 'delete' });
    saved = [];
    return new HttpResponse(null, { status: 204 });
  }),
);

beforeAll(() => {
  server.listen({ onUnhandledRequest: 'error' });
  // jsdom has no File.text().
  File.prototype.text ??= function (this: File) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = () => reject(reader.error);
      reader.readAsText(this);
    });
  };
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) { this.setAttribute('open', ''); };
    HTMLDialogElement.prototype.close = function (this: HTMLDialogElement) {
      this.removeAttribute('open');
      this.dispatchEvent(new Event('close'));
    };
  }
});
afterEach(() => server.resetHandlers());
afterAll(() => server.close());
beforeEach(() => {
  queryCache.clear();
  would = 'imported';
  saved = [];
  calls.length = 0;
});

const file = (text = '{"one":1}', name = 'session.json') => new File([text], name, { type: 'application/json' });

function open() {
  render(<MemoryRouter><ToastProvider><AgentSessionsPage /></ToastProvider></MemoryRouter>);
  return userEvent.setup();
}

async function inspect(user: ReturnType<typeof userEvent.setup>, chosen = file()) {
  await user.upload(await screen.findByLabelText('Session file'), chosen);
  return screen.findByRole('region', { name: 'What the file contains' });
}

describe('Agent sessions page', () => {
  it('shows counts, tools, time range and gaps before anything is saved', async () => {
    const user = open();
    expect(screen.getByRole('heading', { level: 1, name: 'Agent sessions' })).toBeInTheDocument();
    expect(screen.getByText('The file lists what the agent did. It does not contain prompts, code or file contents.')).toBeInTheDocument();
    const found = await inspect(user);
    for (const text of ['acme/shop', 'Bash (7)', 'pytest (4)', '3 passed, 1 failed, 0 unknown', '#42']) {
      expect(within(found).getByText(text)).toBeInTheDocument();
    }
    expect(within(found).getByText(/Dec 22, 2026.*to.*Dec 22, 2026/)).toBeInTheDocument();
    expect(within(found).getByText(/2 tool calls have no recorded result/)).toBeInTheDocument();
    expect(within(found).getByText(/built-in tools were available is not recorded/i)).toBeInTheDocument();
    expect(within(found).getByText('Models').nextSibling).toHaveTextContent('claude-haiku-5-5');
    expect(within(found).getByText('Instruction files in its folder').nextSibling).toHaveTextContent('CLAUDE.md ab12cd34, AGENTS.md (could not be read)');
    expect(calls.map(call => call.method)).toEqual(['inspect']);
  });

  it('lets the person open every field of every event', async () => {
    const user = open();
    const found = await inspect(user);
    await user.click(within(found).getByRole('button', { name: 'Show all 3 events' }));
    const events = within(found).getByRole('table', { name: 'Every event in the file' });
    expect(within(events).getAllByRole('row')).toHaveLength(4);
    expect(within(found).getByRole('group', { name: 'Events, scrollable' })).toHaveAttribute('tabindex', '0');
    for (const text of [/programs: pytest, tail/, /duration_ms: 1200/, 'session_started']) {
      expect(within(events).getByText(text)).toBeInTheDocument();
    }
  });

  it('shows a long file in parts, so every event can still be reached', async () => {
    const events = Array.from({ length: 450 }, (_, i) => ({ seq: i + 1, at: RECORD.started_at, kind: 'request_received' }));
    server.use(http.post(`${API}/inspect`, () => HttpResponse.json({
      digest: DIGEST, would, summary: { ...SUMMARY, event_count: 450 }, record: { ...RECORD, events },
    })));
    const user = open();
    const found = await inspect(user);
    await user.click(within(found).getByRole('button', { name: 'Show all 450 events' }));
    expect(within(found).getAllByRole('row')).toHaveLength(201);
    await user.click(within(found).getByRole('button', { name: 'Next' }));
    await user.click(within(found).getByRole('button', { name: 'Next' }));
    expect(within(found).getByText('Events 401 to 450 of 450')).toBeInTheDocument();
    expect(within(found).getByRole('button', { name: 'Next' })).toBeDisabled();
  });

  it('imports only after the person confirms, with the inspected digest', async () => {
    const user = open();
    await inspect(user, file('{"mine":true}'));
    expect(calls).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: 'Import this session' }));
    expect(await screen.findByText('Session imported.')).toBeInTheDocument();
    expect(calls[1]).toEqual({ method: 'import', digest: DIGEST, body: '{"mine":true}' });
    expect(await screen.findByRole('table', { name: 'Imported sessions' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'What the file contains' })).not.toBeInTheDocument();
  });

  it('asks to inspect again when a different file is chosen', async () => {
    const user = open();
    await inspect(user, file('{"first":1}'));
    await user.upload(screen.getByLabelText('Session file'), file('{"second":1}', 'other.json'));
    await waitFor(() => expect(calls.map(call => call.body)).toEqual(['{"first":1}', '{"second":1}']));
    expect(await screen.findByText('other.json')).toBeInTheDocument();
    server.use(http.post(API, () => HttpResponse.json({ detail: { code: 'digest_changed', where: '' } }, { status: 409 })));
    await user.click(screen.getByRole('button', { name: 'Import this session' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The file changed after you checked it. Choose it again.');
    expect(screen.queryByRole('button', { name: 'Import this session' })).not.toBeInTheDocument();
  });

  it('ignores an answer about a file that is no longer chosen', async () => {
    let release = () => {};
    const held = new Promise<void>(resolve => { release = resolve; });
    server.use(http.post(`${API}/inspect`, async ({ request }) => {
      const first = (await request.text()).includes('first');
      if (first) await held;
      return HttpResponse.json({ digest: first ? 'e'.repeat(64) : DIGEST, summary: SUMMARY, record: RECORD, would });
    }));
    const user = open();
    const picker = await screen.findByLabelText('Session file');
    await user.upload(picker, file('{"first":1}'));
    await user.upload(picker, file('{"second":1}', 'other.json'));
    await screen.findByText('other.json');
    release();
    await new Promise(resolve => setTimeout(resolve, 50));
    await user.click(screen.getByRole('button', { name: 'Import this session' }));
    await waitFor(() => expect(calls.at(-1)).toEqual({ method: 'import', digest: DIGEST, body: '{"second":1}' }));
  });

  it.each([
    ['unchanged', 'This session is already imported. Importing it again changes nothing.', false],
    ['older_than_stored', 'You already imported a newer file for this session. This one will not replace it.', false],
    ['conflict', 'This session conflicts with one already in Aether, so it cannot be imported.', false],
    ['import_blocked', 'This session was erased after a privacy request, so it cannot be imported again.', false],
    ['too_many_sessions', 'You already have 500 saved sessions. Delete one, then choose this file again.', false],
    ['replaced', 'This is a newer file for a session you already imported. It will replace the saved one.', true],
  ])('says when a file is %s', async (outcome, message, importable) => {
    would = outcome;
    const user = open();
    const found = await inspect(user);
    expect(within(found).getByText(message)).toBeInTheDocument();
    expect(screen.queryAllByRole('button', { name: 'Import this session' })).toHaveLength(importable ? 1 : 0);
  });

  it.each([
    [422, { code: 'invalid_value', where: 'events.1.prompt' }, /not a valid session file.*events\.1\.prompt/],
    [413, { code: 'too_large', where: '' }, /larger than 5 MB/],
    [403, { code: 'person_required', where: '' }, /sign in/i],
  ])('says why a file is refused with %s', async (status, detail, message) => {
    server.use(http.post(`${API}/inspect`, () => HttpResponse.json({ detail }, { status })));
    const user = open();
    await user.upload(await screen.findByLabelText('Session file'), file());
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.queryByRole('button', { name: 'Import this session' })).not.toBeInTheDocument();
  });

  it.each([
    ['the answer is lost', () => HttpResponse.error()],
    ['the answer cannot be read', () => HttpResponse.json({ unexpected: true })],
    ['the server fails', () => new HttpResponse(null, { status: 500 })],
  ])('does not claim nothing changed when %s, and reloads the list', async (_, answer) => {
    server.use(http.post(API, () => { saved = [SAVED]; return answer(); }));
    const user = open();
    await user.click(within(await inspect(user)).getByRole('button', { name: 'Import this session' }));
    expect(await screen.findByText(/not known whether this worked/)).toBeInTheDocument();
    expect(screen.queryByText(/Nothing was changed/)).not.toBeInTheDocument();
    expect(await screen.findByRole('table', { name: 'Imported sessions' })).toHaveTextContent('acme/shop');
  });

  it.each([
    [401, /Sign in again/],
    [403, /do not have permission/],
  ])('explains a %i answer instead of calling it a lost connection', async (status, text) => {
    server.use(http.post(`${API}/inspect`, () => HttpResponse.json({ detail: 'Permission required: write' }, { status })));
    const user = open();
    await user.upload(await screen.findByLabelText('Session file'), file());
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByText(/could not be reached/)).not.toBeInTheDocument();
  });

  it('keeps every fact about a saved session beside its repository on a phone', async () => {
    saved = [SAVED];
    open();
    const table = await screen.findByRole('table', { name: 'Imported sessions' });
    const [repository, ...others] = within(table).getAllByRole('columnheader');
    expect(repository).toHaveTextContent('Repository');
    // Wide screens give these their own column; a phone shows them in the first cell instead.
    for (const name of ['Started', 'Events', 'Deleted automatically']) {
      expect(others.find(header => header.textContent === name)).toHaveClass('hidden', 'md:table-cell');
    }
    const [first] = within(table).getAllByRole('cell');
    expect(first).toHaveTextContent(/acme\/shop.*Started Dec 22, 2026.*3 events.*Deleted automatically Mar 22, 2027/);
    expect(within(table).getAllByRole('button')).toHaveLength(1);
  });

  it('confirms before deleting a session', async () => {
    saved = [SAVED];
    const user = open();
    const remove = await screen.findByRole('button', { name: /^Delete the session from .*acme\/shop/ });
    await user.click(remove);
    await user.click(screen.getByRole('button', { name: 'Keep session' }));
    expect(calls).toEqual([]);
    await user.click(remove);
    await user.click(screen.getByRole('button', { name: 'Delete session' }));
    expect(await screen.findByText('No sessions imported yet')).toBeInTheDocument();
    expect(calls).toEqual([{ method: 'delete' }]);
  });

  it('checks the open file again once its session is deleted, so it can be imported', async () => {
    saved = [SAVED];
    would = 'unchanged';
    const user = open();
    const found = await inspect(user);
    expect(within(found).queryByRole('button', { name: 'Import this session' })).not.toBeInTheDocument();
    would = 'imported';
    await user.click(await screen.findByRole('button', { name: /^Delete the session/ }));
    await user.click(screen.getByRole('button', { name: 'Delete session' }));
    expect(await screen.findByRole('button', { name: 'Import this session' })).toBeEnabled();
    expect(screen.queryByText(/already imported/)).not.toBeInTheDocument();
    expect(screen.getByText('Session deleted.')).toBeInTheDocument();
    expect(calls.map(call => call.method)).toEqual(['inspect', 'delete', 'inspect']);
  });

  it('moves keyboard focus to the result when the button that was used disappears', async () => {
    const user = open();
    await user.click(within(await inspect(user)).getByRole('button', { name: 'Import this session' }));
    const imported = await screen.findByText('Session imported.');
    await waitFor(() => expect(document.activeElement).toContainElement(imported));
    expect(document.activeElement).not.toBe(document.body);
    await user.click(await screen.findByRole('button', { name: /^Delete the session/ }));
    await user.click(screen.getByRole('button', { name: 'Delete session' }));
    const deleted = await screen.findByText('Session deleted.');
    await waitFor(() => expect(document.activeElement).toContainElement(deleted));
    expect(document.activeElement).not.toBe(document.body);
  });

  it('moves keyboard focus to the reason when an import fails', async () => {
    server.use(http.post(API, () => new HttpResponse(null, { status: 500 })));
    const user = open();
    await user.click(within(await inspect(user)).getByRole('button', { name: 'Import this session' }));
    const reason = await screen.findByRole('alert');
    await waitFor(() => expect(document.activeElement).toContainElement(reason));
    expect(document.activeElement).not.toBe(document.body);
  });

  it('gives the empty list a hint that is dark enough to read', async () => {
    open();
    const hint = await screen.findByText('Choose a session file above to check it and import it.');
    expect(hint).toHaveClass('text-text-secondary');
  });

  it('opens a saved session in the Flight Recorder', async () => {
    saved = [SAVED];
    open();
    expect(await screen.findByRole('link', { name: /^Open the session from .* in acme\/shop$/ }))
      .toHaveAttribute('href', `/explore?view=flight&session=${REF}`);
  });

  it('says why a session cannot be deleted', async () => {
    saved = [SAVED];
    server.use(http.delete(`${API}/${REF}`, () => HttpResponse.json({ detail: { code: 'legal_hold', where: '' } }, { status: 409 })));
    const user = open();
    await user.click(await screen.findByRole('button', { name: /^Delete the session/ }));
    await user.click(screen.getByRole('button', { name: 'Delete session' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('This session is on legal hold and cannot be deleted.');
  });

  it('works by keyboard and names every control', async () => {
    saved = [SAVED];
    const user = open();
    await inspect(user);
    const confirm = screen.getByRole('button', { name: 'Import this session' });
    confirm.focus();
    await user.keyboard('{Enter}');
    expect(await screen.findByText('Session imported.')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Session imported.');
    const remove = await screen.findByRole('button', { name: /^Delete the session/ });
    remove.focus();
    await user.keyboard('{Enter}');
    expect(screen.getByRole('dialog', { name: 'Delete this session?' })).toBeInTheDocument();
    for (const control of screen.getAllByRole('button')) expect(control).toHaveAccessibleName();
    const levels = screen.getAllByRole('heading').map(heading => Number(heading.tagName[1]));
    expect(levels[0]).toBe(1);
    levels.forEach((level, i) => expect(level - (levels[i - 1] ?? 0)).toBeLessThanOrEqual(1));
  });

  it('says when saved sessions cannot be loaded, and never calls that empty', async () => {
    server.use(http.get(API, () => HttpResponse.json({ message: 'down' }, { status: 503 })));
    open();
    expect(await screen.findByText('Sessions could not be loaded')).toBeInTheDocument();
    expect(screen.queryByText('No sessions imported yet')).not.toBeInTheDocument();
  });

  it('explains that import is turned off when the routes are missing', async () => {
    server.use(http.get(API, () => HttpResponse.json({ detail: 'ROUTE_POLICY_UNKNOWN_ROUTE' }, { status: 403 })));
    open();
    expect(await screen.findByText('Agent session import is turned off')).toBeInTheDocument();
    expect(screen.queryByLabelText('Session file')).not.toBeInTheDocument();
  });
});

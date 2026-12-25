import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

import { describe, expect, it, vi } from 'vitest';

import { OriginReporter, type OriginRecord } from './index';

const FIXTURE = path.resolve(__dirname, '../../../../tests/fixtures/origin/reporter-v1.json');
const NOW = new Date('2026-12-19T12:00:00.000Z');

function reporter(answers: Array<number | Error> = [], extra: object = {}) {
  const bodies: OriginRecord[] = [];
  const send = vi.fn(async (_url: unknown, init?: { body?: unknown }) => {
    const answer = answers.shift() ?? 201;
    if (answer instanceof Error) throw answer;
    bodies.push(JSON.parse(String(init?.body)));
    return new Response('{}', { status: answer });
  });
  const origins = new OriginReporter({
    endpoint: 'https://api.example/', apiKey: 'k', namespace: 'shop-bot/prod-1', now: () => NOW, fetch: send as unknown as typeof fetch, ...extra,
  });
  return { origins, bodies, send };
}

const START = { issuer: 'https://idp.example', producer: 'shop-bot', triggerKind: 'human' as const, runId: 'run-1' };

describe('OriginReporter', () => {
  it('reports the whole chain of an instrumented task, as the shared fixture has it', async () => {
    const { origins } = reporter();
    const run = origins.start({ ...START, externalSubject: 'sub-1', agent: 'planner', rootTask: 'task-1', surface: 'cli', session: 's-1' });
    const child = run.child({ runId: 'run-2', agent: 'buyer' });
    const askedBy = child.model({ actionId: 'a1', invocationId: 'i1', requestedModel: 'model-a', servedModel: 'model-a-1', provider: 'example', retries: 1, finishReason: 'stop' });
    await expect(child.call({ destination: 'shop', protocol: 'https', requestId: 'req-1' }, async () => { throw new Error('no answer'); })).rejects.toThrow('no answer');
    const { value, entry } = await child.call({ destination: 'shop', protocol: 'https', attempt: 2, capability: 'orders.create', askedBy },
      async () => new Response('{}', { status: 201, headers: { 'x-correlation-id': 'req-1', 'x-aether-origin-receipt': 'aor1.x.y' } }));
    expect(value.status).toBe(201);
    child.effect(entry, { resourceNamespace: 'shop:orders', objectId: 'o-1', result: 'created', operationId: 'op-1' });
    expect(origins.pending()).toEqual(JSON.parse(readFileSync(FIXTURE, 'utf8')));
  });

  it('reads a receipt from an Access Kit or MCP answer, and a refusal as a refusal', async () => {
    const { origins } = reporter();
    const run = origins.start(START);
    await run.call({ destination: 'aether', protocol: 'mcp' },
      () => ({ structuredContent: { interaction: { api_request_id: 'req-9', origin_receipt: 'aor1.a.b' } } }));
    await run.call({ destination: 'aether', protocol: 'mcp', requestId: 'req-10' }, () => ({ isError: true }));
    const [first, second] = origins.pending().slice(2);
    expect(first).toMatchObject({ request_id: 'req-9', receipt: 'aor1.a.b', status: 'accepted' });
    expect(second).toMatchObject({ request_id: 'req-10', status: 'rejected' });
    expect(second).not.toHaveProperty('receipt');
  });

  it('keeps what it could not send, in order, and sends the same record again', async () => {
    const { origins, bodies } = reporter([201, new Error('offline'), 503, 201]);
    origins.start(START);
    expect(await origins.flush()).toEqual({ sent: 1, waiting: 1, refused: 0, dropped: 0 });
    expect((await origins.flush()).waiting).toBe(1);
    expect(await origins.flush()).toEqual({ sent: 2, waiting: 0, refused: 0, dropped: 0 });
    expect(bodies[1]).toEqual(bodies[2]);
  });

  it('counts a refused record once and goes on', async () => {
    const { origins, send } = reporter([422, 409]);
    origins.start(START);
    expect(await origins.flush()).toEqual({ sent: 0, waiting: 0, refused: 2, dropped: 0 });
    expect(send).toHaveBeenCalledTimes(2);
  });

  it('sends each record once when two flushes overlap', async () => {
    const { origins, send } = reporter();
    origins.start(START);
    await Promise.all([origins.flush(), origins.flush()]);
    expect(send).toHaveBeenCalledTimes(2);
  });

  it('keeps unsent records over a restart and says when the file was damaged', async () => {
    const spoolFile = path.join(mkdtempSync(path.join(tmpdir(), 'origins-')), 'waiting.jsonl');
    const first = reporter([], { spoolFile }).origins;
    first.start(START);
    const second = reporter([], { spoolFile }).origins;
    expect(second.pending()).toEqual(first.pending());
    await second.flush();
    expect(readFileSync(spoolFile, 'utf8')).toBe('');
    writeFileSync(spoolFile, '{broken\n');
    expect(reporter([], { spoolFile }).origins.health()).toMatchObject({ waiting: 0, dropped: 1 });
  });

  it('gives equal local IDs on two installations, and two siblings, records of their own', () => {
    const ids = ['a', 'b'].flatMap((namespace) => {
      const { origins } = reporter([], { namespace });
      const run = origins.start(START);
      for (const runId of ['c1', 'c2']) run.child({ runId }).entry({ destination: 'd', protocol: 'https', requestId: '1', status: 'accepted' });
      return origins.pending().map((record) => record.record_id);
    });
    expect(new Set(ids).size).toBe(ids.length);
  });
});

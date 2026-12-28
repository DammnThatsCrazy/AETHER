import test from 'node:test';
import assert from 'node:assert/strict';
import { evidenceChecklist, reviewOperations } from '../scripts/fidelity_operations.mjs';

function rehearsal() {
  const scope = { tenant: 'fixture', revision: 'fixture-build', environment: 'local', runId: 'private-run-1234' };
  const at = ms => new Date(Date.UTC(2026, 0, 1, 3) + ms).toISOString();
  const jobs = [0, 1].map(i => ({
    ...scope, type: 'agent_lineage.reconcile', scheduled: at(i * 3600000),
    key: 'agent_lineage:fixture:202601010' + (3 + i), jobId: 'job-' + i, full: i === 0,
    status: 'succeeded', started: at(i * 3600000 + 1), finished: at(i * 3600000 + 5),
  }));
  const alert = { ...scope, destination: 'local-inbox', alertId: 'risk-1', correlation: 'correlation',
    sent: at(0), attempts: 2 };
  // The receiver stored the first attempt before the acknowledgement was lost.
  const inbox = new Map();
  for (let i = 0; i < alert.attempts; i++) {
    if (!inbox.has(alert.alertId)) inbox.set(alert.alertId, {
      ...alert, received: at(100), status: 'received', receiptId: 'receipt-1',
    });
  }
  const replica = (pid, ms) => ({ pid, checkpoint: 'checkpoint-1', started: at(ms), finished: at(ms + 100),
    mode: 'restored', facts_applied: 0, errors: 0, reads: 50, matched: true });
  return { ...scope, withinMs: 200, minimumReads: 50,
    flag: { ...scope, name: 'attribution_graph_v1', configured: true, observed: true },
    jobs, alert, receipts: [...inbox.values()],
    recovery: { ...scope, checkpoint: 'checkpoint-1', simultaneous: [replica(1, 0), replica(2, 50)],
      restart: [replica(3, 200), replica(4, 210)] } };
}

test('one receipt after a retry, consecutive jobs, two overlapping reads and a fresh restart', () => {
  const result = reviewOperations(rehearsal());
  for (const key of ['attribution', 'workers', 'received', 'replicas']) assert.equal(result[key], true);
  assert.equal(result.certified, false);
});

test('wrong build, malformed activation and missing runtime observation cannot establish rollout', () => {
  for (const patch of [{ revision: 'old' }, { configured: 'true' }, { observed: null }]) {
    const e = rehearsal();
    Object.assign(e.flag, patch);
    assert.equal(reviewOperations(e).attribution, false);
  }
});

test('scheduler evidence requires a full and incremental run with unique receipts', () => {
  for (const patch of [{ status: 'failed' }, { full: false }, { tenant: 'other' },
    { key: 'wrong' }, { jobId: 'job-1' }, { started: 'malformed' }]) {
    const e = rehearsal();
    Object.assign(e.jobs[0], patch);
    assert.equal(reviewOperations(e).workers, false);
  }
});

test('a send, foreign receipt, duplicate or late receipt cannot establish delivery', () => {
  const e = rehearsal();
  const [r] = e.receipts;
  for (const receipts of [[], [r, r], [{ ...r, tenant: 'other' }], [{ ...r, status: 'sent' }],
    [{ ...r, correlation: 'other' }], [{ ...r, received: '2026-01-01T03:00:00.201Z' }]]) {
    assert.equal(reviewOperations({ ...e, receipts }).received, false);
  }
});

test('reject serial reads, process reuse, replay, drift, errors or inadequate load', () => {
  for (const patch of [{ pid: 1 }, { checkpoint: 'different' }, { mode: 'full' }, { reads: 0 }, { matched: false }, { errors: 1 },
    { facts_applied: 1 }, { started: '2026-01-01T03:00:00.305Z' }]) {
    const e = rehearsal();
    Object.assign(e.recovery.restart[1], patch);
    assert.equal(reviewOperations(e).replicas, false);
  }
});

test('evidence is aggregate only and every certification requires independent review', () => {
  const data = rehearsal();
  const report = evidenceChecklist(data, null, null);
  assert.equal(Object.keys(report.checks).length, 7);
  for (const check of Object.values(report.checks)) assert.equal(check.status, 'open');
  assert.equal(report.certified, false);
  assert.equal(report.localRehearsal, true);
  assert.equal(report.checks.recovery.evidence.observed, true);
  assert.equal(report.checks.identity.evidence.sufficientForReview, false);
  assert.equal(report.checks.behavior.evidence.brier, null);
  assert.equal(report.checks.risk.evidence.statisticalGate, false);
  assert.equal(JSON.stringify(report).includes(data.runId), false);
});

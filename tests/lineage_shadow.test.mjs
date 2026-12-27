import test from 'node:test';
import assert from 'node:assert/strict';
import { compareWindows, evaluate } from '../scripts/lineage_shadow.mjs';

const sample = (current = {}, previous = 0) => ({
  tenant: 'local', principal: 'p', source: 'seeded', confirmed: false, asOf: 5,
  windows: Array.from({ length: 5 }, (_, i) => ({
    start: i, end: i + 1, complete: true, events: 100, denied: previous,
    ...(i === 4 ? { agents: 10, outOfScope: 0, revoked: 0, denied: 6, ...current } : {}),
  })),
});
const bundle = { tenant: 'local', source: 'seeded', trainingIds: [] };

test('isolated noise and persistent weak evidence move in opposite directions', () => {
  const isolated = compareWindows(sample());
  assert.equal(isolated.baseline, true);
  assert.equal(isolated.candidate, false);
  const persistent = sample({ denied: 1 }, 6);
  persistent.windows.reverse();
  const check = compareWindows(persistent);
  assert.equal(check.baseline, false);
  assert.equal(check.candidate, true);
  assert.equal(check.evidence.rate, 0.05);
  assert.equal(check.uncertain, true);
});

test('revocation, violations and bursts bypass smoothing', () => {
  for (const [patch, reason] of [
    [{ revoked: 1, agents: 2 }, 'revocation'],
    [{ outOfScope: 1, denied: 0 }, 'scope'],
    [{ denied: 15 }, 'burst'],
  ]) {
    const check = compareWindows(sample(patch));
    assert.equal(check.reason, reason);
    assert.equal(check.candidate, true);
    assert.equal(check.scopeReview, reason === 'scope');
  }
  assert.equal(compareWindows(sample({ agents: 4, denied: 20 })).candidate, false);
  assert.equal(compareWindows(sample({ revoked: 1, complete: false })).candidate, true);
});

test('a sudden rise after quiet history bypasses pooling at the onset boundary', () => {
  for (const denied of [10, 12]) {
    const row = compareWindows(sample({ denied }, 1));
    assert.equal(row.reason, 'onset');
    assert.equal(row.candidate, true);
  }
  assert.equal(compareWindows(sample({ denied: 12 }, 2)).candidate, false);
  assert.equal(compareWindows(sample({ denied: 4, events: 40 })).candidate, false);
});

test('a smaller abrupt increase can still be a miss and must be counted', () => {
  const r = evaluate({ ...bundle, risk: [{ ...sample({ denied: 9 }), confirmed: true }] });
  assert.equal(r.risk.introduced, 1);
  assert.equal(r.risk.candidate.fn, 1);
  assert.equal(r.risk.candidate.falsePositive, null);
  assert.equal(r.risk.upperBoundsMeetTargets, false);
  assert.equal(r.certified, false);
});

test('short, incomplete and sparse history use the current policy', () => {
  const row = sample();
  row.windows[0].complete = false;
  assert.equal(compareWindows(row).reason, 'fallback');
  row.windows.shift();
  assert.equal(compareWindows(row).candidate, true);
  const sparse = sample();
  for (const w of sparse.windows) w.events = 9;
  sparse.windows[4].denied = 1;
  assert.equal(compareWindows(sparse).reason, 'fallback');
  const report = evaluate({ ...bundle, risk: [sample({ complete: false })] });
  assert.equal(report.risk.excluded, 1);
  assert.equal(report.risk.candidate.negatives, 0);
});

test('scope flags among negative cases stay visible in the false-positive count', () => {
  const example = sample({ outOfScope: 1, denied: 0 });
  const { risk } = evaluate({ ...bundle, risk: [example] });
  assert.equal(risk.scopeFalsePositives, 1);
  assert.equal(risk.candidate.fp, 1);
  assert.equal(risk.scopeReview, 1);
});

test('pooled rates use event counts, not the mean of window percentages', () => {
  const row = sample({ denied: 1, events: 1 });
  row.windows[0].events = 1000;
  assert.equal(compareWindows(row).evidence.rate, 1 / 1301);
});

test('reject overlapping, future, ambiguous and training cases', () => {
  const row = sample();
  assert.throws(() => compareWindows({ ...row, asOf: 4 }));
  assert.throws(() => compareWindows({ ...row, windows: [...row.windows, row.windows[1]] }));
  assert.throws(() => evaluate({ ...bundle, risk: [row, row] }));
  assert.throws(() => evaluate({ ...bundle, risk: [row], trainingIds: ['p'] }));
  assert.throws(() => evaluate({ ...bundle, risk: [row], tenant: 'other' }));
  assert.throws(() => evaluate({ ...bundle, risk: [row], source: 'adjudicated' }));
  assert.throws(() => compareWindows(sample({ revoked: false })));
});

test('score reliability keeps identity and behavior labels separate and omits identifiers', () => {
  const row = { ...sample(), principal: 'private-id', score: 0.75, confirmed: true };
  const r = evaluate({ ...bundle, identity: [row], behavior: [{ ...row, confirmed: false }] });
  assert.equal(r.identity.brier, 0.0625);
  assert.equal(r.behavior.brier, 0.5625);
  assert.equal(r.identity.bins[0].enoughExamples, false);
  assert.equal(r.behavior.bins[0].observed.rate, 0);
  assert.equal(JSON.stringify(r).includes('private-id'), false);
  assert.throws(() => evaluate({ ...bundle, identity: [{ ...row, score: 1.2 }] }));
});

// Offline only. No network clients, writes, threshold fitting or alert dispatch.
// Compare the single-window baseline with the closed-window Risk360 rule. See DEVELOPMENT-FIDELITY.md.
const RATE = 0.05;
const POPULATION = 5;
const HISTORY = 5;
const LONG_HISTORY = 20;
const MIN_EVENTS = 50;
const BURST = 0.15;
const MIN_LABELS = 50;

function requireData(condition, reason) {
  if (!condition) throw new Error(reason);
}

function natural(value) {
  return Number.isSafeInteger(value) && value >= 0;
}

function key(value) {
  return typeof value === 'string' && value.trim().length > 0;
}

function usable(w) {
  return w && w.complete === true && natural(w.events) && w.events > 0 &&
    natural(w.denied) && w.denied <= w.events;
}

// Wilson 95% interval for independent binary trials. A descriptive indicator,
// not an assumption that events from the same agent are independent.
export function interval(numerator, denominator) {
  if (!denominator) return null;
  const p = numerator / denominator;
  const z = 1.96;
  const scale = 1 + z ** 2 / denominator;
  const mid = (p + z ** 2 / (2 * denominator)) / scale;
  const half = z * Math.sqrt((p * (1 - p) + z ** 2 / (4 * denominator)) / denominator) / scale;
  return { rate: p, lower: numerator === 0 ? 0 : Math.max(0, mid - half),
    upper: numerator === denominator ? 1 : Math.min(1, mid + half) };
}

function rate(value, total) {
  return Math.round(1e6 * value / total) / 1e6;
}

// A case contains pre-aggregated, non-overlapping windows for one principal.
// Compare the last five windows with the previous fifteen, never with an
// overlapping sample. The backend uses the same three-standard-error rule.
function shifted(n, d, priorN, priorD) {
  const p = (d + priorD) / (n + priorN);
  return (d / n - priorD / priorN) ** 2 > 9 * p * (1 - p) * (1 / n + 1 / priorN);
}

export function compareWindows({ asOf, windows }) {
  requireData(natural(asOf) && Array.isArray(windows) && windows.length, 'missing as-of or windows');
  const ordered = [...windows].sort((a, b) => a.start - b.start);
  let end = -1;
  for (const w of ordered) {
    requireData(natural(w.start) && natural(w.end) && w.start < w.end &&
      w.start >= end && w.end <= asOf, 'overlap, duplicate or invalid window');
    end = w.end;
  }
  const current = ordered.at(-1);
  requireData(end === asOf, 'no current window');
  const { agents, outOfScope, revoked } = current;
  requireData(natural(agents) && natural(outOfScope) && outOfScope <= agents && natural(revoked),
    'missing or invalid population, scope or revocation counts');
  const population = agents >= POPULATION;
  const violation = population && rate(outOfScope, agents) >= RATE;
  const immediate = revoked > 0 || violation;
  if (!usable(current)) {
    return { baseline: immediate && population ? true : null, fiveWindow: immediate ? true : null, candidate: immediate ? true : null,
      reason: 'incomplete_current', evidence: null };
  }

  const raw = rate(current.denied, current.events);
  const baseline = population && (immediate || raw >= RATE);
  const width = current.end - current.start;
  function pool(length) {
    const rows = ordered.slice(-length);
    if (rows.length !== length || !rows.every((w, i) =>
      usable(w) && w.end - w.start === width && w.end === asOf - (length - 1 - i) * width)) return null;
    const n = rows.reduce((sum, w) => sum + w.events, 0);
    const d = rows.reduce((sum, w) => sum + w.denied, 0);
    requireData(natural(n) && natural(d), 'unsafe pooled counts');
    return n >= MIN_EVENTS ? { n, d } : null;
  }
  const recent = pool(HISTORY);
  const full = recent && pool(LONG_HISTORY);
  const priorN = full && full.n - recent.n;
  const priorD = full && full.d - recent.d;
  const extended = full && priorN >= MIN_EVENTS;
  const change = extended && shifted(recent.n, recent.d, priorN, priorD);
  const selected = extended && !change ? full : recent;
  const evidence = selected ? interval(selected.d, selected.n) : interval(current.denied, current.events);
  const burst = current.denied / current.events >= BURST;
  const supported = current.events >= MIN_EVENTS && current.denied >= 5;
  const onset = recent && supported && current.denied / current.events >= 0.10 &&
    recent.n - current.events >= MIN_EVENTS &&
    (recent.d - current.denied) / (recent.n - current.events) <= 0.01;
  const newOnset = extended && supported && current.denied / current.events >= RATE &&
    (full.d - current.denied) / (full.n - current.events) <= 0.01 &&
    shifted(current.events, current.denied, full.n - current.events, full.d - current.denied);
  const fiveWindow = immediate || (population && (burst || onset ||
    (recent ? rate(recent.d, recent.n) : raw) >= RATE));
  const denial = population && (burst || onset || newOnset ||
    (selected ? rate(selected.d, selected.n) : raw) >= RATE);
  const candidate = immediate || denial;
  // Keep all scope violations visible. Break out cases with no other trigger.
  const scopeOnly = violation && !revoked && !denial;
  const scopeReview = scopeOnly && raw < RATE;
  const uncertain = !recent || (evidence.lower <= RATE && evidence.upper >= RATE);
  return { baseline, fiveWindow, candidate, evidence, scopeReview, scopeOnly, uncertain,
    extendedHistory: Boolean(extended),
    windowsUsed: extended && !change ? LONG_HISTORY : recent ? HISTORY : 1,
    reason: revoked ? 'revocation' : violation ? 'scope' : population && burst ? 'burst' :
      population && (onset || newOnset) ? 'onset' : change ? 'recent_shift' :
      extended ? 'extended' : recent ? 'pooled' : 'fallback' };
}

function counts() {
  return { tp: 0, fp: 0, tn: 0, fn: 0 };
}

function count(c, label, flagged) {
  c[(flagged === label ? 't' : 'f') + (flagged ? 'p' : 'n')]++;
}

function report(c) {
  const negatives = c.fp + c.tn;
  const positives = c.fn + c.tp;
  return { ...c, positives, negatives, sufficient: Math.min(positives, negatives) >= MIN_LABELS,
    falsePositive: interval(c.fp, negatives), falseNegative: interval(c.fn, positives) };
}

function risk(rows) {
  const baseline = counts();
  const candidate = counts();
  const fiveWindow = counts();
  const adaptiveChanges = { corrected: 0, introduced: 0 };
  const scopeOnly = { positiveLabels: 0, negativeLabels: 0 };
  const reasons = {};
  let scopeFalsePositives = 0, extendedCases = 0, hourlyCases = 0;
  let excluded = 0, uncertain = 0, scopeReview = 0, corrected = 0, introduced = 0;
  for (const row of rows) {
    const check = compareWindows(row);
    reasons[check.reason] = (reasons[check.reason] ?? 0) + 1;
    if (check.uncertain) uncertain++;
    if (check.scopeReview) scopeReview++;
    if (typeof row.confirmed !== 'boolean' || check.baseline === null || check.candidate === null) {
      excluded++;
      continue;
    }
    if (check.extendedHistory) {
      extendedCases++;
      // Gate inputs are UTC epoch seconds. Synthetic replays also allow ordinal windows.
      if (row.asOf % 3600 === 0 && row.windows.some(w => w.end === row.asOf && w.end - w.start === 3600)) {
        hourlyCases++;
      }
    }
    count(baseline, row.confirmed, check.baseline);
    count(candidate, row.confirmed, check.candidate);
    count(fiveWindow, row.confirmed, check.fiveWindow);
    if (check.fiveWindow !== check.candidate) {
      adaptiveChanges[check.candidate === row.confirmed ? 'corrected' : 'introduced']++;
    }
    if (check.scopeOnly) scopeOnly[row.confirmed ? 'positiveLabels' : 'negativeLabels']++;
    if (!row.confirmed && check.reason === 'scope') scopeFalsePositives++;
    if (check.candidate !== check.baseline) {
      if (check.candidate === row.confirmed) corrected++;
      else introduced++;
    }
  }
  const proposed = report(candidate);
  return { baseline: report(baseline), fiveWindow: report(fiveWindow), candidate: proposed,
    adaptiveChanges, scopeOnly, extendedCases, hourlyCases, excluded, uncertain, scopeReview,
    corrected, introduced, reasons, scopeFalsePositives,
    pointTargetsMet: proposed.sufficient && proposed.falsePositive.rate < 0.10 &&
      proposed.falseNegative.rate < 0.02,
    upperBoundsMeetTargets: proposed.sufficient && proposed.falsePositive.upper < 0.10 &&
      proposed.falseNegative.upper < 0.02 };
}

// Identity and behavior are separate tasks. Score reliability on unseen cases;
// never derive a label from the model's own score or combine the two tasks.
function reliability(rows) {
  const bins = Array.from({ length: 10 }, () => ({ n: 0, predicted: 0, positives: 0 }));
  let n = 0, squaredError = 0;
  for (const { score, confirmed } of rows) {
    if (typeof confirmed !== 'boolean' || score == null) continue;
    requireData(Number.isFinite(score) && score >= 0 && score <= 1, 'invalid confidence');
    const bin = bins[Math.min(9, Math.floor(score * 10))];
    bin.n++;
    bin.predicted += score;
    bin.positives += Number(confirmed);
    squaredError += (score - Number(confirmed)) ** 2;
    n++;
  }
  return { evaluated: n, excluded: rows.length - n, brier: n ? squaredError / n : null,
    bins: bins.flatMap(({ n, predicted, positives }, i) => n ? [{
      lowerScore: i / 10, n, meanScore: predicted / n, observed: interval(positives, n),
      enoughExamples: n >= MIN_LABELS,
    }] : []) };
}

export function evaluate(bundle) {
  const { tenant, source, trainingIds } = bundle;
  requireData(key(tenant) && ['seeded', 'adjudicated'].includes(source) &&
    Array.isArray(trainingIds) && trainingIds.every(key), 'missing tenant, source or training split');
  const training = new Set(trainingIds);
  function heldOut(task) {
    const rows = bundle[task] ?? [];
    requireData(Array.isArray(rows), 'expected a case list');
    const seen = new Set();
    for (const row of rows) {
      requireData(row.tenant === tenant && row.source === source && key(row.principal),
        'mixed tenant, source or missing principal');
      requireData(!training.has(row.principal) && !seen.has(row.principal),
        'training overlap or duplicate principal');
      seen.add(row.principal);
    }
    return rows;
  }
  const cases = heldOut('risk');
  const comparison = risk(cases);
  // A statistical gate cannot authenticate the labels or authorize a rollout.
  const riskGate = source === 'adjudicated' && comparison.hourlyCases === cases.length &&
    comparison.excluded === 0 && comparison.upperBoundsMeetTargets;
  return { source, mode: 'offline', certified: false, riskGate, risk: comparison,
    identity: reliability(heldOut('identity')), behavior: reliability(heldOut('behavior')) };
}

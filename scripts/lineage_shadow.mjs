// Offline only. No network clients, writes, threshold fitting or alert dispatch.
// Compare the single-window baseline with the closed-window Risk360 rule. See DEVELOPMENT-FIDELITY.md.
const RATE = 0.05;
const POPULATION = 5;
const HISTORY = 5;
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
  return { rate: p, lower: Math.max(0, mid - half), upper: Math.min(1, mid + half) };
}

function rate(value, total) {
  return Math.round(1e6 * value / total) / 1e6;
}

// A case contains pre-aggregated, non-overlapping windows for one principal.
// Only the last five equal-length, contiguous and complete windows may pool.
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
    return { baseline: immediate && population ? true : null, candidate: immediate ? true : null,
      reason: 'incomplete_current', evidence: null };
  }

  const raw = rate(current.denied, current.events);
  const baseline = population && (immediate || raw >= RATE);
  const recent = ordered.slice(-HISTORY);
  const width = current.end - current.start;
  const contiguous = recent.length === HISTORY && recent.every((w, i) =>
    usable(w) && w.end - w.start === width && w.end === asOf - (HISTORY - 1 - i) * width);
  const total = recent.reduce((n, w) => n + (usable(w) ? w.events : 0), 0);
  const denied = recent.reduce((n, w) => n + (usable(w) ? w.denied : 0), 0);
  requireData(natural(total) && natural(denied), 'unsafe pooled counts');
  const pool = contiguous && total >= MIN_EVENTS;
  const evidence = pool ? interval(denied, total) : interval(current.denied, current.events);
  const prior = total - current.events;
  const onset = pool && current.events >= MIN_EVENTS && current.denied >= 5 &&
    current.denied / current.events >= 0.10 && prior >= MIN_EVENTS &&
    (denied - current.denied) / prior <= 0.01;
  const burst = current.denied / current.events >= BURST;
  const candidate = immediate || (population && (burst || onset)) ||
    (pool ? population && rate(denied, total) >= RATE : baseline);
  // Record ambiguity for review. Never turn a scope violation into a benign label.
  const scopeReview = violation && !revoked && raw < RATE && evidence.rate < RATE;
  const uncertain = !pool || (evidence.lower <= RATE && evidence.upper >= RATE);
  return { baseline, candidate, evidence, scopeReview, uncertain,
    reason: revoked ? 'revocation' : violation ? 'scope' : population && burst ? 'burst' :
      population && onset ? 'onset' :
      pool ? 'pooled' : 'fallback' };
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
  const reasons = {};
  let scopeFalsePositives = 0;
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
    count(baseline, row.confirmed, check.baseline);
    count(candidate, row.confirmed, check.candidate);
    if (!row.confirmed && check.reason === 'scope') scopeFalsePositives++;
    if (check.candidate !== check.baseline) {
      if (check.candidate === row.confirmed) corrected++;
      else introduced++;
    }
  }
  const proposed = report(candidate);
  return { baseline: report(baseline), candidate: proposed, excluded, uncertain, scopeReview,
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
  return { source, mode: 'offline', certified: false, risk: risk(heldOut('risk')),
    identity: reliability(heldOut('identity')), behavior: reliability(heldOut('behavior')) };
}

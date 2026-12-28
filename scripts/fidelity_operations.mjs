// Offline review of one deployment's evidence. Never contacts the deployment.
// Passing these checks cannot authenticate a receipt or certify production.
const id = value => typeof value === 'string' && value.trim().length > 0;
const count = value => Number.isSafeInteger(value) && value >= 0;
const list = value => Array.isArray(value) ? value : [];
const time = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(value)
  && Number.isFinite(Date.parse(value)) && new Date(value).toISOString() === value ? Date.parse(value) : NaN;

function scheduled(rows, tenant) {
  if (rows.length < 2) return false;
  const ordered = [...rows].sort((a, b) => time(a?.scheduled) - time(b?.scheduled));
  const ids = new Set();
  let previous;
  let rebuild = false;
  for (const row of ordered) {
    const at = time(row?.scheduled);
    if (!Number.isFinite(at) || at % 3600000 || (previous !== undefined && at - previous !== 3600000)) return false;
    const bucket = row.scheduled.slice(0, 13).replace(/[-T]/g, '');
    const full = new Date(at).getUTCHours() === 3;
    if (row.key !== 'agent_lineage:' + tenant + ':' + bucket || row.full !== full ||
        row.type !== 'agent_lineage.reconcile' || !id(row.jobId) || ids.has(row.jobId) ||
        row.status !== 'succeeded' || !(at <= time(row.started) && time(row.started) <= time(row.finished))) {
      return false;
    }
    ids.add(row.jobId);
    previous = at;
    rebuild ||= full;
  }
  return rebuild && ordered.some(row => !row.full);
}

function delivery(alert, receipts, withinMs) {
  if (!id(alert?.alertId) || !id(alert.correlation) || !id(alert.destination) ||
      !count(withinMs) || !withinMs || !count(alert.attempts) || !alert.attempts ||
      receipts.length !== 1) return false;
  const receipt = receipts[0];
  const lag = time(receipt?.received) - time(alert.sent);
  return id(receipt?.receiptId) && receipt.alertId === alert.alertId &&
    receipt.correlation === alert.correlation && receipt.destination === alert.destination &&
    receipt.status === 'received' && lag >= 0 && lag <= withinMs;
}

function wave(records, minimumReads) {
  if (records.length < 2 || new Set(records.map(r => r?.pid)).size !== records.length) return false;
  if (!records.every(r => count(r?.pid) && r.pid > 0 && r.mode === 'restored' &&
      count(r.reads) && r.reads >= minimumReads && r.facts_applied === 0 && r.errors === 0 &&
      r.matched === true && time(r.started) < time(r.finished))) return false;
  return Math.max(...records.map(r => time(r.started))) < Math.min(...records.map(r => time(r.finished)));
}

export function reviewOperations(evidence) {
  const { revision, tenant, environment, runId, flag, alert, recovery, minimumReads, withinMs } = evidence;
  if (![revision, tenant, environment, runId].every(id)) throw new Error('missing run scope');
  const jobs = list(evidence.jobs);
  const receipts = list(evidence.receipts);
  const matches = row => row?.tenant === tenant && row?.revision === revision &&
    row?.environment === environment && row?.runId === runId;
  const attribution = matches(flag) && flag.name === 'attribution_graph_v1' &&
    flag.configured === true && flag.observed === true;
  const workers = jobs.every(matches) && scheduled(jobs, tenant);
  const received = matches(alert) && receipts.every(matches) && delivery(alert, receipts, withinMs);
  const simultaneous = list(recovery?.simultaneous);
  const restart = list(recovery?.restart);
  const replicas = matches(recovery) && count(minimumReads) && minimumReads > 0 &&
    id(recovery.checkpoint) &&
    [...simultaneous, ...restart].every(r => r?.checkpoint === recovery.checkpoint) &&
    wave(simultaneous, minimumReads) && wave(restart, minimumReads) &&
    Math.max(...simultaneous.map(r => time(r.finished))) <= Math.min(...restart.map(r => time(r.started))) &&
    restart.every(r => !simultaneous.some(s => s.pid === r.pid));
  return { certified: false, attribution, workers, received, replicas };
}

// Keep operational observations and independently labeled outcomes separate.
// Only copy aggregate counts from the identity evaluator. Its ordinal scores
// cannot be treated as probabilities in a Brier score.
export function evidenceChecklist(operations, evaluation, identity) {
  const observed = operations ? reviewOperations(operations) : {};
  const ordinal = identity?.schema_version === 'identity-confidence-calibration-evaluation.v2' &&
    identity.score_kind === 'identity_match_score' && count(identity.label_count);
  const reviewed = evaluation?.source === 'adjudicated';
  const risk = evaluation?.risk;
  const behavior = evaluation?.behavior;
  const open = (evidence, required) => ({ status: 'open', evidence, required });
  return {
    certified: false,
    checks: {
      identity: open({ reviewedPairs: ordinal ? identity.label_count : 0,
        sufficientForReview: Boolean(ordinal && identity.label_count > 0 &&
          identity.evidence_sufficient_for_policy_review === true) },
      'Independent same/different identity decisions with adequate band and source coverage.'),
      behavior: open({ reviewedOutcomes: reviewed ? behavior.evaluated : 0,
        brier: reviewed ? behavior.brier : null, bins: reviewed ? behavior.bins : [] },
      'Independent held-out behavior outcomes and probability reliability by score band.'),
      risk: open({ source: evaluation?.source ?? null, statisticalGate: evaluation?.riskGate === true,
        comparison: risk ?? null },
      'Adjudicated traffic with complete windows and upper error bounds below 10% and 2%.'),
      attribution: open({ observed: observed.attribution === true },
        'Boolean build flag and runtime observation on the same deployed revision.'),
      scheduling: open({ observed: observed.workers === true },
        'Hosted queue and handler records for consecutive full and incremental hours.'),
      delivery: open({ observed: observed.received === true },
        'Production sender and independent destination receipt within budget.'),
      recovery: open({ observed: observed.replicas === true },
        'Overlapping reads on hosted replicas before and after restart with no drift or replay.'),
    },
    localRehearsal: operations?.environment === 'local',
  };
}

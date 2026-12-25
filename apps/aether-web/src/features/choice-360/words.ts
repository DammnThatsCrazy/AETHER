import { listGaps, plural, productName } from '../flight-recorder/model';
import type { Look } from '../flight-recorder/drawing';
import { FACTS, type ExplainedDecision, type FactName, type Group, type Journey, type People } from './api';

const FACT_NAMES: Record<FactName, string> = {
  available: 'Available', permitted: 'Allowed', recommended: 'Recommended', selected: 'Chosen',
  attempted: 'Tried', replaced: 'Replaced', fulfilled: 'Request fulfilled',
};
const KNOWN: Record<string, string> = {
  observed: 'Recorded', partial: 'Partly recorded', claimed: 'Claimed by the agent', unknown: 'Unknown', not_recorded: 'Not recorded',
};
const RESULTS: Record<string, string> = {
  finished: 'Finished', succeeded: 'Finished', failed: 'Failed', not_permitted: 'Not permitted', no_result: 'No result recorded',
  not_attempted: 'Not tried', tried_earlier: 'Tried earlier', tried_later: 'Tried later', passed_over: 'Passed over', not_chosen: 'Not chosen',
  unknown: 'Unknown', not_recorded: 'Not recorded',
};
const TRIGGERS: Record<string, string> = {
  switched: 'The agent said that it switched', gave_up: 'The agent said that it gave up',
  failed: 'A tool call failed', not_permitted: 'A tool call was not permitted',
  selected_action: 'The agent chose an option', failed_execution: 'The agent chose, and it failed',
  escalated: 'The agent handed it to a person', constrained_non_action: 'The agent did nothing, because its options were blocked',
  abstained: 'The agent decided to do nothing', deferred: 'The agent put it off', unknown: 'What the agent decided is unknown',
};
const REASONS: Record<string, string> = {
  cheapest: 'it was the cheapest', cost: 'too costly', failed: 'it failed', instructed: 'it was told to', missing_capability: 'it could not do the job',
  not_permitted: 'it was not permitted', other: 'another reason', quality: 'the quality was not good enough', slow: 'too slow',
};
const VERDICTS = {
  supported: 'The record supports this.', contradicted: 'The record contradicts this.',
  unproven: 'Unproven: the record does not show whether this is true.',
} as const;
const BROKEN: Record<string, string> = {
  grant_not_active_at_action_time: 'the permission was not in force at that time',
  action_not_in_scope: 'it does not cover this kind of action', resource_not_in_scope: 'it does not cover what was acted on',
  max_transaction_exceeded: 'the amount was over the limit for one transaction', daily_limit_exceeded: 'the daily limit was passed',
  merchant_not_allowlisted: 'the merchant is not on its list', protocol_not_allowlisted: 'the protocol is not on its list',
  asset_not_allowlisted: 'the currency or asset is not on its list',
  human_approval_required_not_observed: "a person's approval was needed, and none is recorded",
};
const TRACKED_GAPS: Record<string, string> = {
  decision_actor_not_recorded: 'Which agent decided is not recorded.',
  objective_not_recorded: 'What the agent was trying to do is not recorded.',
  selected_action_not_recorded: 'Which option the agent chose is not recorded.',
  execution_not_recorded: 'Whether the agent carried it out is not recorded.',
  executed_option_not_recorded: 'Something ran, but which option it was is not recorded.',
  outcome_not_recorded: 'The outcome is not recorded.',
  candidate_set_not_recorded: 'The agent did not say that its list of options is complete.',
};

const say = (words: Record<string, string>, key: string) => words[key] ?? key.replace(/_/g, ' ');

export const known = (state: string) => say(KNOWN, state);
export const outcome = (state: string) => say(RESULTS, state);
/** Why an option was dropped. Null: nothing says why. */
export const reasonFor = (category: string | null) => (category ? say(REASONS, category) : 'reason unknown');
export const headline = (decision: ExplainedDecision) => say(TRIGGERS, decision.trigger);

/** The mark for a result, in the Flight Recorder's shapes. */
export function lookOf(state: string): Look {
  if (state === 'succeeded') return 'finished';
  return state === 'finished' || state === 'failed' || state === 'not_permitted' || state === 'no_result' ? state : 'event';
}

export const PEOPLE_NAMES: Record<People, string> = { groups: 'Groups only', work_only: 'Work only', full: 'Full' };

const JOURNEYS: Record<Exclude<Journey['state'], 'shown'>, string> = {
  withheld: 'Not shown: you may not see this person.',
  not_linked: 'Not shown: the record does not show that this person gave the agent its permission.',
  not_shared: "Not shown: this person's consent does not cover it.",
};
/** Why there is no list of what the person did, or null when there is one. */
export function noJourneyWords({ state, events }: Journey): string | null {
  if (state !== 'shown') return JOURNEYS[state];
  return events.length ? null : 'Nothing is recorded for that time.';
}
export const kindWords = (kind: string) => kind.replace(/_/g, ' ');

export function askedBy(decision: ExplainedDecision, group: Group = null): string {
  return decision.asked_by.map(({ kind, ref, state }) => {
    if (kind === 'person' && group?.state === 'known') return `Someone in ${group.name}`;
    if (kind === 'person' && group?.state === 'none_large_enough') return 'Someone, in no group large enough to name';
    if (kind === 'person') return state === 'withheld' ? 'A person you may not see' : state === 'ambiguous' ? 'More than one person was named' : ref ?? 'Person not recorded';
    return ref ? productName(ref) : 'Agent not recorded';
  }).join(' → ');
}

export function factWords(decision: ExplainedDecision, name: FactName): { readonly options: string; readonly state: string } {
  const { options, state } = decision.facts[name];
  if (name === 'selected' && options.length && decision.source === 'session') return { options: options.join('; '), state: 'Recorded as its next call' };
  if (name === 'replaced' && options.length && !decision.options.some(option => option.replaced_by)) {
    return { options: options.join('; '), state: `${known(state)}, which did not say what it switched to` };
  }
  if (options.length) return { options: options.join('; '), state: known(state) };
  if (name === 'replaced' && state === 'observed') return { options: 'Nothing. The next call used the same option.', state: known(state) };
  if (name === 'replaced' && state === 'claimed') return { options: 'Not said which', state: known(state) };
  return { options: '', state: known(state) };
}

export const factRows = (decision: ExplainedDecision) => FACTS.map(name => ({ name: FACT_NAMES[name], ...factWords(decision, name) }));

export const reasonWords = ({ reason }: ExplainedDecision) =>
  (reason ? `The agent said: ${say(REASONS, reason.category)}. ${VERDICTS[reason.verdict]}` : 'The agent gave no reason.');

const GRANTS: Record<string, string> = {
  applied: 'The permission it named was in force then.',
  not_in_force: 'The permission it named was not in force then.',
  not_cited: 'The agent did not name a permission.',
  not_on_record: 'The agent named a permission that Aether has no record of.',
  for_another_agent: 'The permission it named was given to another agent.',
  several: 'The agent named more than one permission.',
  unknown: 'Aether cannot tell whether the permission it named was in force then.',
};
/** How the permission that the agent named stood, or null where none can be recorded. */
export const grantWords = ({ grant }: ExplainedDecision): string | null => (grant ? GRANTS[grant] ?? null : null);

/** What the person who gave that permission said about it. Nothing is said about a party that the reader may not see. */
export const grantTerms = ({ on_behalf_of: party, purpose }: ExplainedDecision): readonly string[] => [
  ...(party?.ref ? [`It was given on behalf of ${party.ref}.`] : []),
  ...(purpose ? [`It was given for: ${purpose}.`] : []),
];

export function permissionWords({ status, reasons }: NonNullable<ExplainedDecision['permission']>): string {
  if (status === 'inside') return 'Within the recorded permission.';
  if (status === 'unknown') return 'Aether cannot tell whether this was within a permission.';
  const broken = reasons.flatMap(reason => BROKEN[reason] ?? []);
  return `Outside the recorded permission${broken.length ? `: ${broken.join('; ')}` : ''}. Aether reports this and did not stop it.`;
}

export function laterWords({ outcome: what, amount, currency }: ExplainedDecision['result']['later'][number]): string {
  if (what === 'accepted') return 'Accepted';
  if (what === 'reopened') return 'Reopened';
  return amount ? `${currency ? `${currency} ` : ''}${amount} refunded` : 'Refunded, amount not recorded';
}

const CHOICES: Record<ExplainedDecision['free_choice'], string> = {
  shown: 'The record shows that the agent had a free choice: the list of options is complete, and a check allowed more than one.',
  possible: 'More than one option was recorded as allowed, so the agent may have had a choice.',
  not_shown: 'The record does not show that the agent had a free choice.',
};
export const choiceWords = (decision: ExplainedDecision) => CHOICES[decision.free_choice];

const OWNERS: Record<string, string> = {
  host: "the default of the program that ran the agent", tenant: "your workspace's default", provider: "the provider's default", person: "a person's default",
};
const SELECTORS: Record<string, string> = {
  host: 'The program that ran the agent selected it.', policy: 'A rule selected it.', person: 'A person selected it.',
};
function basisWords(basis: string, owner: string | null): string | null {
  if (basis === 'discretionary') return 'The agent reported this as its own choice.';
  if (basis === 'forced') return 'It was required, so it was not a choice of the agent.';
  if (basis === 'default') return `It was ${say(OWNERS, owner ?? '') || 'a default'}, so it was not a choice of the agent.`;
  if (basis === 'only_eligible') return 'It was the only option that a check allowed.';
  return basis === 'fallback' ? 'It was used because something else had not worked.' : null;
}

/** How the first option came to be used, what was tried again or replaced, and which offers were paid for. */
export function selectionWords({ selection }: ExplainedDecision): readonly string[] {
  if (!selection) return [];
  const { first, basis, actor, default_owner: owner, attempts, switches, offers } = selection;
  const how = basisWords(basis, owner);
  return [
    ...(first && how ? [`${first} was used first. ${how}`] : []),
    ...(first && actor ? [SELECTORS[actor]].flatMap(words => words ?? []) : []),
    ...Object.entries(attempts).filter(([, tries]) => tries > 1).map(([name, tries]) => `${name} was tried ${tries} times.`),
    ...switches.map(({ from, to, reason }) => `${from ?? 'An option'} was replaced by ${to ?? 'another option'}: ${reasonFor(reason)}.`),
    ...Object.entries(offers).filter(([, offer]) => offer.sponsored).map(([name]) => `${name} was shown as a paid offer.`),
  ];
}

const lastTried = (decision: ExplainedDecision) => decision.facts.selected.options.at(-1);

export function resultWords(decision: ExplainedDecision): string {
  const { state, tests, pull_request: pullRequest } = decision.result;
  const option = lastTried(decision);
  return [option ? `${option} ${outcome(state).toLowerCase()}` : outcome(state), ...tests, pullRequest].filter(Boolean).join(', ');
}

export const evidenceWords = ({ evidence_count: count }: ExplainedDecision) => `${count.present} of ${count.expected} things observed`;

export function shapeWords({ fingerprint: shape }: ExplainedDecision): string {
  return [
    plural(shape.options, 'option', 'options'), plural(shape.retries, 'repeat', 'repeats'),
    plural(shape.switches, 'switch', 'switches'), plural(shape.reversals, 'return to an earlier option', 'returns to an earlier option'),
  ].join(', ');
}

export function gapWords(decision: ExplainedDecision): readonly string[] {
  const own = decision.gaps.flatMap(gap => TRACKED_GAPS[gap.kind] ?? []);
  const shared = listGaps(decision.gaps.filter(gap => !TRACKED_GAPS[gap.kind]), seq => seq).map(gap => gap.text);
  return [...own, ...shared, ...(decision.result.held === 'reopened' ? [] : ['Whether the result held later is not recorded.'])];
}

export function timelineWords(decision: ExplainedDecision): string {
  const steps = decision.path.map(step => `${step.option} ${outcome(step.state).toLowerCase()}${step.repeat ? ' (the same option)' : ''}`);
  return ['Decision over time, in order: asked', ...steps, `result: ${resultWords(decision)}`].join(', ');
}

/** Everything about a decision that can change as Aether learns more. */
function changing(decision: ExplainedDecision): readonly (readonly [string, string])[] {
  return [
    ['What happened', headline(decision)],
    ['Asked by', askedBy(decision)],
    ...factRows(decision).map(({ name, options, state }) => [name, [options, state].filter(Boolean).join('. ')] as const),
    ['Options', decision.options.map(option => `${option.name}: ${outcome(option.result).toLowerCase()}`).join('; ') || 'None recorded'],
    ['Reason', reasonWords(decision)],
    ['Result', resultWords(decision)],
    ['Not recorded', gapWords(decision).join(' ')],
    ['Evidence', evidenceWords(decision)],
  ];
}

export function differences(then: ExplainedDecision, now: ExplainedDecision) {
  const before = new Map(changing(then));
  return changing(now).map(([what, after]) => ({ what, then: before.get(what)!, now: after })).filter(row => row.then !== row.now);
}

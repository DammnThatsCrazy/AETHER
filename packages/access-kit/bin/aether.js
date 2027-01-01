#!/usr/bin/env node

import { readFileSync } from 'node:fs';
import { createInterface } from 'node:readline';

import {
  ingestTrackObservation,
  listSessions,
  MAX_ENTITY_PAGE_SIZE,
  revokeSession,
} from '../src/api.mjs';
import { credentialStore } from '../src/credential-store.mjs';
import { loginWithAuth0Device, logoutStoredSession, readStoredSession } from '../src/auth.mjs';
import {
  getAccessOperation,
  invokeAccessOperation,
  listAccessOperations,
} from '../src/access-operations.mjs';
import { findAccessOperations } from '../src/access-find.mjs';
import { diagnoseAccess, strictExitCode } from '../src/access-diagnose.mjs';
import { createContinuation, getContinuation } from '../src/continuation.mjs';

const HELP = `Aether Access Kit — agent access inventory and canonical intake

Usage:
  aether --version | aether version [--json]
  aether agents capabilities overview [--json]
  aether agents capabilities list [--provider NAME] [--server-name NAME] [--tool-name NAME]
                                  [--limit N] [--offset N] [--json]
  aether agents capabilities show CAPABILITY_ID [--json]
  aether agents behavior show AGENT_REF [--json]
  aether agents decisions show AGENT_REF DECISION_ID [--json]
  aether agents choices show selection|instructions|corrections|dependencies|commitments|assignments
                             [--option NAME] [--agent AGENT_REF] [--used NAME] [--after CURSOR] [--from TIME] [--to TIME] [--json]
  aether agents work find run|task|action|event|object|payment|agent|model|person REF
                          [--model-version NAME] [--before TIME] [--json]
  aether entities list [--entity-type TYPE] [--limit N] [--offset N] [--json]
  aether entities show ENTITY_ID [--json]
  aether entities neighborhood ENTITY_ID [--limit N] [--json]
  aether experience360 frame get --surface SURFACE --subject-kind KIND --subject-id ID
                                 [--slots SLOT,SLOT,...] [--as-of RFC3339] [--no-evidence] [--json]
  aether profile360 search (--email V | --wallet V | --device V | --session V
                            | --social V | --customer V) [--json]
  aether profile360 get ENTITY_ID [--subject-kind KIND] [--as-of RFC3339] [--no-evidence] [--json]
  aether profile360 slots ENTITY_ID --slots SLOT,SLOT,... [--subject-kind KIND] [--as-of RFC3339] [--json]
  aether profile360 evidence ENTITY_ID [--slots SLOT,SLOT,...] [--subject-kind KIND]
                             [--as-of RFC3339] [--json]
  aether records entity ENTITY_ID [--subject-kind entity|agent] [--json]
  aether records relationship SOURCE_ENTITY_ID TARGET_ENTITY_ID [--json]
  aether ads sources [--json]
  aether campaigns list [--limit N] [--cursor C] [--status S] [--channel C] [--json]
  aether campaigns show CAMPAIGN_ID [--slots SLOT,SLOT,...] [--as-of RFC3339] [--json]
  aether campaigns web3 CAMPAIGN_ID [--start T] [--end T] [--json]
  aether campaigns web3-finance CAMPAIGN_ID [--start T] [--end T] [--followup-days N] [--json]
  aether visibility overview [--set-id ID] [--days N] [--json]
  aether visibility gaps --set-id ID [--json]
  aether governed sources|coverage [--json]
  aether governed connection CONNECTION_ID [--json]
  aether governed lineage AGENT_ID [--json]
  aether governed graph-changes SUBJECT_ID [--since-offset N] [--limit N] [--json]
  aether attribution timeline (--person ENTITY_ID | --agent AGENT_ID) [--json]
  aether attribution chain TASK_REF [--json]
  aether attribution findings [--person ENTITY_ID] [--json]
  aether attribution finding FINDING_ID [--json]
  aether attribution explain CAMPAIGN_ID CONVERSION_ID [--model M] [--json]
  aether attribution conversions CAMPAIGN_ID [--model M] [--start D] [--end D] [--limit N] [--cursor C] [--json]
  aether attribution graph CAMPAIGN_ID [--conversion ID] [--model M] [--start D] [--end D]
                           [--layers H2H,H2A,A2H,A2A] [--depth N] [--max-nodes N] [--max-edges N]
                           [--roles human,agent] [--channels A,B] [--payment-states S] [--min-confidence 0-1]
                           [--focus EVENT|LINK|campaign:ID] [--cursor C] [--json]
  aether attribution coverage CAMPAIGN_ID [--model M] [--start D] [--end D] [--json]
  aether trading activity ENTITY_ID [--json]
  aether trading agent AGENT_ID [--json]
  aether trading reconciliation ENTITY_ID [--portfolio ID] [--from ISO_TIME] [--to ISO_TIME] [--json]
  aether trading coverage [--days N] [--json]
  aether trading platforms [--q TEXT] [--limit N] [--json]
  aether trading classify (--platform-id ID | --hostname HOST | --chain-id CHAIN --contract ADDRESS
                          | --route-json JSON) [--json]
  aether origins explain REQUEST_REF [--json]
  aether origins coverage [--from ISO_TIME] [--to ISO_TIME] [--json]
  aether executions explain ACTION_ID --run RUN_ID [--json]
  aether devices list [--start ISO_TIME --end ISO_TIME] [--cursor C] [--limit N] [--json]
  aether communications list [--run RUN_ID] [--sender REF] [--channel CHANNEL] [--transport TRANSPORT] [--limit N] [--offset N] [--json]
  aether communications get OBSERVATION_ID [--json]
  aether communications message OBSERVATION_ID [--json]
  aether communications contacts AGENT_ENTITY_ID [--limit N] [--json]
  aether communications run RUN_ID [--limit N] [--json]
  aether communications analysis [--json]
  aether communications interpretations [--method METHOD] [--review-state STATE] [--limit N] [--json]
  aether doctor [--strict] [--json]
  aether access find QUERY... [--json]
  aether access operations list [--json]
  aether access operations show OPERATION_ID [--json]
  aether access invoke OPERATION_ID [--input-json JSON] [--json]
  aether continuations create --title TITLE --entity-id ENTITY_ID --idempotency-key KEY [--json]
  aether continuations show CONTINUATION_ID [--json]
  aether account context [--json]
  aether usage summary [--json]
  aether auth context [--json]
  aether auth login [--no-browser] [--json]
  aether auth logout [--json]
  aether auth sessions list [--limit N] [--offset N] [--json]
  aether auth sessions revoke SESSION_ID [--json]
  aether ingest EVENT_NAME --event-id ID --session-id ID --anonymous-id ID --sequence N
                           [--properties-json JSON] [--json]

Authentication:
  AETHER_API_KEY           Tenant-scoped API key for authorized reads and
                           continuation writes (which require write permission)
  AETHER_SESSION_TOKEN     Existing revocable human session for the same calls;
                           sent through the server's X-Session-Token contract
  AETHER_AUTH0_DOMAIN      Auth0 HTTPS tenant domain for the auth login command
  AETHER_AUTH0_CLIENT_ID   Public Native CLI client ID from Aether Terraform output
  AETHER_AUTH0_AUDIENCE    Aether API resource-server audience
  AETHER_PUBLISHABLE_KEY   Site-bound pk_ key, for ingest only
  AETHER_SITE_ID           Site ID bound to AETHER_PUBLISHABLE_KEY, for ingest only
  AETHER_API_URL           API origin (default: https://api.olympuslabsml.com)

Set exactly one API credential: AETHER_API_KEY or AETHER_SESSION_TOKEN. The CLI
uses a saved human session from the OS credential store when neither is supplied.
The auth login command saves only an Aether revocable session; auth logout revokes it.
If the sign-in needs a code, auth login asks for it on the terminal: the 6-digit
code emailed to finish a first-time sign-up, or a two-step verification code
(an authenticator code or one unused recovery code).
Read and ingestion credentials are separate. Ingestion sends one generic track event to POST /v1/batch with X-Aether-Site. Aether
resolves tenant and site binding; no tenant ID override is accepted. The API's per-event
accepted/duplicate/rejected decisions are returned.
`;

async function writeOperationResult(operationId, input, json) {
  const result = await invokeAccessOperation(operationId, input, process.env);
  const output = { operation_id: operationId, data: result.data,
    ...writeRequestIds(result), ...writeInteraction(result) };
  if (json) writeJson(output);
  else {
    process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
    process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
    process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
  }
}

function parseArgs(args) {
  const parsed = { positionals: [], json: false, options: {} };
  for (let index = 0; index < args.length; index += 1) {
    const arg = args[index];
    if (arg === '--json') {
      parsed.json = true;
      continue;
    }
    if (arg === '--no-browser' || arg === '--no-evidence' || arg === '--strict') {
      parsed.options[arg.slice(2)] = true;
      continue;
    }
    if (arg === '--help' || arg === '-h') continue;
    if (arg === '--version' || arg === '-V') {
      parsed.version = true;
      continue;
    }
    if (arg.startsWith('--')) {
      const value = args[index + 1];
      if (!value || value.startsWith('--')) throw new Error(`${arg} requires a value.`);
      parsed.options[arg.slice(2)] = value;
      index += 1;
      continue;
    }
    parsed.positionals.push(arg);
  }
  return parsed;
}

function positiveInteger(raw, label, { min = 0, max = 100_000 } = {}) {
  const value = Number(raw);
  if (!Number.isSafeInteger(value) || value < min || value > max) {
    throw new Error(`${label} must be an integer from ${min} through ${max}.`);
  }
  return value;
}

function writeJson(value) {
  process.stdout.write(`${JSON.stringify(value, null, 2)}\n`);
}

function terminalText(value) {
  return String(value).replace(/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/gu, (character) => {
    return `\\u{${character.codePointAt(0).toString(16)}}`;
  });
}

function formatList(data, requestId, interaction) {
  const items = Array.isArray(data?.items) ? data.items : [];
  process.stdout.write(`Observed agent access capabilities (${items.length} returned)\n`);
  process.stdout.write(`Request: ${terminalText(requestId)}\n`);
  if (interaction) process.stdout.write(`Outcome: ${interaction.status_class}\n`);
  if (!items.length) {
    process.stdout.write('No observed capabilities in this page.\n');
    return;
  }
  for (const item of items) {
    const label = item.tool_name || item.server_name || item.provider || 'unnamed';
    process.stdout.write(`- ${terminalText(label)}  ${terminalText(item.capability_id)}  [${terminalText(item.capability_kind || 'unknown')}]\n`);
  }
  process.stdout.write('Use --json for the complete response page.\n');
}

function printError(error) {
  if (process.argv.includes('--json')) {
    const details = {
      message: error.message,
      ...(Number.isInteger(error.status) ? { status: error.status } : {}),
      ...(error.code ? { code: error.code } : {}),
      ...(error.category ? { category: error.category } : {}),
      ...(Number.isInteger(error.retryAfterSeconds) ? { retry_after_seconds: error.retryAfterSeconds } : {}),
      ...(error.requestId ? { request_id: error.requestId } : {}),
      ...(error.apiRequestId ? { api_request_id: error.apiRequestId } : {}),
      ...(error.interaction ? { interaction: error.interaction } : {}),
    };
    process.stderr.write(`${JSON.stringify({ error: details })}\n`);
    process.exitCode = 1;
    return;
  }
  const suffix = error.requestId ? `\nRequest: ${terminalText(error.requestId)}` : '';
  const apiRequest = error.apiRequestId ? `\nAPI request: ${terminalText(error.apiRequestId)}` : '';
  process.stderr.write(`${terminalText(error.message)}${suffix}${apiRequest}\n`);
  process.exitCode = 1;
}

function writeRequestIds(result) {
  return {
    request_id: result.requestId,
    ...(result.responseRequestId ? { api_request_id: result.responseRequestId } : {}),
  };
}

function writeInteraction(result) {
  return result.interaction ? { interaction: result.interaction } : {};
}

function formatEntities(entities, requestId, apiRequestId, interaction, nextOffset) {
  process.stdout.write(`Entities (${entities.length} returned)\n`);
  for (const entity of entities) {
    process.stdout.write(`- ${terminalText(entity.display_name || '(unnamed)')}  ${terminalText(entity.entity_id)}  [${terminalText(entity.entity_type)}]\n`);
  }
  process.stdout.write(`Request: ${terminalText(requestId)}\n`);
  if (apiRequestId) process.stdout.write(`API request: ${terminalText(apiRequestId)}\n`);
  if (interaction) process.stdout.write(`Outcome: ${interaction.status_class}\n`);
  if (nextOffset != null) process.stdout.write(`Next offset: ${nextOffset}\n`);
}

function formatSessions(sessions, requestId, apiRequestId, interaction) {
  process.stdout.write(`Human sessions (${sessions.length} returned)\n`);
  for (const session of sessions) {
    process.stdout.write(`- ${session.session_id}  [${session.status ?? 'unknown'}]`);
    if (session.absolute_expires_at) process.stdout.write(`  expires ${session.absolute_expires_at}`);
    process.stdout.write('\n');
  }
  process.stdout.write(`Request: ${requestId}\n`);
  if (apiRequestId) process.stdout.write(`API request: ${apiRequestId}\n`);
  if (interaction) process.stdout.write(`Outcome: ${interaction.status_class}\n`);
}

function packageVersion() {
  const manifest = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
  return manifest.version;
}

/** Ask for one line on the terminal; prompts go to stderr so --json output stays clean. */
function promptCodeOnTerminal({ kind, email, attempt, attemptsLeft }) {
  const question = kind === 'signup_email_code'
    ? `Enter the 6-digit code emailed to ${email || 'your address'}: `
    : 'Enter your authenticator code or an unused recovery code: ';
  if (attempt > 1) process.stderr.write(`That code was not accepted. ${attemptsLeft} attempt(s) left.\n`);
  return new Promise((resolve, reject) => {
    const rl = createInterface({ input: process.stdin, output: process.stderr, terminal: Boolean(process.stdin.isTTY) });
    let answered = false;
    rl.on('close', () => {
      if (!answered) reject(new Error('No code was entered; no session was created.'));
    });
    rl.question(question, (answer) => {
      answered = true;
      rl.close();
      resolve(answer);
    });
  });
}

async function main() {
  const { positionals, options, json, version } = parseArgs(process.argv.slice(2));
  const [area, command, subcommand, arg] = positionals;

  if (version || (area === 'version' && !command)) {
    if (json) writeJson({ version: packageVersion() });
    else process.stdout.write(`${packageVersion()}\n`);
    return;
  }

  if (!area || area === 'help' || area === '--help' || area === '-h'
      || process.argv.includes('--help') || process.argv.includes('-h')) {
    process.stdout.write(HELP);
    return;
  }
  const isLogin = area === 'auth' && command === 'login';
  const isLogout = area === 'auth' && command === 'logout';
  const needsTenantRead = area === 'account'
    || area === 'entities'
    || area === 'continuations'
    || area === 'experience360'
    || area === 'profile360'
    || area === 'records'
    || area === 'governed'
    || area === 'attribution'
    || area === 'origins'
    || area === 'trading'
    || area === 'executions'
    || area === 'devices'
    || area === 'communications'
    || area === 'doctor'
    || area === 'ads'
    || area === 'campaigns'
    || area === 'visibility'
    || (area === 'access' && command === 'invoke')
    || (area === 'usage' && command === 'summary')
    || area === 'agents'
    || (area === 'auth' && command !== 'login' && command !== 'logout');
  let storedSession = null;
  if (needsTenantRead && !process.env.AETHER_API_KEY?.trim()
      && !process.env.AETHER_SESSION_TOKEN?.trim()) {
    storedSession = await readStoredSession(process.env);
    if (storedSession) process.env.AETHER_SESSION_TOKEN = storedSession.token;
  }
  if (needsTenantRead) process.env.AETHER_ACCESS_SURFACE = 'cli';

  if (isLogin) {
    if (positionals.length !== 2 || Object.keys(options).some(key => key !== 'no-browser')) {
      throw new Error(`Unexpected arguments for auth login.\n\n${HELP}`);
    }
    const result = await loginWithAuth0Device({
      env: process.env,
      store: credentialStore,
      promptCode: promptCodeOnTerminal,
      ...(options['no-browser'] ? { openBrowser: async () => {} } : {}),
      onInstructions: ({ verificationUri, activationUri, userCode }) => {
        process.stderr.write('Authorize this Aether CLI session in Auth0:\n');
        process.stderr.write(`  Open: ${activationUri || verificationUri}\n`);
        process.stderr.write(`  Code: ${userCode}\n`);
        if (activationUri && activationUri !== verificationUri) {
          process.stderr.write(`  Manual entry: ${verificationUri}\n`);
        }
      },
    });
    const output = {
      session_id: result.session_id,
      credential_class: result.credential_class,
      idle_expires_at: result.idle_expires_at,
      absolute_expires_at: result.absolute_expires_at,
      request_id: result.requestId,
      ...(result.apiRequestId ? { api_request_id: result.apiRequestId } : {}),
      preflight_request_id: result.preflightRequestId,
      interaction: result.interaction,
    };
    if (json) writeJson(output);
    else {
      process.stdout.write(`Signed in with revocable session ${result.session_id}.\n`);
      process.stdout.write('Session saved in the OS credential store.\n');
      if (result.absolute_expires_at) process.stdout.write(`Expires: ${result.absolute_expires_at}\n`);
      process.stdout.write(`Request: ${result.requestId}\n`);
    }
    return;
  }

  if (isLogout) {
    if (positionals.length !== 2 || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for auth logout.\n\n${HELP}`);
    }
    const result = await logoutStoredSession({ env: process.env, store: credentialStore });
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`Session ${result.data.session_id}: ${result.data.revoked ? 'revoked' : 'not revoked'}\n`);
      process.stdout.write('Removed the local session from the OS credential store.\n');
      process.stdout.write(`Request: ${result.requestId}\n`);
    }
    return;
  }

  if (area === 'doctor') {
    if (positionals.length !== 1 || Object.keys(options).some((key) => key !== 'strict')) {
      throw new Error(`Unexpected arguments for doctor.\n\n${HELP}`);
    }
    const report = await diagnoseAccess(process.env);
    if (json) writeJson(report);
    else {
      process.stdout.write(`Access doctor: ${report.outcome}\n`);
      for (const check of report.checks) {
        process.stdout.write(`- ${check.operation_id}: ${terminalText(check.state)}`
          + `${check.request_id ? ` (request ${terminalText(check.request_id)})` : ''}\n`);
      }
      for (const finding of report.findings) process.stdout.write(`  finding: ${terminalText(finding)}\n`);
      for (const next of report.follow_up) process.stdout.write(`  next: ${terminalText(next)}\n`);
    }
    if (report.outcome === 'error') {
      process.stderr.write(`Access doctor error: ${report.findings.join(', ')}\n`);
    }
    process.exitCode = options.strict ? strictExitCode(report.outcome) : (report.outcome === 'error' ? 1 : 0);
    return;
  }

  if (area === 'access' && command === 'find') {
    if (positionals.length < 3 || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for access find.\n\n${HELP}`);
    }
    const query = positionals.slice(2).join(' ').trim();
    if (query.length < 2 || query.length > 200) {
      throw new Error('access find needs a query of 2 to 200 characters.');
    }
    const output = findAccessOperations({ query }, process.env);
    if (json) writeJson(output);
    else if (output.results.length === 0) {
      process.stdout.write('No supported read operation matches that query.\n');
    } else {
      process.stdout.write('Matching read operations (server authorization required per call)\n');
      for (const match of output.results) {
        process.stdout.write(`- ${terminalText(match.id)}  ${terminalText(match.cli)}`
          + `${match.mcp ? `  (MCP ${terminalText(match.mcp)})` : ''}\n    ${terminalText(match.description)}\n`);
      }
    }
    return;
  }

  if (area === 'access' && command === 'operations' && subcommand === 'list') {
    if (positionals.length !== 3 || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for access operations list.\n\n${HELP}`);
    }
    const operations = listAccessOperations();
    if (json) writeJson({ catalog_kind: 'adapter_supported_operations', operations });
    else {
      process.stdout.write('Access Kit supported operations (server authorization required per call)\n');
      for (const operation of operations) {
        process.stdout.write(`- ${terminalText(operation.id)}  ${terminalText(operation.description)}\n`);
      }
    }
    return;
  }

  if (area === 'access' && command === 'operations' && subcommand === 'show') {
    if (positionals.length !== 4 || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for access operations show.\n\n${HELP}`);
    }
    const operation = getAccessOperation(arg);
    if (!operation) throw new Error('Unsupported Access Kit operation ID.');
    if (json) writeJson({ catalog_kind: 'adapter_supported_operations', operation });
    else process.stdout.write(`${JSON.stringify(operation, null, 2)}\n`);
    return;
  }

  if (area === 'access' && command === 'invoke') {
    if (positionals.length !== 3 || Object.keys(options).some((key) => key !== 'input-json')) {
      throw new Error(`Unexpected arguments for access invoke.\n\n${HELP}`);
    }
    let input = {};
    if (options['input-json']) {
      try {
        input = JSON.parse(options['input-json']);
      } catch {
        throw new Error('--input-json must contain valid JSON.');
      }
    }
    const result = await invokeAccessOperation(subcommand, input, process.env);
    const output = { operation_id: subcommand, data: result.data,
      ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
      if (result.responseRequestId) process.stdout.write(`API request: ${terminalText(result.responseRequestId)}\n`);
    }
    return;
  }

  if (area === 'profile360') {
    const USAGE = `Usage: aether profile360 search|get|slots|evidence ... (see aether --help)\n\n${HELP}`;
    const common = ['subject-kind', 'as-of'];
    const allowed = {
      search: ['email', 'wallet', 'device', 'session', 'social', 'customer'],
      get: [...common, 'no-evidence'],
      slots: [...common, 'slots'],
      evidence: [...common, 'slots'],
    }[command];
    if (!allowed || Object.keys(options).some((key) => !allowed.includes(key))) throw new Error(USAGE);
    let operationId;
    let input;
    if (command === 'search') {
      if (positionals.length !== 2) throw new Error(USAGE);
      operationId = 'profile360.search';
      input = Object.fromEntries(Object.entries(options));
    } else {
      if (positionals.length !== 3) throw new Error(USAGE);
      const base = {
        entity_id: subcommand,
        ...(options['subject-kind'] ? { subject_kind: options['subject-kind'] } : {}),
        ...(options['as-of'] ? { as_of: options['as-of'] } : {}),
      };
      if (command === 'get') {
        operationId = 'profile360.get';
        input = { ...base, ...(options['no-evidence'] ? { include_evidence: false } : {}) };
      } else if (command === 'slots') {
        if (!options.slots) throw new Error(USAGE);
        operationId = 'profile360.slot.get';
        input = { ...base, slots: options.slots.split(',') };
      } else {
        operationId = 'profile360.evidence.get';
        input = { ...base, ...(options.slots ? { slots: options.slots.split(',') } : {}) };
      }
    }
    const result = await invokeAccessOperation(operationId, input, process.env);
    const output = { operation_id: operationId, data: result.data,
      ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'communications') {
    const USAGE = `Usage: aether communications list [--run ID] [--sender REF] [--channel C] [--transport T] [--limit N] [--offset N] | get ID | message ID | contacts AGENT_ID [--limit N] | run RUN_ID [--limit N] | analysis | interpretations [--method M] [--review-state S] [--limit N] (see aether --help)\n\n${HELP}`;
    const optionKeys = Object.keys(options);
    const allow = (keys) => {
      if (optionKeys.some((k) => !keys.includes(k)) || Object.values(options).some((v) => typeof v !== 'string')) {
        throw new Error(USAGE);
      }
    };
    const count = (name) => {
      if (options[name] === undefined) return {};
      if (!/^\d+$/.test(options[name])) throw new Error(USAGE);
      return { [name]: Number(options[name]) };
    };
    let operationId;
    let input = {};
    if (command === 'list') {
      if (positionals.length !== 2) throw new Error(USAGE);
      allow(['run', 'sender', 'channel', 'transport', 'limit', 'offset']);
      operationId = 'communications.observations';
      input = {
        ...(options.run ? { run_id: options.run } : {}),
        ...(options.sender ? { sender: options.sender } : {}),
        ...(options.channel ? { channel: options.channel } : {}),
        ...(options.transport ? { transport: options.transport } : {}),
        ...count('limit'), ...count('offset'),
      };
    } else if (command === 'get' || command === 'message') {
      if (positionals.length !== 3 || optionKeys.length) throw new Error(USAGE);
      operationId = command === 'get' ? 'communications.observation' : 'communications.message';
      input = { observation_id: subcommand };
    } else if (command === 'contacts' || command === 'run') {
      if (positionals.length !== 3) throw new Error(USAGE);
      allow(['limit']);
      operationId = command === 'contacts' ? 'communications.contacts' : 'communications.run';
      input = { ...(command === 'contacts' ? { agent_entity_id: subcommand } : { run_id: subcommand }), ...count('limit') };
    } else if (command === 'analysis') {
      if (positionals.length !== 2 || optionKeys.length) throw new Error(USAGE);
      operationId = 'communications.analysis';
    } else if (command === 'interpretations') {
      if (positionals.length !== 2) throw new Error(USAGE);
      allow(['method', 'review-state', 'limit']);
      operationId = 'communications.interpretations';
      input = {
        ...(options.method ? { method: options.method } : {}),
        ...(options['review-state'] ? { review_state: options['review-state'] } : {}),
        ...count('limit'),
      };
    } else {
      throw new Error(USAGE);
    }
    const result = await invokeAccessOperation(operationId, input, process.env);
    const output = { operation_id: operationId, data: result.data,
      ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'attribution') {
    const USAGE = `Usage: aether attribution timeline (--person ID | --agent ID) | chain TASK_REF | findings [--person ID] | finding FINDING_ID | explain CAMPAIGN_ID CONVERSION_ID | conversions CAMPAIGN_ID | graph CAMPAIGN_ID | coverage CAMPAIGN_ID (see aether --help)\n\n${HELP}`;
    const optionKeys = Object.keys(options);
    let operationId;
    let input = {};
    const READS = {
      explain: { id: 'attribution.explain_conversion', positionals: 4, flags: ['model'] },
      conversions: { id: 'attribution.conversions', positionals: 3,
        flags: ['model', 'start', 'end', 'limit', 'cursor'] },
      graph: { id: 'attribution.campaign_graph', positionals: 3,
        flags: ['conversion', 'model', 'start', 'end', 'layers', 'depth', 'max-nodes', 'max-edges', 'cursor',
          'roles', 'channels', 'payment-states', 'min-confidence', 'focus'] },
      coverage: { id: 'attribution.coverage', positionals: 3, flags: ['model', 'start', 'end'] },
    };
    const NUMERIC = new Set(['limit', 'depth', 'max-nodes', 'max-edges', 'min-confidence']);
    const LISTS = new Set(['layers', 'roles', 'channels', 'payment-states']);
    if (READS[command]) {
      const spec = READS[command];
      if (positionals.length !== spec.positionals || optionKeys.some((k) => !spec.flags.includes(k))
          || Object.values(options).some((v) => typeof v !== 'string')) throw new Error(USAGE);
      operationId = spec.id;
      input = { campaign_id: subcommand };
      if (command === 'explain') input.conversion_id = positionals[3];
      for (const key of optionKeys) {
        const field = key === 'conversion' ? 'conversion_id' : key.replace('-', '_');
        if (LISTS.has(key)) input[field] = options[key].split(',').map((one) => one.trim());
        else input[field] = NUMERIC.has(key) ? Number(options[key]) : options[key];
      }
    } else if (command === 'timeline') {
      if (positionals.length !== 2 || optionKeys.some((k) => !['person', 'agent'].includes(k))
          || !(options.person || options.agent)
          || Object.values(options).some((v) => typeof v !== 'string')) throw new Error(USAGE);
      operationId = 'attribution.timeline';
      input = {
        ...(options.person ? { principal_entity_id: String(options.person) } : {}),
        ...(options.agent ? { agent_entity_id: String(options.agent) } : {}),
      };
    } else if (command === 'findings') {
      if (positionals.length !== 2 || optionKeys.some((k) => k !== 'person')
          || (options.person !== undefined && typeof options.person !== 'string')) throw new Error(USAGE);
      operationId = 'attribution.findings';
      input = options.person ? { principal_entity_id: String(options.person) } : {};
    } else if (command === 'chain' || command === 'finding') {
      if (positionals.length !== 3 || optionKeys.length) throw new Error(USAGE);
      operationId = command === 'chain' ? 'attribution.task_chain' : 'attribution.finding';
      input = command === 'chain' ? { task_ref: subcommand } : { finding_id: subcommand };
    } else {
      throw new Error(USAGE);
    }
    const result = await invokeAccessOperation(operationId, input, process.env);
    const output = { operation_id: operationId, data: result.data,
      ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'trading') {
    // WO-18: reads only. Aether observes trading done elsewhere; nothing here
    // trades, signs, moves funds or submits an observation.
    const USAGE = `Usage: aether trading activity ENTITY_ID | agent AGENT_ID | reconciliation ENTITY_ID [--portfolio ID] [--from ISO_TIME] [--to ISO_TIME] | coverage [--days N] | platforms [--q TEXT] [--limit N] | classify (--platform-id ID | --hostname HOST | --chain-id CHAIN --contract ADDRESS | --route-json JSON) (see aether --help)\n\n${HELP}`;
    const optionKeys = Object.keys(options);
    if (Object.values(options).some((v) => typeof v !== 'string')) throw new Error(USAGE);
    const allow = (keys) => { if (optionKeys.some((k) => !keys.includes(k))) throw new Error(USAGE); };
    let operationId;
    let input = {};
    if (command === 'activity' || command === 'agent') {
      if (positionals.length !== 3 || optionKeys.length) throw new Error(USAGE);
      operationId = `trading.${command}`;
      input = { entity_id: subcommand };
    } else if (command === 'reconciliation') {
      if (positionals.length !== 3) throw new Error(USAGE);
      allow(['portfolio', 'from', 'to']);
      operationId = 'trading.reconciliation';
      input = { entity_id: subcommand,
        ...(options.portfolio !== undefined ? { portfolio_id: options.portfolio } : {}),
        ...(options.from !== undefined ? { from: options.from } : {}),
        ...(options.to !== undefined ? { to: options.to } : {}) };
    } else if (command === 'coverage') {
      if (positionals.length !== 2) throw new Error(USAGE);
      allow(['days']);
      operationId = 'trading.coverage';
      input = options.days ? { days: Number(options.days) } : {};
    } else if (command === 'platforms') {
      if (positionals.length !== 2) throw new Error(USAGE);
      allow(['q', 'limit']);
      operationId = 'trading.platforms';
      input = { ...(options.q !== undefined ? { q: options.q } : {}),
        ...(options.limit ? { limit: Number(options.limit) } : {}) };
    } else if (command === 'classify') {
      if (positionals.length !== 2) throw new Error(USAGE);
      allow(['platform-id', 'hostname', 'chain-id', 'contract', 'route-json']);
      operationId = 'trading.classify';
      if (options['route-json'] !== undefined) {
        if (optionKeys.length !== 1) throw new Error(USAGE);
        let route;
        try {
          route = JSON.parse(options['route-json']);
        } catch {
          throw new Error('--route-json must contain valid JSON.');
        }
        if (!Array.isArray(route)) throw new Error('--route-json must contain a JSON array of steps.');
        input = { route };
      } else {
        const step = {};
        if (options['platform-id']) step.platform_id = options['platform-id'];
        if (options.hostname) step.hostname = options.hostname;
        if (options['chain-id']) step.chain_id = options['chain-id'];
        if (options.contract) step.contract_address = options.contract;
        if (!Object.keys(step).length) throw new Error(USAGE);
        input = { step };
      }
    } else {
      throw new Error(USAGE);
    }
    const result = await invokeAccessOperation(operationId, input, process.env);
    const output = { operation_id: operationId, data: result.data,
      ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'origins') {
    const USAGE = `Usage: aether origins explain REQUEST_REF | coverage [--from ISO_TIME] [--to ISO_TIME] (see aether --help)\n\n${HELP}`;
    const optionKeys = Object.keys(options);
    let operationId;
    let input = {};
    if (command === 'explain') {
      if (positionals.length !== 3 || optionKeys.length) throw new Error(USAGE);
      operationId = 'origins.explain';
      input = { request_ref: subcommand };
    } else if (command === 'coverage') {
      if (positionals.length !== 2 || optionKeys.some((k) => !['from', 'to'].includes(k))
          || Object.values(options).some((v) => typeof v !== 'string')) throw new Error(USAGE);
      operationId = 'origins.coverage';
      input = { ...(options.from ? { from: options.from } : {}), ...(options.to ? { to: options.to } : {}) };
    } else {
      throw new Error(USAGE);
    }
    const result = await invokeAccessOperation(operationId, input, process.env);
    const output = { operation_id: operationId, data: result.data,
      ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'governed') {
    const USAGE = `Usage: aether governed sources|coverage | connection ID | lineage AGENT_ID | graph-changes SUBJECT_ID [--since-offset N] [--limit N] (see aether --help)\n\n${HELP}`;
    const single = { connection: ['governed.connection', 'connection_id'], lineage: ['governed.lineage', 'agent_id'] };
    let operationId;
    let input = {};
    if (command === 'sources' || command === 'coverage') {
      if (positionals.length !== 2 || Object.keys(options).length) throw new Error(USAGE);
      operationId = `governed.${command}`;
    } else if (single[command]) {
      if (positionals.length !== 3 || Object.keys(options).length) throw new Error(USAGE);
      [operationId] = single[command];
      input = { [single[command][1]]: subcommand };
    } else if (command === 'graph-changes') {
      if (positionals.length !== 3 || Object.keys(options).some((k) => !['since-offset', 'limit'].includes(k))) throw new Error(USAGE);
      operationId = 'governed.graph_changes';
      input = {
        subject_id: subcommand,
        ...(options['since-offset'] !== undefined ? { since_offset: Number(options['since-offset']) } : {}),
        ...(options.limit !== undefined ? { limit: Number(options.limit) } : {}),
      };
    } else {
      throw new Error(USAGE);
    }
    const result = await invokeAccessOperation(operationId, input, process.env);
    const output = { operation_id: operationId, data: result.data,
      ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'ads') {
    const USAGE = `Usage: aether ads sources [--json] (see aether --help)\n\n${HELP}`;
    if (command !== 'sources' || positionals.length !== 2 || Object.keys(options).length) throw new Error(USAGE);
    await writeOperationResult('ads.sources', {}, json);
    return;
  }

  if (area === 'campaigns') {
    const USAGE = `Usage: aether campaigns list [--limit N] [--cursor C] [--status S] [--channel C] | show CAMPAIGN_ID [--slots ...] [--as-of T] | web3 CAMPAIGN_ID [--start T] [--end T] | web3-finance CAMPAIGN_ID [--start T] [--end T] [--followup-days N] (see aether --help)\n\n${HELP}`;
    if (command === 'list') {
      if (positionals.length !== 2
          || Object.keys(options).some((key) => !['limit', 'cursor', 'status', 'channel'].includes(key))) throw new Error(USAGE);
      await writeOperationResult('campaigns.list', {
        ...(options.limit !== undefined ? { limit: Number(options.limit) } : {}),
        ...(options.cursor !== undefined ? { cursor: options.cursor } : {}),
        ...(options.status !== undefined ? { status: options.status } : {}),
        ...(options.channel !== undefined ? { channel: options.channel } : {}),
      }, json);
      return;
    }
    if (command === 'show') {
      if (positionals.length !== 3 || Object.keys(options).some((key) => !['slots', 'as-of'].includes(key))) throw new Error(USAGE);
      await writeOperationResult('campaigns.show', {
        campaign_id: subcommand,
        ...(options.slots !== undefined ? { slots: options.slots.split(',').map((slot) => slot.trim()) } : {}),
        ...(options['as-of'] !== undefined ? { as_of: options['as-of'] } : {}),
      }, json);
      return;
    }
    if (command === 'web3' || command === 'web3-finance') {
      const finance = command === 'web3-finance';
      const allowed = ['start', 'end', ...(finance ? ['followup-days'] : [])];
      if (positionals.length !== 3 || Object.keys(options).some((key) => !allowed.includes(key))) throw new Error(USAGE);
      await writeOperationResult(finance ? 'campaigns.web3_finance' : 'campaigns.web3', {
        campaign_id: subcommand,
        ...(options.start !== undefined ? { start: options.start } : {}),
        ...(options.end !== undefined ? { end: options.end } : {}),
        ...(options['followup-days'] !== undefined ? { followup_days: Number(options['followup-days']) } : {}),
      }, json);
      return;
    }
    throw new Error(USAGE);
  }

  if (area === 'executions') {
    const USAGE = `Usage: aether executions explain ACTION_ID --run RUN_ID (see aether --help)\n\n${HELP}`;
    if (command !== 'explain' || positionals.length !== 3
        || Object.keys(options).some((key) => key !== 'run') || typeof options.run !== 'string') throw new Error(USAGE);
    await writeOperationResult('executions.explain', { action_id: subcommand, run: options.run }, json);
    return;
  }

  if (area === 'devices') {
    const USAGE = `Usage: aether devices list [--start ISO_TIME --end ISO_TIME] [--cursor C] [--limit N] (see aether --help)\n\n${HELP}`;
    if (command !== 'list' || positionals.length !== 2
        || Object.keys(options).some((key) => !['start', 'end', 'cursor', 'limit'].includes(key))
        || Object.values(options).some((value) => typeof value !== 'string')) throw new Error(USAGE);
    await writeOperationResult('devices.list', {
      ...(options.start !== undefined ? { start: options.start } : {}),
      ...(options.end !== undefined ? { end: options.end } : {}),
      ...(options.cursor !== undefined ? { cursor: options.cursor } : {}),
      ...(options.limit !== undefined ? { limit: Number(options.limit) } : {}),
    }, json);
    return;
  }

  if (area === 'visibility') {
    const USAGE = `Usage: aether visibility overview [--set-id ID] [--days N] | gaps --set-id ID (see aether --help)\n\n${HELP}`;
    if (command === 'overview') {
      if (positionals.length !== 2 || Object.keys(options).some((key) => !['set-id', 'days'].includes(key))) throw new Error(USAGE);
      await writeOperationResult('visibility.overview', {
        ...(options['set-id'] !== undefined ? { set_id: options['set-id'] } : {}),
        ...(options.days !== undefined ? { days: Number(options.days) } : {}),
      }, json);
      return;
    }
    if (command === 'gaps') {
      if (positionals.length !== 2 || Object.keys(options).some((key) => key !== 'set-id')) throw new Error(USAGE);
      await writeOperationResult('visibility.gaps',
        options['set-id'] !== undefined ? { set_id: options['set-id'] } : {}, json);
      return;
    }
    throw new Error(USAGE);
  }

  if (area === 'records') {
    const USAGE = `Usage: aether records entity ENTITY_ID [--subject-kind entity|agent] | relationship SOURCE TARGET (see aether --help)\n\n${HELP}`;
    let operationId;
    let input;
    if (command === 'entity') {
      if (positionals.length !== 3 || Object.keys(options).some((key) => key !== 'subject-kind')) throw new Error(USAGE);
      operationId = 'records.entity.get';
      input = { entity_id: subcommand, ...(options['subject-kind'] ? { subject_kind: options['subject-kind'] } : {}) };
    } else if (command === 'relationship') {
      if (positionals.length !== 4 || Object.keys(options).length) throw new Error(USAGE);
      operationId = 'records.relationship.get';
      input = { source_entity_id: subcommand, target_entity_id: positionals[3] };
    } else {
      throw new Error(USAGE);
    }
    const result = await invokeAccessOperation(operationId, input, process.env);
    const output = { operation_id: operationId, data: result.data,
      ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'experience360' && command === 'frame' && subcommand === 'get') {
    const supported = new Set(['surface', 'subject-kind', 'subject-id', 'slots', 'as-of', 'no-evidence']);
    if (positionals.length !== 3 || Object.keys(options).some((key) => !supported.has(key))
        || !options.surface || !options['subject-kind'] || !options['subject-id']) {
      throw new Error(`Usage: aether experience360 frame get --surface SURFACE --subject-kind KIND --subject-id ID [--slots SLOT,SLOT] [--as-of RFC3339] [--no-evidence] [--json]\n\n${HELP}`);
    }
    const input = {
      surface: options.surface,
      subject: { kind: options['subject-kind'], id: options['subject-id'] },
      ...(options.slots ? { requested_slots: options.slots.split(',') } : {}),
      ...(options['as-of'] ? { as_of: options['as-of'] } : {}),
      ...(options['no-evidence'] ? { include_evidence: false } : {}),
    };
    const result = await invokeAccessOperation('experience360.frame.get', input, process.env);
    const output = { operation_id: 'experience360.frame.get', data: result.data,
      ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'continuations' && command === 'create') {
    if (positionals.length !== 2
        || Object.keys(options).some((key) => !['title', 'entity-id', 'idempotency-key'].includes(key))
        || !options.title || !options['entity-id'] || !options['idempotency-key']) {
      throw new Error(`Usage: aether continuations create --title TITLE --entity-id ENTITY_ID --idempotency-key KEY [--json]\n\n${HELP}`);
    }
    const result = await createContinuation({
      title: options.title,
      entityId: options['entity-id'],
      idempotencyKey: options['idempotency-key'],
    }, process.env, { sourceClient: 'desktop' });
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`Continuation ${terminalText(result.data.continuation_id)} ${result.data.replayed ? 'replayed' : 'created'}.\n`);
      process.stdout.write(`Title: ${terminalText(result.data.title)}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'continuations' && command === 'show') {
    if (positionals.length !== 3 || Object.keys(options).length > 0) {
      throw new Error(`Usage: aether continuations show CONTINUATION_ID [--json]\n\n${HELP}`);
    }
    const result = await getContinuation(subcommand);
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }
  if (area === 'ingest') {
    if (!command || positionals.length !== 2) throw new Error(`Usage: aether ingest EVENT_NAME ...\n\n${HELP}`);
    const supportedOptions = new Set([
      'event-id', 'session-id', 'anonymous-id', 'sequence', 'properties-json',
    ]);
    for (const key of Object.keys(options)) {
      if (!supportedOptions.has(key)) throw new Error(`Unknown option: --${key}`);
    }
    for (const key of ['event-id', 'session-id', 'anonymous-id', 'sequence']) {
      if (!options[key]) throw new Error(`--${key} is required for retry-safe ingestion.`);
    }
    let properties = {};
    if (options['properties-json']) {
      try {
        properties = JSON.parse(options['properties-json']);
      } catch {
        throw new Error('--properties-json must contain valid JSON.');
      }
      if (!properties || typeof properties !== 'object' || Array.isArray(properties)) {
        throw new Error('--properties-json must contain a JSON object.');
      }
    }
    const result = await ingestTrackObservation({
      eventName: command,
      eventId: options['event-id'],
      sessionId: options['session-id'],
      anonymousId: options['anonymous-id'],
      eventSequence: positiveInteger(options.sequence, '--sequence', { max: Number.MAX_SAFE_INTEGER }),
      properties,
      surface: 'cli',
    });
    if (json) writeJson({ ...result.data, ...writeRequestIds(result), ...writeInteraction(result) });
    else {
      const data = result.data;
      process.stdout.write(`Aether ingestion: ${data.accepted ?? 0} accepted, ${data.duplicates ?? 0} duplicate, ${data.rejected ?? 0} rejected\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
      for (const event of data.events ?? []) {
        process.stdout.write(`- ${terminalText(event.id)}: ${terminalText(event.status)}${event.reason ? ` (${terminalText(event.reason)})` : ''}\n`);
      }
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      if (result.responseRequestId) process.stdout.write(`API request: ${terminalText(result.responseRequestId)}\n`);
    }
    if (result.data?.rejected > 0) process.exitCode = 2;
    return;
  }

  if (area === 'account' && command === 'context') {
    if (positionals.length !== 2 || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for account context.\n\n${HELP}`);
    }
    const result = await invokeAccessOperation('account.context');
    const output = { account: result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${JSON.stringify(result.data, null, 2)}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
      if (result.responseRequestId) process.stdout.write(`API request: ${terminalText(result.responseRequestId)}\n`);
    }
    return;
  }

  if (area === 'usage' && command === 'summary') {
    if (positionals.length !== 2 || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for usage summary.\n\n${HELP}`);
    }
    const result = await invokeAccessOperation('usage.summary');
    const output = { usage: result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`Access Kit interactions: ${result.data.access_interaction_count}\n`);
      if (result.data.billing_period_start && result.data.billing_period_end) {
        process.stdout.write(`Period: ${result.data.billing_period_start} to ${result.data.billing_period_end}\n`);
      }
      process.stdout.write(`Usage status: ${result.data.status}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'auth' && command === 'context') {
    if (positionals.length !== 2 || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for auth context.\n\n${HELP}`);
    }
    const result = await invokeAccessOperation('account.context');
    const output = { account: result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${JSON.stringify(result.data, null, 2)}\n`);
      process.stdout.write(`Request: ${result.requestId}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
      if (result.responseRequestId) process.stdout.write(`API request: ${result.responseRequestId}\n`);
    }
    return;
  }

  if (area === 'auth' && command === 'sessions' && subcommand === 'list') {
    if (positionals.length !== 3) throw new Error(`Unexpected argument for auth sessions list.\n\n${HELP}`);
    const supportedOptions = new Set(['limit', 'offset']);
    for (const key of Object.keys(options)) {
      if (!supportedOptions.has(key)) throw new Error(`Unknown option: --${key}`);
    }
    const result = await listSessions({
      limit: options.limit ? positiveInteger(options.limit, '--limit', { min: 1, max: 100 }) : 20,
      offset: options.offset ? positiveInteger(options.offset, '--offset', { max: 10_000 }) : 0,
    });
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else formatSessions(
      result.data.sessions, result.requestId, result.responseRequestId, result.interaction,
    );
    return;
  }

  if (area === 'auth' && command === 'sessions' && subcommand === 'revoke' && arg) {
    if (positionals.length !== 4 || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for auth sessions revoke.\n\n${HELP}`);
    }
    const result = await revokeSession(arg);
    if (storedSession?.session_id === arg) {
      const { readApiOrigin } = await import('../src/api.mjs');
      await credentialStore.remove(readApiOrigin(process.env));
    }
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`Session ${result.data.session_id}: ${result.data.revoked ? 'revoked' : 'not revoked'}\n`);
      process.stdout.write(`Request: ${result.requestId}\n`);
      if (result.responseRequestId) process.stdout.write(`API request: ${result.responseRequestId}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (area === 'entities' && command === 'list') {
    if (positionals.length !== 2) throw new Error(`Unexpected argument for entities list.\n\n${HELP}`);
    const supportedOptions = new Set(['entity-type', 'limit', 'offset']);
    for (const key of Object.keys(options)) {
      if (!supportedOptions.has(key)) throw new Error(`Unknown option: --${key}`);
    }
    const result = await invokeAccessOperation('entities.list', {
      entity_type: options['entity-type'],
      limit: options.limit
        ? positiveInteger(options.limit, '--limit', { min: 1, max: MAX_ENTITY_PAGE_SIZE })
        : 25,
      ...(options.offset !== undefined ? {
        offset: positiveInteger(options.offset, '--offset', { max: 100_000 }),
      } : {}),
    });
    const ids = writeRequestIds(result);
    const output = { ...result.data, ...ids, ...writeInteraction(result) };
    if (json) writeJson(output);
    else formatEntities(
      result.data.entities, result.requestId, result.responseRequestId,
      result.interaction, result.data.next_offset,
    );
    return;
  }

  if (area === 'entities' && command === 'show' && subcommand && positionals.length === 3) {
    if (Object.keys(options).length > 0) throw new Error(`Unexpected option for entities show.\n\n${HELP}`);
    const result = await invokeAccessOperation('entities.get', { entity_id: subcommand });
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${JSON.stringify(result.data, null, 2)}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
      if (result.responseRequestId) process.stdout.write(`API request: ${terminalText(result.responseRequestId)}\n`);
    }
    return;
  }

  if (area === 'entities' && command === 'neighborhood' && subcommand && positionals.length === 3) {
    if (Object.keys(options).some((key) => key !== 'limit')) {
      throw new Error(`Unexpected option for entities neighborhood.\n\n${HELP}`);
    }
    const result = await invokeAccessOperation('entities.neighborhood', {
      entity_id: subcommand,
      limit: options.limit
        ? positiveInteger(options.limit, '--limit', { min: 1, max: 50 })
        : 25,
    });
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
      if (result.responseRequestId) process.stdout.write(`API request: ${terminalText(result.responseRequestId)}\n`);
    }
    return;
  }

  if (area === 'agents' && ((command === 'choices' && subcommand === 'show') || (command === 'work' && subcommand === 'find'))) {
    const finding = command === 'work';
    const allowed = finding ? ['model-version', 'before'] : ['option', 'agent', 'used', 'after', 'from', 'to'];
    if (positionals.length !== (finding ? 5 : 4) || Object.keys(options).some((key) => !allowed.includes(key))) {
      throw new Error(`Unexpected arguments for agents ${command} ${subcommand}.\n\n${HELP}`);
    }
    const result = finding
      ? await invokeAccessOperation('agents.work', {
        by: arg, ref: positionals[4], version: options['model-version'], before: options.before,
      })
      : await invokeAccessOperation('agents.choices', { about: arg, ...options });
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
      if (result.responseRequestId) process.stdout.write(`API request: ${terminalText(result.responseRequestId)}\n`);
    }
    return;
  }

  if (area === 'agents' && ['behavior', 'decisions'].includes(command) && subcommand === 'show') {
    const decision = command === 'decisions';
    if (positionals.length !== (decision ? 5 : 4) || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for agents ${command} show.\n\n${HELP}`);
    }
    const result = decision
      ? await invokeAccessOperation('agents.decision', { agent_ref: arg, decision_id: positionals[4] })
      : await invokeAccessOperation('agents.behavior', { agent_ref: arg });
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else {
      process.stdout.write(`${terminalText(JSON.stringify(result.data, null, 2))}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
      if (result.responseRequestId) process.stdout.write(`API request: ${terminalText(result.responseRequestId)}\n`);
    }
    return;
  }

  if (area !== 'agents' || command !== 'capabilities') {
    throw new Error(`Unknown command: ${area} ${command ?? ''}.\n\n${HELP}`);
  }

  if (subcommand === 'overview') {
    if (positionals.length !== 3 || Object.keys(options).length > 0) {
      throw new Error(`Unexpected arguments for agents capabilities overview.\n\n${HELP}`);
    }
    const result = await invokeAccessOperation('agent_access.observed.overview');
    if (json) writeJson({ ...result.data, ...writeRequestIds(result), ...writeInteraction(result) });
    else {
      process.stdout.write('Observed agent access inventory overview\n');
      process.stdout.write(`${JSON.stringify(result.data, null, 2)}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  if (subcommand === 'list') {
    if (positionals.length !== 3) throw new Error(`Unexpected argument for agents capabilities list.\n\n${HELP}`);
    const supportedOptions = new Set(['provider', 'server-name', 'tool-name', 'limit', 'offset']);
    for (const key of Object.keys(options)) {
      if (!supportedOptions.has(key)) throw new Error(`Unknown option: --${key}`);
    }
    const result = await invokeAccessOperation('agent_access.observed.list', {
      provider: options.provider,
      server_name: options['server-name'],
      tool_name: options['tool-name'],
      limit: options.limit ? positiveInteger(options.limit, '--limit', { min: 1, max: 100 }) : 100,
      offset: options.offset ? positiveInteger(options.offset, '--offset') : 0,
    });
    const output = { ...result.data, ...writeRequestIds(result), ...writeInteraction(result) };
    if (json) writeJson(output);
    else formatList(result.data, result.requestId, result.interaction);
    return;
  }

  if (subcommand === 'show' && arg && positionals.length === 4 && Object.keys(options).length === 0) {
    const result = await invokeAccessOperation('agent_access.observed.get', { capability_id: arg });
    if (json) writeJson({ ...result.data, ...writeRequestIds(result), ...writeInteraction(result) });
    else {
      process.stdout.write(`${JSON.stringify(result.data, null, 2)}\n`);
      process.stdout.write(`Request: ${terminalText(result.requestId)}\n`);
      process.stdout.write(`Outcome: ${result.interaction.status_class}\n`);
    }
    return;
  }

  throw new Error(`Unsupported agents capabilities command.\n\n${HELP}`);
}

main().catch((error) => {
  printError(error);
});

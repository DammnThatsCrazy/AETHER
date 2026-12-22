import { createHash } from 'node:crypto';

import * as z from 'zod/v4';

import { getAccessOperationInput, listOfferedOperations } from './access-operations.mjs';

// Local discovery over the operation catalog. Nothing here calls the API: the
// search ranks only the operations this caller is offered, and every returned
// operation is still authorized by its owning API when invoked.

export const MAX_FIND_RESULTS = 5;
export const MAX_OPERATIONS_PAGE = 50;

export const accessFindInput = z.object({
  query: z.string().trim().min(2).max(200),
  limit: z.number().int().min(1).max(MAX_FIND_RESULTS).optional(),
}).strict();

export const accessOperationsPageInput = z.object({
  limit: z.number().int().min(1).max(MAX_OPERATIONS_PAGE).optional(),
  cursor: z.string().min(1).max(256).optional(),
}).strict();

const STOP_WORDS = new Set(['a', 'an', 'the', 'of', 'for', 'to', 'and', 'or', 'in', 'on', 'my', 'is', 'what', 'which']);

function tokens(text) {
  return String(text ?? '').toLowerCase().split(/[^a-z0-9]+/u)
    .filter((token) => token.length > 1 && !STOP_WORDS.has(token));
}

function overlap(queryTokens, fieldTokens) {
  let score = 0;
  for (const query of queryTokens) {
    if (fieldTokens.includes(query)) score += 1;
    else if (query.length >= 3 && fieldTokens.some((token) => token.startsWith(query) || query.startsWith(token))) {
      score += 0.5;
    }
  }
  return score;
}

function scoreOperation(queryTokens, op) {
  const named = [...new Set([...tokens(op.id), ...tokens(op.mcp), ...tokens(op.cli).filter((t) => t !== 'aether')])];
  return overlap(queryTokens, named) * 3 + overlap(queryTokens, tokens(op.description));
}

function inputSchema(id) {
  const schema = getAccessOperationInput(id);
  try {
    return schema ? z.toJSONSchema(schema) : { type: 'object' };
  } catch {
    return { type: 'object' };
  }
}

export function findAccessOperations(input, env = process.env) {
  const { query, limit = MAX_FIND_RESULTS } = accessFindInput.parse(input);
  const queryTokens = tokens(query);
  const ranked = listOfferedOperations(env)
    .map((op) => ({ op, score: scoreOperation(queryTokens, op) }))
    .filter(({ score }) => score > 0)
    .sort((a, b) => b.score - a.score || a.op.id.localeCompare(b.op.id))
    .slice(0, limit);
  return {
    query,
    results: ranked.map(({ op, score }) => ({
      id: op.id,
      score: Math.round(score * 100) / 100,
      description: op.description,
      required_server_permission: op.required_server_permission,
      cli: op.cli,
      mcp: op.mcp,
      mcp_invoke: op.mcp_invoke,
      input_schema: inputSchema(op.id),
    })),
  };
}

function listDigest(ids) {
  return createHash('sha256').update(ids.join('\n')).digest('base64url').slice(0, 16);
}

function encodeCursor(index, digest) {
  return Buffer.from(JSON.stringify({ i: index, d: digest })).toString('base64url');
}

function decodeCursor(cursor, digest) {
  let parsed;
  try {
    parsed = JSON.parse(Buffer.from(cursor, 'base64url').toString('utf8'));
  } catch {
    throw new Error('Invalid operations cursor.');
  }
  if (!parsed || !Number.isInteger(parsed.i) || parsed.i < 0 || parsed.d !== digest
      || encodeCursor(parsed.i, parsed.d) !== cursor) {
    throw new Error('Invalid operations cursor: it does not belong to this operation list.');
  }
  return parsed.i;
}

// One page of the operations this caller is offered. The cursor is bound to
// the exact offered list, so it cannot resume another caller class's list or
// a catalog that changed in between.
export function pageOfferedOperations(input = {}, env = process.env) {
  const { limit = MAX_OPERATIONS_PAGE, cursor } = accessOperationsPageInput.parse(input);
  const offered = listOfferedOperations(env);
  const digest = listDigest(offered.map((op) => op.id));
  const start = cursor ? decodeCursor(cursor, digest) : 0;
  const operations = offered.slice(start, start + limit);
  const next = start + limit;
  return { operations, next_cursor: next < offered.length ? encodeCursor(next, digest) : null };
}

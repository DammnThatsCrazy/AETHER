import { invokeAccessOperation } from './access-operations.mjs';
import { registerNamedReadTools } from './profile360-tools.mjs';
import { entityRecordInput, relationshipRecordInput } from './records.mjs';

// Named Record MCP tools (WO-06). Like the Profile360 tools they delegate to the
// closed operation table, so a named tool and access_invoke_read are identical.

const TOOLS = [
  {
    name: 'record_entity_get',
    operation: 'records.entity.get',
    title: 'Read an Entity or Agent Record',
    description: 'Read everything known about one entity (or an agent, with subject_kind agent) in one governed read: sections composed from 360 frames with each slot\'s server-reported state and evidence, and activity split into direct, delegated (through an agent) and downstream. Partial and unknown slots are returned as-is and must not be read as complete.',
    input: entityRecordInput,
    failure: 'The Entity Record read could not be completed.',
  },
  {
    name: 'record_relationship_get',
    operation: 'records.relationship.get',
    title: 'Read a Relationship Record',
    description: 'Read what connects two entities, in one governed read: relationship graph, influence and risk sections from 360 frames, grants in both directions and lineage attribution between them. The pair is directed: source then target.',
    input: relationshipRecordInput,
    failure: 'The Relationship Record read could not be completed.',
  },
];

export const RECORD_TOOL_NAMES = Object.freeze(TOOLS.map(({ name }) => name));

export function registerRecordTools(server, env = process.env, { invoke = invokeAccessOperation } = {}) {
  registerNamedReadTools(server, TOOLS, env, { invoke });
}

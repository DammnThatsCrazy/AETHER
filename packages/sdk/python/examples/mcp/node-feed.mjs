// Node 24+ can execute the included type-strippable TypeScript source directly.
import {readFileSync, existsSync} from 'node:fs';
import assert from 'node:assert/strict';
const local = new URL('./financial-feed.ts',import.meta.url);
const {mapFinancialPage,pullFinancialMcp,submitFinancialReports} = await import(
  existsSync(local) ? local : new URL('../../../server/src/financial-feed.ts',import.meta.url));
const load = name => JSON.parse(readFileSync(new URL(name,import.meta.url),'utf8'));
const cases = load('fixture.plan.json');
const sample = cases.openai_agents_sdk;
const scope = {tenantId:'demo',subjects:sample.subjects};
const report = mapFinancialPage(sample.feed,sample.result,scope)[0];
assert.equal(report.subject.kind,'agent');
assert.equal(report.participants.requester.kind,'human');
const session = {
  async listTools(){return {tools:[{name:sample.feed.tool_name,annotations:{readOnlyHint:true,destructiveHint:false}}]};},
  async callTool(){return {structuredContent:sample.result};},
};
const reports=await pullFinancialMcp(session,sample.feed,scope);
assert.equal(reports[0].record_id,report.record_id);
const receipts=await submitFinancialReports(reports,scope.tenantId,async () => ({
  tenant_id:scope.tenantId,observation_id:'a'.repeat(32),graph_mutations_queued:1,
}));
console.log(JSON.stringify({synthetic:true,records:reports.length,agent:report.subject.id,
  requester:report.participants.requester.id,simulatedReceipts:receipts.length}));

import { expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { mapFinancialPage, pullFinancialMcp, submitFinancialReports } from './financial-feed';

const fixtures = (name:string) => JSON.parse(readFileSync(resolve(__dirname,'../../python/examples/mcp/'+name+'.json'),'utf8'));
const sample = fixtures('fixture.plan').openai_agents_sdk;
const scope = {tenantId:'test',subjects:sample.subjects};
const feed = sample.feed;
const data = sample.result;
const tools = [{name:feed.tool_name,annotations:{readOnlyHint:true,destructiveHint:false}}];

it('maps all bundled base, account and relationship fixtures',()=>{
  for(const file of ['feeds','accounts','relationship','fixture.plan','story.plan']) {
    for(const item of Object.values(fixtures(file)) as any[]) {
      const rows = mapFinancialPage(item.feed,item.result ?? fixtures('story'),{tenantId:'test',subjects:item.subjects,priorIds:item.prior_ids});
      expect(rows.length).toBeGreaterThan(0);
      expect(rows[0].provider).toBe(item.feed.provider);
    }
  }
  const [row] = mapFinancialPage(feed,data,scope);
  expect(row.record_id).toBe('86cce201c86c1885214a66ed6bd2bccd5ba96810b5c1936e4d0b3b6ee6c7d42f');
  expect(row.subject?.kind).toBe('agent');
  expect(row.participants?.requester.kind).toBe('human');
  expect(JSON.stringify(row)).not.toContain('run-01');
});

it('preserves microseconds and refuses ambiguous private mappings',()=>{
  const page = {rows:[{...data.rows[0],at:'2026-06-01T13:00:00.001234+01:00'}]};
  expect(mapFinancialPage(feed,page,scope)[0].observed_at).toBe('2026-06-01T12:00:00.001234+00:00');
  expect(()=>mapFinancialPage({...feed,public_sample:true},data,scope)).toThrow();
  expect(()=>mapFinancialPage(feed,data,{tenantId:'test'})).toThrow();
  expect(()=>mapFinancialPage(feed,{rows:[{...data.rows[0],cost:0.1}]},scope)).toThrow();
});

it('only invokes a read tool and rejects repeated pages',async()=>{
  const callTool=vi.fn(async()=>({structuredContent:{...data,next:'again'}}));
  const paged={...feed,next_cursor:'/next',cursor_arg:'after'};
  await expect(pullFinancialMcp({listTools:async()=>({tools:[{name:feed.tool_name}]}),callTool},paged,scope)).rejects.toThrow();
  expect(callTool).not.toHaveBeenCalled();
  await expect(pullFinancialMcp({listTools:async()=>({tools}),callTool},paged,scope)).rejects.toThrow('Repeated');
  expect(callTool).toHaveBeenCalledTimes(2);
});

it('preflights every tenant and checks duplicate receipts',async()=>{
  const [row]=mapFinancialPage(feed,data,scope);
  const post=vi.fn(async()=>({tenant_id:'test',observation_id:'1'.repeat(32),graph_mutations_queued:0}));
  await expect(submitFinancialReports([row,{...row,tenant_id:'elsewhere'}],'test',post)).rejects.toThrow();
  expect(post).not.toHaveBeenCalled();
  expect((await submitFinancialReports([row],'test',post))[0].queued).toBe(false);
  await expect(submitFinancialReports([row],'test',async()=>({}))).rejects.toThrow();
});

it('keeps a stage event with participants when its only metric is absent',()=>{
  const names=Object.keys(feed.metrics);
  const event={...feed,optional_metrics:names,stage_path:'/state',stages:{ok:'approved'},role_paths:feed.role_paths};
  const row={...data.rows[0],state:'ok'};
  for(const name of names) delete row[feed.metrics[name].slice(1)];
  const [mapped]=mapFinancialPage(event,{rows:[row]},scope);
  expect(mapped).toMatchObject({stage:'approved',metrics:{}});
  expect(mapped.participants).toBeDefined();
  expect(()=>mapFinancialPage({...event,role_paths:undefined},{rows:[row]},scope)).toThrow('no mapped metric');
});

it('keeps an absent optional metric absent and maps payment phases',()=>{
  const optional={...feed,optional_metrics:['tokens'],stages:{paid:'charged_back'}};
  for(const row of [{...data.rows[0],tokens:null},{...data.rows[0],tokens:''},(({tokens:_,...rest})=>rest)(data.rows[0])]) {
    const [mapped]=mapFinancialPage(optional,{rows:[row]},scope);
    expect(mapped.stage).toBe('charged_back');
    expect(mapped.metrics).toEqual({inference_cost:'0.00123'});
    expect(mapped.metric_units).toEqual({inference_cost:'USD'});
  }
  expect(mapFinancialPage(optional,{rows:[{...data.rows[0],tokens:'0'}]},scope)[0].metrics.tokens).toBe('0');
  expect(()=>mapFinancialPage(feed,{rows:[{...data.rows[0],tokens:null}]},scope)).toThrow();
  expect(()=>mapFinancialPage({...feed,optional_metrics:['other']},data,scope)).toThrow();
  expect(()=>mapFinancialPage({...feed,role_paths:undefined,optional_metrics:['tokens','inference_cost']},
    {rows:[{...data.rows[0],tokens:null,cost:null}]},scope)).toThrow('no mapped metric');
});

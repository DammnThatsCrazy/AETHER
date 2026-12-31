import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import sample from '../../../../../packages/sdk/python/examples/mcp/sample.plan.json';
import { FeedMapping } from '@aether-app/features/graph/feed-mapping';
import { buildPlan, example, rowFields, suggestFields } from '@aether-app/features/graph/feed-plan';

const download = () => JSON.parse(decodeURIComponent(screen.getByText('Download source plan')
  .getAttribute('href')!.split(',')[1]!)).custom;
const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), {target:{value}});

it('builds a local checked export with no account identifiers or network requests', () => {
  const fetch = vi.spyOn(globalThis, 'fetch');
  try {
    render(<FeedMapping/>);
    fireEvent.click(screen.getByText('Map another MCP tool or JSON export'));
    expect(screen.queryByText('Download source plan')).toBeNull();
    fireEvent.click(screen.getByText('Try synthetic fills'));
    expect(download()).toEqual(sample.custom);
    expect(download()).toMatchObject({
      reader:'export', file:'sample-fills.json', feed:{
        id_paths:['/execution'], public_sample:false, stages:{complete:'filled'},
        metric_unit_paths:{trading_commission:'/commission/asset'}, unit_aliases:{USD:'USD'},
        metric_units:{quantity:'ETH'}, dimensions:{instrument:'ETH-USD'},
      },
    });
    fill('Event namespace','network-1');
    expect(screen.queryByText('Download source plan')).toBeNull();
    fill('Reference paths, comma separated','/hash, /log');
    expect(download().feed.correlation_paths).toEqual(['/hash','/log']);
    fill('Attribution','public');
    expect(download().feed.public_sample).toBe(true);
    expect(download().feed.correlation_paths).toBeUndefined();
    expect(download().feed.subject).toBeUndefined();
    fireEvent.click(screen.getByText('Add metric'));
    expect(screen.queryByText('Download source plan')).toBeNull();
    fireEvent.click(screen.getByText('Remove metric 3'));
    expect(download().feed.metrics.quantity).toBe('/size');
    expect(fetch).not.toHaveBeenCalled();
  } finally { fetch.mockRestore(); }
});

it('uses only discovery metadata and explicitly selected relative fields for a paged tool', () => {
  render(<FeedMapping/>);
  fireEvent.click(screen.getByText('Map another MCP tool or JSON export'));
  fill('Reader','mcp');
  const line = {name:'list_transfers',fields:['asset'],required:['asset'],
    output_examples:['/items/0/at','/items/0/amount','/items/0/api_key','/cursor']};
  fill('Discovery line (optional)',JSON.stringify(line));
  fill('Provider','new_chain');
  fill('Stable stream alias','my-stream');
  fill('Activity','transfer');
  fill('Rows path','/items');
  fill('ID paths, comma separated','/tx, /index');
  fill('Event time path','/at');
  fill('Metric name','amount');
  fill('Value path','/amount');
  fill('Unit','ETH');
  fill('Next cursor path','/cursor');
  fill('Cursor argument','after');
  fill('Start argument','from');
  fill('End argument','to');
  expect(Array.from(document.querySelectorAll('datalist option'), e=>e.getAttribute('value'))).toEqual(['/at','/amount']);
  expect(download()).toMatchObject({reader:'mcp', arguments:{}, window_args:['from','to'],
    feed:{tool_name:'list_transfers',id_paths:['/tx','/index'], next_cursor:'/cursor',cursor_arg:'after'}});
  expect(JSON.stringify(download())).not.toContain('asset');
  fill('Discovery line (optional)',JSON.stringify({...line,arguments:{asset:'unexpected'}}));
  expect(screen.queryByText('Download source plan')).toBeNull();
});

it('limits suggestions to pointers relative to the selected record', () => {
  expect(rowFields(['/0/id','/0/a~1b','/1/value','/0/b~bad'],'','list')).toEqual(['/id','/a~1b']);
  expect(rowFields(['/quote/amount','/quotes/foo'],'/quote','object')).toEqual(['/amount']);
});

it.each([
  {file:'../file.json'}, {file:'https://provider.test/export.json'}, {timestamp:'/secret'}, {ids:'/id,/id'},
  {provider:'a && b'}, {namespace:'shared'}, {stagePath:''}, {maxAge:'0'}, {rows:'/rows~3'},
  {reader:'mcp',cursorArg:'page'}, {reader:'mcp',start:'at',end:'at'},
  {metrics:[example.metrics[0]!,example.metrics[0]!]},
  {metrics:[{name:'password',path:'/value',unit:'USD',unitPath:''}]},
])('withholds an invalid mapping %j', change => {
  expect(buildPlan({...example,...change}).json).toBeUndefined();
});

it('suggests unambiguous schema fields without inferring units, actors or authentication', () => {
  const tool = {name:'read',fields:['start','end','after'],required:[],output_examples:[
    '/data/fills/0/tradeId','/data/fills/0/time','/data/fills/0/price','/data/fills/0/api_key','/next',
  ]};
  const suggestion = suggestFields(tool);
  expect(suggestion).toEqual({rows:'/data/fills',shape:'list',ids:'/tradeId',timestamp:'/time',
    metrics:[{name:'price',path:'/price',unit:'',unitPath:''}],cursor:'/next',cursorArg:'after',start:'start',end:'end'});
  expect(suggestFields({...tool,output_examples:[...tool.output_examples,'/other/0/id']})).toBeUndefined();
  expect(suggestFields({...tool,output_examples:[...tool.output_examples,'/data/fills/0/id']})?.ids).toBe('');
});

it('keeps HTTPS URLs and credentials outside a downloadable plan', () => {
  render(<FeedMapping/>);
  fireEvent.click(screen.getByText('Map another MCP tool or JSON export'));
  fill('Reader','rest');
  expect(screen.getByLabelText('Local environment prefix')).toHaveValue('SOURCE');
  const plan = {...example,reader:'rest',env:'TICKER'};
  expect(JSON.parse(buildPlan(plan).json!).custom).toMatchObject({reader:'rest',env:'TICKER',arguments:{}});
  expect(buildPlan({...plan,env:'https://example.org'}).json).toBeUndefined();
});

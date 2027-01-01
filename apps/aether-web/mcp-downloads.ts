import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { strToU8, zipSync } from 'fflate';
import { marked } from 'marked';
import type { Plugin } from 'vite';

export function downloads() {
  const root = resolve(__dirname, '../..');
  const sdk = resolve(root, 'packages/sdk/python');
  const guide = readFileSync(resolve(root, 'docs/product/public/developers/mcp-feeds.md'), 'utf8')
    .replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, '');
  const report = readFileSync(resolve(sdk, 'examples/mcp/REPORT.md'), 'utf8');
  const page = (title: string, source: string) => strToU8(`<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Aether · ${title}</title>
<style>body{font:16px/1.65 system-ui;color:#19304b;margin:auto;max-width:880px;padding:4vw}
nav{border-top:4px solid #007567;padding:16px 0}a{color:#007567;margin-right:20px}
h1,h2,h3{line-height:1.2}h2{margin-top:2em;border-top:1px solid #ccdade;padding-top:1em}
code{overflow-wrap:anywhere}pre{padding:20px;background:#13273b;color:#ecfcff;overflow:auto;border-radius:8px}
table{display:block;overflow:auto;border-collapse:collapse;font-size:14px}td,th{text-align:left;vertical-align:top;padding:10px;border-bottom:1px solid #ccdade}th{background:#eff6fa}
@media print{nav{display:none}pre{white-space:pre-wrap}tr{break-inside:avoid}}</style>
<nav><a href="mcp-guide.html">Aether integration guide</a><a href="mcp-report.html">Coverage report</a><a href="mcp-starter.zip" download>SDK and examples</a></nav>
<main>${marked.parse(source, {async:false})}</main></html>`);
  // Explicit list only. Never bundle a user's local exports, credentials or custom config.
  const files: Record<string, Uint8Array> = { 'README.md': strToU8(guide) };
  for (const name of [
    'pyproject.toml',
    ...['__init__','agentic','client','crypto','generated_purposes','ingestion','mcp_feed',
      'account_reads','venue_reads','rest_reads','chain_reads','origin','protocol_identity','public_feeds','feed_workflows','feed_sync','request_evidence',
      'http_reads','assets','connector_engine','graphql_reads','sql_reads','stream_reads','schema_drift','position_reads','payment_reads','settings','signing','transfer_reads','key_checks'].map(n => 'aether_agentic/' + n + '.py'),
    ...['run.py','workflow.py','check_bridge.py','check_sync.py','node-feed.mjs','rest.plan.json','aether-feed.service','library.json','measurements.json','subscription.plan.json','fixture.plan.json','markets.plan.json','research.plan.json','local_server.py','graph_server.py','feeds.json','accounts.json','relationship.json',
      'check_connectors.py','openapi.sample.json','streams.plan.json','story.plan.json','story.json',
      'REPORT.md'].map(n => 'examples/mcp/' + n),
  ]) files[name] = readFileSync(resolve(sdk, name));
  files['examples/mcp/financial-feed.ts'] = readFileSync(resolve(sdk, '../server/src/financial-feed.ts'));
  files['sample-fills.json'] = readFileSync(resolve(sdk, 'examples/mcp/sample-fills.json'));
  files['sample.plan.json'] = readFileSync(resolve(sdk, 'examples/mcp/sample.plan.json'));
  return new Map([
    ['mcp-guide.html', page('Integration guide', guide)],
    ['mcp-report.html', page('Coverage report', report)],
    ['mcp-starter.zip', zipSync(files, {mtime: new Date(2000, 0, 1)})],
  ]);
}

export function mcpDownloads(): Plugin {
  return {
    name: 'aether-mcp-downloads',
    generateBundle() {
      for (const [fileName, source] of downloads()) this.emitFile({ type: 'asset', fileName, source });
    },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const name = req.url?.split('?')[0]?.split('/').pop();
        if (!name || !/^mcp-(guide\.html|report\.html|starter\.zip)$/.test(name)) return next();
        res.setHeader('Content-Type', name.endsWith('.zip') ? 'application/zip' : 'text/html; charset=utf-8');
        res.end(downloads().get(name));
      });
    },
  };
}

#!/usr/bin/env node
// Writes the agent operation catalog and llms.txt from the live MCP server
// factory. Run with --check to fail when the committed files are stale.
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { buildAgentCatalog } from '../src/agent-catalog.mjs';
import { renderLlmsTxt } from '../src/llms.mjs';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
export const CATALOG_PATH = resolve(ROOT, 'packages/shared/contracts/agent-operation-catalog.json');
export const LLMS_PATH = resolve(ROOT, 'packages/shared/contracts/agent-llms.txt');
export const PUBLIC_URLS = {
  mcpUrl: 'https://api.olympuslabsml.com/v1/access/mcp',
  apiUrl: 'https://api.olympuslabsml.com',
  docsUrl: 'https://docs.olympuslabsml.com',
};

export async function render() {
  const catalog = await buildAgentCatalog({ endpoints: { mcp_url: PUBLIC_URLS.mcpUrl, api_url: PUBLIC_URLS.apiUrl, docs_url: PUBLIC_URLS.docsUrl } });
  return {
    catalog: `${JSON.stringify(catalog, null, 2)}\n`,
    llms: renderLlmsTxt(catalog, PUBLIC_URLS),
  };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const out = await render();
  if (process.argv.includes('--check')) {
    const stale = [[CATALOG_PATH, out.catalog], [LLMS_PATH, out.llms]]
      .filter(([path, text]) => { try { return readFileSync(path, 'utf8') !== text; } catch { return true; } })
      .map(([path]) => path);
    if (stale.length) {
      console.error(`stale agent catalog: ${stale.join(', ')}\nrun: node packages/access-kit/scripts/generate-agent-catalog.mjs`);
      process.exit(1);
    }
    console.log('agent catalog up to date');
  } else {
    writeFileSync(CATALOG_PATH, out.catalog);
    writeFileSync(LLMS_PATH, out.llms);
    console.log(`wrote ${CATALOG_PATH} and ${LLMS_PATH}`);
  }
}

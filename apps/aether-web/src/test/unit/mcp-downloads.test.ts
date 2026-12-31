// @vitest-environment node
import { strFromU8, unzipSync } from 'fflate';
import { expect, it } from 'vitest';
import { downloads } from '../../../mcp-downloads';

it('bundles every module and example that the starter refers to', () => {
  const files = unzipSync(downloads().get('mcp-starter.zip')!);
  const names = new Set(Object.keys(files));
  const missing = new Set<string>();
  for (const name of names) {
    const text = strFromU8(files[name]!);
    if (name.endsWith('.py')) {
      for (const [, module] of text.matchAll(/(?:from|import) aether_agentic\.(\w+)/g)) {
        if (!names.has(`aether_agentic/${module}.py`)) missing.add(`${name}: ${module}`);
      }
    }
    if (name === 'README.md') {
      for (const [path] of text.matchAll(/examples\/mcp\/[\w.-]+\.(?:py|json|mjs|ts|service)/g)) {
        // The two sample files sit at the root of the starter.
        if (!names.has(path) && !names.has(path.split('/').pop()!)) missing.add(`guide: ${path}`);
      }
    }
  }
  expect([...missing]).toEqual([]);
});

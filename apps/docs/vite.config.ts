import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import mdx from '@mdx-js/rollup';
import remarkGfm from 'remark-gfm';
import remarkFrontmatter from 'remark-frontmatter';
import remarkMdxFrontmatter from 'remark-mdx-frontmatter';
import path from 'path';
import { readFileSync } from 'fs';

// Agent discovery files are generated from the live MCP server factory by
// packages/access-kit/scripts/generate-agent-catalog.mjs; they are copied, never edited.
const contractsDir = path.resolve(__dirname, '../../packages/shared/contracts');
function agentDiscovery() {
  return {
    name: 'aether-agent-discovery',
    generateBundle(this: { emitFile: (file: { type: 'asset'; fileName: string; source: string }) => void }) {
      const catalog = readFileSync(path.join(contractsDir, 'agent-operation-catalog.json'), 'utf8');
      JSON.parse(catalog);
      this.emitFile({ type: 'asset', fileName: 'llms.txt', source: readFileSync(path.join(contractsDir, 'agent-llms.txt'), 'utf8') });
      this.emitFile({ type: 'asset', fileName: '.well-known/aether-agents.json', source: catalog });
    },
  };
}

// Tier-to-output-dir mapping.
// VITE_TIER is set by the build:public/portal/internal npm scripts.
// The default tier is 'P' (public) so `npm run build` (CI) always
// produces the most-conservative bundle.
const tier = (process.env['VITE_TIER'] ?? 'P') as 'P' | 'C' | 'I';
const outDirMap: Record<typeof tier, string> = {
  P: 'out-public',
  C: 'out-portal',
  I: 'out-internal',
};

// MDX is processed before React so enforce: 'pre' is required.
export default defineConfig({
  publicDir: path.resolve(__dirname, '../../packages/ui/brand/src/identity/marks'),
  plugins: [
    {
      enforce: 'pre',
      ...mdx({
        remarkPlugins: [
          remarkFrontmatter,
          remarkGfm,
          [remarkMdxFrontmatter, { name: 'frontmatter' }],
        ],
      }),
    },
    react(),
    agentDiscovery(),
  ],
  define: {
    // Expose tier to the client bundle so App.tsx can filter by visibility.
    'import.meta.env.VITE_TIER': JSON.stringify(tier),
  },
  resolve: {
    alias: {
      '@docs': path.resolve(__dirname, 'src'),
      '@content': path.resolve(__dirname, '../../docs'),
    },
  },
  server: {
    port: 5176,
    fs: {
      allow: [path.resolve(__dirname, '../..'), path.resolve(__dirname)],
    },
  },
  build: {
    sourcemap: true,
    // `npm run build` (CI / dev) → dist  so existing CI step still passes.
    // `npm run build:public/portal/internal` → tier-specific dirs.
    outDir: process.env['VITE_TIER'] ? outDirMap[tier] : 'dist',
  },
});

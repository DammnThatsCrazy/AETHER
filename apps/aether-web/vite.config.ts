import { mcpDownloads } from './mcp-downloads';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'path';
import { manualChunks } from './chunks';

export default defineConfig({
  plugins: [react(), mcpDownloads()],
  // Served at the domain root by default; the unified staging app builds the
  // product under /app (VITE_BASE_PATH=/app/) next to the site.
  base: process.env.VITE_BASE_PATH || '/',
  // Canonical Olympus/Aether identity geometry is package-owned so every
  // product build serves the exact same reviewed SVG assets.
  publicDir: path.resolve(__dirname, '../../packages/ui/brand/src/identity/marks'),
  // Build identity injected at build time (drift-free: version from the
  // workspace package.json via npm, SHA/profile from CI env). Falls back to the
  // env-schema defaults for local dev / typecheck.
  define: {
    'import.meta.env.VITE_APP_VERSION': JSON.stringify(process.env.npm_package_version ?? 'dev'),
    'import.meta.env.VITE_GIT_SHA': JSON.stringify(
      process.env.GIT_SHA ?? process.env.GITHUB_SHA ?? process.env.VITE_GIT_SHA ?? 'dev',
    ),
    'import.meta.env.VITE_RELEASE_PROFILE': JSON.stringify(
      process.env.DEPLOYMENT_PROFILE ?? process.env.VITE_RELEASE_PROFILE ?? '',
    ),
  },
  resolve: {
    alias: {
      '@aether-app': path.resolve(__dirname, 'src'),
    },
  },
  server: {
    port: 5175,
    proxy: {
      '/v1': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  optimizeDeps: {
    // @olympuslabs/aether-shared ships CJS-only (its dist/index.js barrel re-exports via
    // __exportStar). The dev server's static export analysis cannot see through
    // that cross-file re-export, so chunks importing RUNTIME values from the
    // barrel (data-exchange, payment-rails, ai-efficiency, …) throw "does not
    // provide an export named …" under `npm run dev`. Pre-bundle the workspace
    // package so esbuild's CJS interop resolves named exports — the dev-side
    // counterpart to the build-time commonjsOptions.include below.
    include: ['@olympuslabs/aether-shared'],
  },
  build: {
    sourcemap: true,
    commonjsOptions: {
      // @olympuslabs/aether-shared ships CJS-only. Extend the default node_modules include
      // to also cover the workspace package so Rollup resolves named exports.
      include: [/node_modules/, /packages\/shared/],
    },
    rollupOptions: {
      output: {
        manualChunks,
      },
    },
  },
});

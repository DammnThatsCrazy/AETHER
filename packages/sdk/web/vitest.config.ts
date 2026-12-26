import { defineConfig } from 'vitest/config';
import { fileURLToPath } from 'node:url';

export default defineConfig({
  resolve: {
    alias: [
      {
        find: '@olympuslabs/aether-shared/consent',
        replacement: fileURLToPath(new URL('../../shared/consent.ts', import.meta.url)),
      },
      {
        find: /^@olympuslabs\/aether-web$/,
        replacement: fileURLToPath(new URL('./src/index.ts', import.meta.url)),
      },
      {
        find: /^@olympuslabs\/aether-shared\/consent-receipt$/,
        replacement: fileURLToPath(
          new URL('../../shared/consent-receipt.ts', import.meta.url),
        ),
      },
      {
        find: /^@olympuslabs\/aether-shared\/commerce-bridge$/,
        replacement: fileURLToPath(
          new URL('../../shared/commerce-bridge.ts', import.meta.url),
        ),
      },
    ],
  },
  test: {
    environment: 'node',
    globals: false,
    include: ['test/**/*.test.ts', 'test/**/*.test.tsx', 'src/**/*.test.ts', 'src/**/*.test.tsx'],
    reporters: ['default'],
    coverage: {
      provider: 'v8',
      all: false,
      thresholds: {
        lines: 65,
        branches: 65,
        functions: 55,
        statements: 65,
      },
    },
  },
});

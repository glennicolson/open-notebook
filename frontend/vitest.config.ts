import { configDefaults, defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import path from 'path'

export default defineConfig({
  plugins: [react()],
  // jsdom doesn't paint, so tests never need real CSS/style computation - and
  // without this, importing a component that bundles its own .css (e.g.
  // @uiw/react-markdown-preview) fails to resolve this project's Tailwind v4
  // postcss.config.mjs (string-form plugin list) outside of Next.js's own
  // build pipeline. `test.css: false` alone doesn't prevent Vite from trying
  // to resolve the postcss config; this bypasses it outright.
  css: { postcss: { plugins: [] } },
  test: {
    environment: 'jsdom',
    globals: true,
    css: false,
    setupFiles: ['./src/test/setup.ts'],
    // e2e/ holds the Playwright suite (`npm run e2e`), which needs the stack.
    exclude: [...configDefaults.exclude, 'e2e/**'],
    alias: {
      '@': path.resolve(__dirname, './src')
    },
    coverage: {
      provider: 'v8',
      reporter: ['text', 'json', 'html'],
      // Note: reportsDirectory is NOT specified - vitest uses its default location
      // Coverage floor: `npm run test:coverage` (what CI runs) fails below
      // these. Set a little under the measured values; raise them as coverage
      // grows, don't lower them to get a change in
      // (docs/7-DEVELOPMENT/testing.md#coverage-floors).
      thresholds: {
        statements: 56,
        branches: 55,
        functions: 45,
        lines: 56
      }
    }
  }
})

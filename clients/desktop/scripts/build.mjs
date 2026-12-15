// Bundles main, preloads and renderers with esbuild into dist/ and copies the static pages.
// Sandboxed preloads cannot require local files, so every entry is a single bundle.

import { build } from 'esbuild';
import { cpSync, mkdirSync, readdirSync, rmSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const dist = path.join(root, 'dist');
const production = process.env.NODE_ENV === 'production' || process.argv.includes('--production');

rmSync(dist, { recursive: true, force: true });
mkdirSync(path.join(dist, 'renderer'), { recursive: true });

const common = {
  bundle: true,
  sourcemap: production ? false : 'linked',
  minify: false,
  logLevel: 'info',
  legalComments: 'none',
};

await Promise.all([
  build({
    ...common,
    entryPoints: { main: 'src/main/main.ts' },
    outdir: dist,
    platform: 'node',
    format: 'cjs',
    target: 'node22',
    external: ['electron'],
  }),
  build({
    ...common,
    entryPoints: {
      'preload-overlay': 'src/preload/overlay.ts',
      'preload-setup': 'src/preload/setup.ts',
    },
    outdir: dist,
    platform: 'node',
    format: 'cjs',
    target: 'node22',
    external: ['electron'],
    // Preloads run sandboxed: no inline source maps that would bloat them.
    sourcemap: false,
  }),
  build({
    ...common,
    entryPoints: {
      overlay: 'src/renderer/overlay.ts',
      setup: 'src/renderer/setup.ts',
    },
    outdir: path.join(dist, 'renderer'),
    platform: 'browser',
    format: 'iife',
    target: 'chrome120',
  }),
]);

for (const file of readdirSync(path.join(root, 'static'))) {
  cpSync(path.join(root, 'static', file), path.join(dist, 'renderer', file));
}
console.log(`Built into ${path.relative(process.cwd(), dist) || 'dist'}/`);

// Build the local web shell into www/dist (Capacitor's webDir).
import { build } from 'esbuild';
import { cpSync, mkdirSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const src = join(root, 'www');
const out = join(src, 'dist');

rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });

await build({
  entryPoints: [join(src, 'src', 'main.ts')],
  outfile: join(out, 'app.js'),
  bundle: true,
  format: 'iife',
  target: ['safari15', 'chrome100'],
  minify: true,
  sourcemap: false,
  legalComments: 'none',
  logLevel: 'info',
});

for (const file of ['index.html', 'error.html', 'styles.css']) {
  cpSync(join(src, file), join(out, file));
}

console.log('Web shell built into www/dist');

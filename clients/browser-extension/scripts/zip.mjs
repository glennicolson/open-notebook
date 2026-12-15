// Zips dist/chrome and dist/firefox into dist/open-notebook-<target>.zip with
// manifest.json at the archive root (what both stores and about:debugging expect).
// Uses fflate (pure JS), not a system zip binary.
import { zipSync } from "fflate";
import { readdir, readFile, stat, writeFile } from "node:fs/promises";
import { dirname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const dist = join(root, "dist");

async function walk(dir) {
  const out = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...(await walk(full)));
    else if (entry.isFile()) out.push(full);
  }
  return out.sort();
}

// Fixed timestamp so rebuilding the same sources gives the same archive.
const mtime = new Date("2026-01-01T00:00:00Z");

for (const target of ["chrome", "firefox"]) {
  const dir = join(dist, target);
  try {
    await stat(join(dir, "manifest.json"));
  } catch {
    console.error(`dist/${target} is missing: run "npm run build" first.`);
    process.exit(1);
  }
  const files = {};
  for (const file of await walk(dir)) {
    const name = relative(dir, file).split(sep).join("/");
    files[name] = [new Uint8Array(await readFile(file)), { mtime }];
  }
  const zipped = zipSync(files, { level: 9 });
  const outFile = join(dist, `open-notebook-${target}.zip`);
  await writeFile(outFile, zipped);
  console.log(`wrote dist/open-notebook-${target}.zip (${Object.keys(files).length} files, ${zipped.length} bytes)`);
}

// Generates assets/icon.png (1024x1024) without any image library: a rounded
// indigo square with a white "open notebook" glyph. Run with `npm run icon`.

import { writeFileSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { deflateSync } from 'node:zlib';

const SIZE = 1024;
const out = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'assets', 'icon.png');

const px = Buffer.alloc(SIZE * SIZE * 4);

function inRoundedRect(x, y, x0, y0, x1, y1, r) {
  if (x < x0 || x > x1 || y < y0 || y > y1) return false;
  const cx = Math.min(Math.max(x, x0 + r), x1 - r);
  const cy = Math.min(Math.max(y, y0 + r), y1 - r);
  return (x - cx) ** 2 + (y - cy) ** 2 <= r * r;
}

function set(x, y, [r, g, b, a]) {
  const i = (y * SIZE + x) * 4;
  px[i] = r;
  px[i + 1] = g;
  px[i + 2] = b;
  px[i + 3] = a;
}

const margin = 100; // macOS icon grid leaves transparent padding
for (let y = 0; y < SIZE; y++) {
  for (let x = 0; x < SIZE; x++) {
    if (!inRoundedRect(x, y, margin, margin, SIZE - margin, SIZE - margin, 180)) continue;
    // vertical gradient indigo -> violet
    const t = (y - margin) / (SIZE - 2 * margin);
    const bg = [Math.round(59 + 60 * t), Math.round(91 - 30 * t), Math.round(219 + 20 * t), 255];
    let color = bg;

    // open book: two pages meeting at the spine
    const spine = SIZE / 2;
    const top = 330;
    const bottom = 700;
    const inLeft = x >= 270 && x <= spine - 12 && y <= bottom;
    const inRight = x >= spine + 12 && x <= SIZE - 270 && y <= bottom;
    // the top edge of each page rises gently from the spine to the outer edge
    const curveTop = top + 40 - Math.abs(x - spine) * 0.07;
    if ((inLeft || inRight) && y >= curveTop) {
      color = [255, 255, 255, 255];
      // text lines on each page
      const local = (y - 400) % 60;
      const onLine = y >= 400 && y <= 650 && local >= 0 && local < 14;
      const leftLine = inLeft && x >= 310 && x <= spine - 50;
      const rightLine = inRight && x >= spine + 50 && x <= SIZE - 310;
      if (onLine && (leftLine || rightLine)) color = [190, 198, 240, 255];
    }
    set(x, y, color);
  }
}

// ---- PNG encoding ----
const crcTable = new Uint32Array(256).map((_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
function chunk(type, data) {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length);
  const td = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(td));
  return Buffer.concat([len, td, crc]);
}

const ihdr = Buffer.alloc(13);
ihdr.writeUInt32BE(SIZE, 0);
ihdr.writeUInt32BE(SIZE, 4);
ihdr[8] = 8; // bit depth
ihdr[9] = 6; // RGBA
const raw = Buffer.alloc((SIZE * 4 + 1) * SIZE);
for (let y = 0; y < SIZE; y++) {
  raw[y * (SIZE * 4 + 1)] = 0; // filter: none
  px.copy(raw, y * (SIZE * 4 + 1) + 1, y * SIZE * 4, (y + 1) * SIZE * 4);
}
const png = Buffer.concat([
  Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
  chunk('IHDR', ihdr),
  chunk('IDAT', deflateSync(raw, { level: 9 })),
  chunk('IEND', Buffer.alloc(0)),
]);
mkdirSync(path.dirname(out), { recursive: true });
writeFileSync(out, png);
console.log(`Wrote ${out} (${png.length} bytes)`);

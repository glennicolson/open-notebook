/**
 * Web Worker entry for pdf.js, bundled from the package (no CDN).
 *
 * Importing the worker build inside a worker context starts its message
 * handler (`WorkerMessageHandler.initializeFromPort(self)`), so this file
 * only has to pull it in. Loaded by `pdfjs-loader.ts` with
 * `new Worker(new URL('./pdf.worker.ts', import.meta.url))`, the pattern both
 * Turbopack and webpack bundle as a separate worker chunk.
 */
import 'pdfjs-dist/build/pdf.worker.min.mjs'

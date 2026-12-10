// Copy Silero VAD model, its AudioWorklet and the onnxruntime-web WASM files to public/vad/ so
// they are served same-origin (CSP: script-src 'self' 'wasm-unsafe-eval', worker-src 'self').
import { copyFileSync, mkdirSync, readdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const out = join(root, 'public', 'vad')
mkdirSync(out, { recursive: true })
const vad = join(root, 'node_modules', '@ricky0123', 'vad-web', 'dist')
for (const f of ['vad.worklet.bundle.min.js', 'silero_vad_v5.onnx']) {
  copyFileSync(join(vad, f), join(out, f))
}
const ort = join(root, 'node_modules', 'onnxruntime-web', 'dist')
for (const f of readdirSync(ort).filter((n) => /^ort-wasm-simd-threaded\.(wasm|mjs)$/.test(n))) {
  copyFileSync(join(ort, f), join(out, f))
}
console.log('VAD assets copied to public/vad')

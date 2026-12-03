// Runs a function from a TypeScript module on JSON input, for tests that compare TS with Python.
// Usage: node tools/ts_eval.mjs src/engine/matcher.ts match < input.json   (input: list of argument lists)
// Add --time as the last argument to also report how long each call took: { "results": ..., "ms": [...] }.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const require = createRequire(import.meta.url);
let ts;
try { ts = require('typescript'); } catch { ts = require(process.env.TS_PATH || '/home/claude/.npm-global/lib/node_modules/typescript'); }
const [file, fn, ...flags] = process.argv.slice(2);
const timing = flags.includes('--time');
const cache = new Map();
function load(p) {
  if (cache.has(p)) return cache.get(p).exports;
  const mod = { exports: {} };
  cache.set(p, mod);
  const out = ts.transpileModule(fs.readFileSync(p, 'utf8'), { compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS } }).outputText;
  const req = (s) => load(path.resolve(path.dirname(p), s.replace(/\.js$/, '') + '.ts'));
  vm.runInThisContext(`(function(exports, require, module){${out}\n})`)(mod.exports, req, mod);
  return mod.exports;
}
const f = load(path.resolve(file))[fn];
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
if (timing) {
  // Warm-up so the JIT is ready before the timed call (the first call's compiler tier is not a fair measure
  // of a repeated search); then report per-call milliseconds and every result.
  for (const args of input) f(...args);
  const results = [], ms = [];
  for (const args of input) {
    const t0 = performance.now();
    results.push(f(...args));
    ms.push(performance.now() - t0);
  }
  process.stdout.write(JSON.stringify({ results, ms }));
} else {
  process.stdout.write(JSON.stringify(input.map((args) => f(...args))));
}

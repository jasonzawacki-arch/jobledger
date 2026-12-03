// Runs Engine methods from src/engine/local.ts on JSON input, with a fixed clock, for tests that check
// what a sequence of edits does to the stored data (events, updated_at). Same module loader as ts_eval.mjs.
// Usage: node tools/ts_engine.mjs src/engine/local.ts < input.json
//   input: { "data": <backup>, "now": <unix seconds>, "calls": [["updateJob", [id, patch]], ...] }
//   output: { "results": [ {"value": ...} | {"error": "..."} , ... ], "data": <data after the calls> }
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const require = createRequire(import.meta.url);
let ts;
try { ts = require('typescript'); } catch { ts = require(process.env.TS_PATH || '/home/claude/.npm-global/lib/node_modules/typescript'); }
const [file] = process.argv.slice(2);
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
const { Engine } = load(path.resolve(file));
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const engine = new Engine(input.data, { now: () => input.now, save: () => undefined });
const results = input.calls.map(([method, args]) => {
  try { return { value: engine[method](...args) }; } catch (e) { return { error: String(e.message || e) }; }
});
process.stdout.write(JSON.stringify({ results, data: engine.d }));

// Runs a method on a fresh phone engine (src/engine/local.ts) and returns what it returned with the engine's
// data afterwards, for tests that exercise the TypeScript twin of the service. tools/ts_eval.mjs does the same
// for plain exported functions; this one builds an Engine, because the CSV, restore and view rules live on it.
// Usage: node tools/engine_eval.mjs < input.json
//   input:  [{"method": "importCsv", "data": <backup-shaped data>, "args": ["company,title\n..."]}, ...]
//   output: [{"result": <what the method returned>, "data": <the engine's data after>}, {"error": "...", "data": ...}]
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const require = createRequire(import.meta.url);
let ts;
try { ts = require('typescript'); } catch { ts = require(process.env.TS_PATH || '/home/claude/.npm-global/lib/node_modules/typescript'); }
const root = path.dirname(path.dirname(new URL(import.meta.url).pathname));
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
const { Engine, emptyData } = load(path.join(root, 'src/engine/local.ts'));
const NOW = 1_800_000_000; // the fixed clock tests/test_service.py starts from
const calls = JSON.parse(fs.readFileSync(0, 'utf8'));
// Awaited, so an async method (Engine.handle, the route table) answers with its reply, not an empty promise.
const out = [];
for (const { method, data, args = [] } of calls) {
  const engine = new Engine({ ...emptyData(), ...data }, { now: () => NOW });
  try {
    out.push({ result: await engine[method](...args), data: engine.d });
  } catch (err) {
    out.push({ error: err instanceof Error ? err.message : String(err), data: engine.d });
  }
}
process.stdout.write(JSON.stringify(out));

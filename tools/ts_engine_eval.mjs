// Drives the phone engine (src/engine/local.ts) through its HTTP-shaped handle(), for tests that check what a route writes.
// Usage: node tools/ts_engine_eval.mjs src/engine/local.ts < input.json
// Input: {"data": <backup-shaped Data>, "calls": [[method, path, body], ...]}; the calls run in order on one Engine.
// Output: the JSON reply of each call, as a list.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const require = createRequire(import.meta.url);
let ts;
try { ts = require('typescript'); } catch { ts = require(process.env.TS_PATH || '/home/claude/.npm-global/lib/node_modules/typescript'); }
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
const [file] = process.argv.slice(2);
const { Engine } = load(path.resolve(file));
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const engine = new Engine(input.data, { save: () => undefined, now: () => 1_800_000_000 });
const replies = [];
for (const [method, p, body] of input.calls) {
  const reply = await engine.handle(method, p, new URLSearchParams(), body ?? null, new Headers());
  replies.push({ status: reply.status, json: reply.json ?? null });
}
process.stdout.write(JSON.stringify(replies));

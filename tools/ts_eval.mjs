// Runs a function from a TypeScript module on JSON input, for tests that compare TS with Python.
// Usage: node tools/ts_eval.mjs src/engine/matcher.ts match < input.json   (input: list of argument lists)
// Or run a whole API sequence through the phone engine for the service parity test:
//   node tools/ts_eval.mjs src/engine/local.ts __engine__ < {clock, ops:[{method,path,body}]}
//   -> {responses: [{status, json, text}]}   (a body sent with type application/json is parsed, as the server's tests do)
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const require = createRequire(import.meta.url);
let ts;
try { ts = require('typescript'); } catch { ts = require(process.env.TS_PATH || '/home/claude/.npm-global/lib/node_modules/typescript'); }
const [file, fn] = process.argv.slice(2);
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

async function runEngine() {
  const { Engine, emptyData } = load(path.resolve('src/engine/local.ts'));
  const spec = JSON.parse(fs.readFileSync(0, 'utf8'));
  const clock = spec.clock;
  const engine = new Engine(spec.data ?? emptyData(), { now: () => clock });
  const headers = (h) => (typeof Headers !== 'undefined' ? new Headers(h || {}) : { get: () => null });
  const responses = [];
  for (const op of spec.ops) {
    const url = new URL(op.path, 'http://engine.local');
    const reply = await engine.handle(op.method, url.pathname, url.searchParams, op.body ?? null, headers(op.headers));
    let json = reply.json === undefined ? null : reply.json;
    let text = reply.text === undefined ? null : reply.text;
    // The server's tests parse a body by its Content-Type; a JSON download (the backup) is JSON here too.
    if (json === null && text !== null && reply.type === 'application/json') {
      try { json = JSON.parse(text); text = null; } catch { /* not JSON after all: keep the text */ }
    }
    responses.push({ status: reply.status, json, text });
  }
  return { responses };
}

if (fn === '__engine__') {
  const { responses } = await runEngine();
  process.stdout.write(JSON.stringify({ responses }));
} else {
  const f = load(path.resolve(file))[fn];
  const input = JSON.parse(fs.readFileSync(0, 'utf8'));
  process.stdout.write(JSON.stringify(input.map((args) => f(...args))));
}

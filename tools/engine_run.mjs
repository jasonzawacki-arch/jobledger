// Builds the phone engine (src/engine/local.ts) from a JSON data set and times one method call on it,
// for tests that need a live Engine rather than a plain exported function (tools/ts_eval.mjs).
// Usage: node tools/engine_run.mjs src/engine/local.ts listJobs '[true]' '{"now":1700000000}' < data.json
// The last two arguments are optional: the method's arguments, and the Engine options (a numeric `now`
// becomes a fixed clock). Prints {"ms": <the call's time>, "result": <what the method returned>}.
import fs from 'node:fs';
import path from 'node:path';
import { load } from './ts_load.mjs';
const [file, method, argsJson = '[]', optsJson = '{}'] = process.argv.slice(2);
const { Engine } = load(path.resolve(file));
const opts = JSON.parse(optsJson);
if (typeof opts.now === 'number') { const fixed = opts.now; opts.now = () => fixed; }
const engine = new Engine(JSON.parse(fs.readFileSync(0, 'utf8')), opts);
if (typeof engine[method] !== 'function') throw new Error(`Engine has no method ${method}`);
const started = performance.now();
const result = engine[method](...JSON.parse(argsJson));
const ms = performance.now() - started;
process.stdout.write(JSON.stringify({ ms, result }));

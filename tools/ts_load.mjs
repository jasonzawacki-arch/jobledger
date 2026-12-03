// Loads a TypeScript module from the repo into this Node process, for tests that run the real code.
// Relative imports resolve to the matching .ts file; modules are cached, so a diamond import loads once.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const require = createRequire(import.meta.url);
let ts;
try { ts = require('typescript'); } catch { ts = require(process.env.TS_PATH || '/home/claude/.npm-global/lib/node_modules/typescript'); }
const cache = new Map();
export function load(p) {
  if (cache.has(p)) return cache.get(p).exports;
  const mod = { exports: {} };
  cache.set(p, mod);
  const out = ts.transpileModule(fs.readFileSync(p, 'utf8'), { compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS } }).outputText;
  const req = (s) => load(path.resolve(path.dirname(p), s.replace(/\.js$/, '') + '.ts'));
  vm.runInThisContext(`(function(exports, require, module){${out}\n})`)(mod.exports, req, mod);
  return mod.exports;
}

// Runs src/engine/store.ts's save() and saveMeta() against a fake IndexedDB whose readwrite transactions can
// be made to abort the way a storage-pressure commit failure does: only `abort` fires, never `error`.
// tests/test_store_abort.py reads the JSON this prints. Usage: node tools/store_eval.mjs
// Output: { abortedSave, lsAfterAbort, nextSave, diskAfterNext, lsAfterNext, bothFailSave, saveFailedEvents,
//           abortedMeta, lsMtAfterAbort, nextMeta, diskMtAfterNext }. A save that never settles reports 'hung'.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const root = path.dirname(path.dirname(new URL(import.meta.url).pathname));

// The database as it sits on disk: store name -> key -> value. Only a committed transaction writes here.
const disk = new Map([['state', new Map()]]);
let failCommits = 0; // how many upcoming readwrite transactions abort at commit

function quota() {
  const e = new Error('The quota has been exceeded.');
  e.name = 'QuotaExceededError';
  return e;
}

function tx(storeName, mode) {
  const t = { error: null, oncomplete: null, onerror: null, onabort: null, ops: [], done: false, timer: null };
  const later = (fn) => setTimeout(fn, 0);
  // Commit once no request has been added for a macrotask, so callbacks that issue more requests keep the tx alive.
  const arm = () => { clearTimeout(t.timer); t.timer = setTimeout(commit, 0); };
  function commit() {
    if (t.done) return;
    t.done = true;
    if (mode === 'readwrite' && failCommits > 0) {
      failCommits--;
      t.error = quota();
      t.onabort && t.onabort(); // the storage-pressure path: abort fires and nothing else does
      return;
    }
    for (const op of t.ops) if (op.kind === 'put') disk.get(storeName).set(op.key, structuredClone(op.value));
    t.oncomplete && t.oncomplete();
  }
  const store = {
    put(value, key) {
      const req = { result: undefined, error: null, onsuccess: null, onerror: null };
      t.ops.push({ kind: 'put', key, value });
      later(() => req.onsuccess && req.onsuccess());
      arm();
      return req;
    },
    get(key) {
      const req = { result: undefined, error: null, onsuccess: null, onerror: null };
      later(() => {
        const v = disk.get(storeName).get(key);
        req.result = v === undefined ? undefined : structuredClone(v);
        req.onsuccess && req.onsuccess();
      });
      arm();
      return req;
    },
  };
  arm();
  return Object.assign(t, { objectStore: () => store });
}

let dbOpened = false;
globalThis.indexedDB = {
  open() {
    const req = { result: null, error: null, onsuccess: null, onerror: null, onupgradeneeded: null };
    setTimeout(() => {
      req.result = {
        close() {},
        createObjectStore(name) { disk.set(name, new Map()); return {}; },
        transaction: (storeName, mode) => tx(storeName, mode),
      };
      if (!dbOpened) { dbOpened = true; req.onupgradeneeded && req.onupgradeneeded(); }
      req.onsuccess && req.onsuccess();
    }, 0);
    return req;
  },
};

// A localStorage that can be told to refuse writes, as a full one does.
const lsData = new Map();
let lsFull = false;
globalThis.localStorage = {
  getItem: (k) => (lsData.has(k) ? lsData.get(k) : null),
  setItem(k, v) { if (lsFull) throw quota(); lsData.set(k, String(v)); },
  removeItem: (k) => { lsData.delete(k); },
};

const events = [];
globalThis.window = new EventTarget();
for (const type of ['jobledger:save-failed']) {
  window.addEventListener(type, () => events.push(type));
}
globalThis.CustomEvent = globalThis.CustomEvent || class extends Event {
  constructor(type) { super(type); }
};

// Transpile store.ts and load it as CommonJS; './local' is stubbed because save/saveMeta never touch it.
const modules = new Map();
function load(file) {
  if (modules.has(file)) return modules.get(file).exports;
  const mod = { exports: {} };
  modules.set(file, mod);
  const out = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS },
  }).outputText;
  const req = (spec) => {
    if (spec === './local') return { emptyData: () => ({}) };
    return load(path.resolve(path.dirname(file), spec.replace(/\.js$/, '') + '.ts'));
  };
  vm.runInThisContext(`(function(exports, require, module){${out}\n})`)(mod.exports, req, mod);
  return mod.exports;
}
const { save, saveMeta } = load(path.join(root, 'src/engine/store.ts'));

// Settles to 'settled' or 'hung' so a save that never returns cannot hang this harness.
const race = (p) => Promise.race([
  p.then(() => 'settled'),
  new Promise((resolve) => setTimeout(() => resolve('hung'), 1000)),
]);
const data = (id) => ({ app: 'jobledger', version: 1, jobs: [{ id }], events: [], contacts: [], prep: [], interviews: [], resume: '' });
const diskValue = (key) => (disk.get('state').has(key) ? disk.get('state').get(key) : null);

const out = {};
const A = data('a'), B = data('b'), C = data('c');

// 1. A commit that aborts (quota) with localStorage working: the fallback must take the save.
failCommits = 1;
out.abortedSave = await race(save(A));
out.lsAfterAbort = lsData.get('jobledger.data') === JSON.stringify(A);

// 2. The next save must still complete, and a successful IndexedDB save retires the fallback.
out.nextSave = await race(save(B));
out.diskAfterNext = JSON.stringify(diskValue('data')) === JSON.stringify(B);
out.lsAfterNext = lsData.has('jobledger.data');

// 3. A commit that aborts and a full localStorage: the page must be told the save failed.
failCommits = 1;
lsFull = true;
out.bothFailSave = await race(save(C));
lsFull = false;
out.saveFailedEvents = events.length;

// 4. The same for saveMeta: an aborted change-time write falls back to localStorage.
failCommits = 1;
out.abortedMeta = await race(saveMeta({ x: 1 }));
out.lsMtAfterAbort = lsData.get('jobledger.data.mt') === JSON.stringify({ x: 1 });

// 5. The next change-time write must complete too.
out.nextMeta = await race(saveMeta({ y: 2 }));
out.diskMtAfterNext = JSON.stringify(diskValue('mt')) === JSON.stringify({ y: 2 });

process.stdout.write(JSON.stringify(out) + '\n');
process.exit(0);

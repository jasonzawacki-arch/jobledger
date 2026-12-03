// Drives src/engine/store.ts against a stubbed IndexedDB and localStorage, for tests/test_store_abort.py.
// Usage: node tests/store_abort.mjs <scenario>   (prints one JSON object)
// A stubbed transaction that aborts fires only `abort` (no `error`), the way a failed commit does in a browser.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const LS = 'jobledger.data', LS_MT = 'jobledger.data.mt';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
/** 'resolved', 'rejected', or 'pending' if the write never settles within the wait. */
const settle = (p, ms = 300) => Promise.race([
  p.then(() => 'resolved', () => 'rejected'),
  sleep(ms).then(() => 'pending'),
]);

// Each transaction takes the next outcome from `outcomes` ('complete' or 'abort'); default 'complete'.
function stubBrowser({ outcomes = [], lsFails = false }) {
  const ls = new Map(), events = [], txLog = [];
  let n = 0;
  const db = {
    transaction() {
      const outcome = outcomes[n++] ?? 'complete';
      txLog.push(outcome);
      const tx = { error: null, oncomplete: null, onerror: null, onabort: null, objectStore: () => ({ put() {} }) };
      setTimeout(() => {
        if (outcome === 'abort') {
          tx.error = new DOMException('stub quota exceeded', 'QuotaExceededError');
          tx.onabort?.();
        } else {
          tx.oncomplete?.();
        }
      }, 0);
      return tx;
    },
  };
  globalThis.indexedDB = {
    open() {
      const req = { result: db };
      setTimeout(() => req.onsuccess?.({}), 0);
      return req;
    },
  };
  globalThis.localStorage = {
    getItem: (k) => (ls.has(k) ? ls.get(k) : null),
    setItem(k, v) {
      if (lsFails) throw new DOMException('stub quota exceeded', 'QuotaExceededError');
      ls.set(k, String(v));
    },
    removeItem: (k) => { ls.delete(k); },
  };
  globalThis.window = { dispatchEvent: (e) => { events.push(e.type); return true; } };
  globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
  return { ls, events, txLog };
}

// Transpiles store.ts to CommonJS and runs it; './local' is replaced by a stub (only emptyData is used on load).
function loadStore(file) {
  const src = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS },
  }).outputText;
  const mod = { exports: {} };
  const req = (s) => {
    if (s === './local') return { emptyData: () => ({}) };
    throw new Error(`unexpected import ${s}`);
  };
  vm.runInThisContext(`(function(exports, require, module){${src}\n})`)(mod.exports, req, mod);
  return mod.exports;
}

const store = loadStore(path.join(ROOT, 'src/engine/store.ts'));
const DATA = (tag) => ({ jobs: [{ id: tag }] });
const out = {};

switch (process.argv[2]) {
  case 'save_abort_then_save': {
    const { ls, events, txLog } = stubBrowser({ outcomes: ['abort', 'complete'] });
    out.first = await settle(store.save(DATA('a')));
    out.fallbackAfterFirst = ls.has(LS) ? JSON.parse(ls.get(LS)) : null;
    out.second = await settle(store.save(DATA('b')));
    out.fallbackAfterSecond = ls.has(LS);
    out.events = events;
    out.txLog = txLog;
    break;
  }
  case 'save_abort_fallback_fails': {
    const { events } = stubBrowser({ outcomes: ['abort', 'complete'], lsFails: true });
    out.first = await settle(store.save(DATA('a')));
    out.events = events;
    out.second = await settle(store.save(DATA('b')));
    out.eventsAfterSecond = events;
    break;
  }
  case 'meta_abort_then_meta': {
    const { ls, events, txLog } = stubBrowser({ outcomes: ['abort', 'complete'] });
    out.first = await settle(store.saveMeta({ j1: 5 }));
    out.fallbackAfterFirst = ls.has(LS_MT) ? JSON.parse(ls.get(LS_MT)) : null;
    out.second = await settle(store.saveMeta({ j1: 6 }));
    out.events = events;
    out.txLog = txLog;
    break;
  }
  case 'meta_abort_fallback_fails': {
    const { events } = stubBrowser({ outcomes: ['abort', 'complete'], lsFails: true });
    out.first = await settle(store.saveMeta({ j1: 5 }));
    out.events = events;
    out.second = await settle(store.saveMeta({ j1: 6 }));
    break;
  }
  default:
    throw new Error(`unknown scenario ${process.argv[2]}`);
}
process.stdout.write(JSON.stringify(out));

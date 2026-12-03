// Saves the phone app's data in the browser's own database (IndexedDB), with localStorage as a fallback.
// The whole data set is one record in backup format, written after every change.
import { Data, emptyData } from './local';

const DB = 'jobledger', STORE = 'state', KEY = 'data', LS = 'jobledger.data';
/** Where a saved record that could not be read is kept, untouched, so the next save cannot lose it. */
const CORRUPT = 'jobledger.data.corrupt';

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

/** A saved record the engine can use, or undefined when it is partial, from another version, or not a
 * record at all. Checked at load because a bad one throws later in local.ts and blanks the app. */
function read(raw: unknown): Data | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const o = raw as Record<string, unknown>;
  if (o.app !== 'jobledger' || o.version !== 1 || !Array.isArray(o.jobs) || !Array.isArray(o.events)) return undefined;
  // The backup format treats these as optional (see Engine.restore), so fill them in rather than call
  // a record that simply predates them unreadable.
  return {
    app: 'jobledger', version: 1, exported_at: typeof o.exported_at === 'number' ? o.exported_at : undefined,
    jobs: o.jobs as Data['jobs'], events: o.events as Data['events'],
    contacts: Array.isArray(o.contacts) ? (o.contacts as Data['contacts']) : [],
    prep: Array.isArray(o.prep) ? (o.prep as Data['prep']) : [],
    interviews: Array.isArray(o.interviews) ? (o.interviews as Data['interviews']) : [],
    resume: typeof o.resume === 'string' ? o.resume : '',
  };
}

/** An unreadable record as text, for the kept copy: '' when it cannot be written out. */
function textOf(raw: unknown): string {
  try {
    const text = JSON.stringify(raw);
    return typeof text === 'string' ? text : '';
  } catch { return ''; }
}

/** Copies an unreadable record under its own key, untouched, and says whether there is now a copy to
 * offer back. A copy set aside on an earlier load is never replaced: the first one is both the oldest
 * and the only one that cannot be the empty record the app is about to write. */
function keep(text: string): boolean {
  if (!text) return false;
  try {
    if (!localStorage.getItem(CORRUPT)) localStorage.setItem(CORRUPT, text);
    return !!localStorage.getItem(CORRUPT);
  } catch { return false; }
}

/** Marks the page for the one-line notice, and tells the listener the phone and Play entries install
 * (src/engine/data-warning.ts) that the kept copy is there to offer back. */
function announce(): void {
  (window as unknown as { __JL_CORRUPT__?: boolean }).__JL_CORRUPT__ = true;
  window.dispatchEvent(new CustomEvent('jobledger:data-corrupt'));
}

export async function load(): Promise<Data> {
  let bad = '';
  try {
    const db = await open();
    const raw = await new Promise<unknown>((resolve, reject) => {
      const req = db.transaction(STORE, 'readonly').objectStore(STORE).get(KEY);
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    if (raw !== undefined) {
      const d = read(raw);
      if (d) return d;
      bad = textOf(raw);
    }
  } catch { /* fall through to localStorage */ }
  try {
    const raw = localStorage.getItem(LS);
    if (raw !== null) {
      let d: Data | undefined;
      try { d = read(JSON.parse(raw)); } catch { d = undefined; }
      if (d) { if (keep(bad)) announce(); return d; }
      if (!bad) bad = raw;
    }
  } catch { /* nothing readable saved */ }
  if (keep(bad)) announce();
  return emptyData();
}

let pending: Promise<void> = Promise.resolve();
/** Saves in order; a failed save is reported once on the page. */
export function save(d: Data): Promise<void> {
  const copy = JSON.parse(JSON.stringify(d)) as Data;
  pending = pending.then(async () => {
    try {
      const db = await open();
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction(STORE, 'readwrite');
        tx.objectStore(STORE).put(copy, KEY);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      });
    } catch {
      try { localStorage.setItem(LS, JSON.stringify(copy)); } catch { window.dispatchEvent(new CustomEvent('jobledger:save-failed')); }
    }
  });
  return pending;
}

/** Change times per record, for Google Drive sync (a second record next to the data). */
export async function loadMeta(): Promise<Record<string, number>> {
  try {
    const db = await open();
    return await new Promise((resolve, reject) => {
      const req = db.transaction(STORE, 'readonly').objectStore(STORE).get('mt');
      req.onsuccess = () => resolve((req.result as Record<string, number>) || {});
      req.onerror = () => reject(req.error);
    });
  } catch {
    try { return JSON.parse(localStorage.getItem(LS + '.mt') || '{}') as Record<string, number>; } catch { return {}; }
  }
}
let pendingMeta: Promise<void> = Promise.resolve();
/** Writes change times in order, like save(): a delayed earlier write (e.g. from just before a
 * backup restore) must not land after a later one and resurrect the old times. The copy is taken
 * at call time, and a failed write falls back to localStorage inside the serialized unit, so it
 * cannot poison later writes. */
export function saveMeta(mt: Record<string, number>): Promise<void> {
  const copy = { ...mt };
  pendingMeta = pendingMeta.then(async () => {
    try {
      const db = await open();
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction(STORE, 'readwrite');
        tx.objectStore(STORE).put(copy, 'mt');
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      });
    } catch {
      try { localStorage.setItem(LS + '.mt', JSON.stringify(copy)); } catch { /* best effort */ }
    }
  });
  return pendingMeta;
}

/** Asks the browser not to clear the data when the phone runs low on space. */
export function keepData(): void {
  try { void navigator.storage?.persist?.(); } catch { /* not supported */ }
}

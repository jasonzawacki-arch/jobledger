// Saves the phone app's data in the browser's own database (IndexedDB), with localStorage as a fallback.
// The whole data set is one record in backup format, written after every change. Each save also records
// when it was written, so a load can tell the newer of the two copies apart instead of trusting IndexedDB.
import { Data, emptyData } from './local';
// Issue #555: save() refuses to overwrite a record another window wrote later, and fires
// jobledger:data-stale; this module is the one line the page shows when that happens.
import './stale-warning';

const DB = 'jobledger', STORE = 'state', KEY = 'data', LS = 'jobledger.data';
/** When each copy was saved: the record's companion key in IndexedDB, and its own localStorage key. */
const AT = 'saved_at', LS_AT = 'jobledger.data.at';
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

/** Closes a connection this module opened, tolerating one the browser has already closed: a throw here
 * would replace the real error of the call whose finally it is. */
function close(db: IDBDatabase): void {
  try { db.close(); } catch { /* already closed */ }
}

/** Runs one read or write on a connection this call owns, and closes it whichever way the call ends.
 * A connection left open keeps the database busy: a later schema upgrade fires onblocked until every
 * page lets go of it, so a long session that opened one per change could never upgrade. */
async function withDb<T>(work: (db: IDBDatabase) => Promise<T>): Promise<T> {
  const db = await open();
  try { return await work(db); } finally { close(db); }
}

/** The saved_at this tab loaded or last wrote. Before writing, save() compares the stored saved_at with
 * this one: a newer value means another window has written since, so this tab's copy is stale and must
 * not be written over the newer record. */
let seenAt = 0;

/** The time a save happened, never repeating or going backwards: a fallback written in the same
 * millisecond as the IndexedDB record before it must still count as the newer of the two. */
let lastStamp = 0;
function stamp(): number {
  const t = Date.now();
  lastStamp = t > lastStamp ? t : lastStamp + 1;
  return lastStamp;
}

/** A save time, or 0 for a record saved before saves carried one. */
function timeOf(raw: unknown): number {
  return typeof raw === 'number' && Number.isFinite(raw) ? raw : 0;
}

/** The time the localStorage copy was saved, or 0 when it carries none: a copy from before saves were
 * time-stamped is older than any IndexedDB record that has a time. */
function localTime(): number {
  try { return timeOf(Number(localStorage.getItem(LS_AT))); } catch { return 0; }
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

/** Tells the page a save was refused because another window wrote a newer record first, so the app can
 * show its one calm line with a Reload instead of dropping the change quietly. */
function stale(): void {
  window.dispatchEvent(new CustomEvent('jobledger:data-stale'));
}

export async function load(): Promise<Data> {
  let bad = '';
  let fromDb: Data | undefined;
  let dbAt = 0;
  try {
    const [raw, savedAt] = await withDb((db) => new Promise<[unknown, unknown]>((resolve, reject) => {
      const store = db.transaction(STORE, 'readonly').objectStore(STORE);
      const get = store.get(KEY), getAt = store.get(AT);
      get.onsuccess = () => {
        getAt.onsuccess = () => resolve([get.result, getAt.result]);
        getAt.onerror = () => reject(getAt.error);
      };
      get.onerror = () => reject(get.error);
    }));
    if (raw !== undefined) {
      const d = read(raw);
      if (d) { fromDb = d; dbAt = timeOf(savedAt); }
      else bad = textOf(raw);
    }
  } catch { /* fall through to localStorage */ }
  let fromLs: Data | undefined;
  try {
    const raw = localStorage.getItem(LS);
    if (raw !== null) {
      let d: Data | undefined;
      try { d = read(JSON.parse(raw)); } catch { d = undefined; }
      if (d) fromLs = d;
      else if (!fromDb && !bad) bad = raw;
    }
  } catch { /* nothing readable saved */ }
  const lsAt = localTime();
  lastStamp = Math.max(lastStamp, dbAt, lsAt);
  // A transient IndexedDB failure leaves the fallback holding edits the database record never got:
  // it wins whenever it was saved after that record. An older fallback is not even offered as a copy.
  if (fromLs && (!fromDb || lsAt > dbAt)) { seenAt = lsAt; if (keep(bad)) announce(); return fromLs; }
  if (fromDb) { seenAt = dbAt; return fromDb; }
  seenAt = 0;
  if (keep(bad)) announce();
  return emptyData();
}

let pending: Promise<void> = Promise.resolve();
/** Saves in order; a failed save is reported once on the page. A successful IndexedDB save retires the
 * localStorage fallback, which is now the older copy. Before writing, the stored saved_at is read and
 * compared with the one this tab loaded or last wrote: when it is newer, another window has written
 * since, so the save is refused rather than silently overwriting it, and the page is told. */
export function save(d: Data): Promise<void> {
  const copy = JSON.parse(JSON.stringify(d)) as Data;
  pending = pending.then(async () => {
    try {
      const at = stamp();
      let refused = false;
      await withDb((db) => new Promise<void>((resolve, reject) => {
        const tx = db.transaction(STORE, 'readwrite');
        const store = tx.objectStore(STORE);
        const getAt = store.get(AT);
        // The read and both writes are one transaction, so two tabs saving at the same moment cannot
        // both pass the check: the second sees the first's saved_at and leaves that record alone.
        getAt.onsuccess = () => {
          try {
            if (timeOf(getAt.result) > seenAt) { refused = true; return; }
            store.put(copy, KEY);
            store.put(at, AT);
          } catch (e) { reject(e); }
        };
        getAt.onerror = () => reject(getAt.error);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      }));
      if (refused) { stale(); return; }
      seenAt = at;
      try { localStorage.removeItem(LS); localStorage.removeItem(LS_AT); } catch { /* nothing to retire */ }
      keepData();
    } catch {
      const at = stamp();
      try {
        localStorage.setItem(LS, JSON.stringify(copy));
        localStorage.setItem(LS_AT, String(at));
        seenAt = at;
      } catch { window.dispatchEvent(new CustomEvent('jobledger:save-failed')); }
    }
  });
  return pending;
}

/** Change times per record, for Google Drive sync (a second record next to the data). */
export async function loadMeta(): Promise<Record<string, number>> {
  try {
    return await withDb((db) => new Promise<Record<string, number>>((resolve, reject) => {
      const req = db.transaction(STORE, 'readonly').objectStore(STORE).get('mt');
      req.onsuccess = () => resolve((req.result as Record<string, number>) || {});
      req.onerror = () => reject(req.error);
    }));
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
      await withDb((db) => new Promise<void>((resolve, reject) => {
        const tx = db.transaction(STORE, 'readwrite');
        tx.objectStore(STORE).put(copy, 'mt');
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      }));
    } catch {
      try { localStorage.setItem(LS + '.mt', JSON.stringify(copy)); } catch { /* best effort */ }
    }
  });
  return pendingMeta;
}

let keepAsked = false;
let kept: boolean | null = null;
/** Whether the browser granted persistent storage: true or false once it answers, null before that or when it cannot be asked. */
export function dataKept(): boolean | null { return kept; }
/** Asks the browser once, after the first successful save, not to clear the data when the phone runs low on
 * space. Never load-bearing: a missing API or a refusal only changes the hint on the Data tab. */
function keepData(): void {
  if (keepAsked) return;
  keepAsked = true;
  try {
    void navigator.storage?.persist?.().then((granted) => {
      kept = granted === true;
      window.dispatchEvent(new CustomEvent('jobledger:persist'));
    }, () => { /* refused or failed: the hint says the browser may clear the data */ });
  } catch { /* not supported */ }
}

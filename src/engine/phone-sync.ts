// Optional Google Drive sync for the phone app (data kept on the device). Each job, event, contact, prep item
// and interview is one sync item ("jobs:12"), plus the resume; a change time is kept per item by comparing each
// save with the one before. See gsync.ts for how a sync runs.
import type { Data, Engine } from './local';
import { Sync, TOMBSTONE_MS, type Items, type SyncState } from './gsync';
import { clientId } from './gsync-config';
import { loadMeta, save, saveMeta } from './store';

const TABLES = ['jobs', 'events', 'contacts', 'prep', 'interviews'] as const;
type Table = typeof TABLES[number];
type Rec = { id: number; job_id?: number; created_at?: number };

function snapshot(d: Data): Record<string, string> {
  const o: Record<string, string> = {};
  for (const t of TABLES) for (const r of d[t] as Rec[]) o[t + ':' + r.id] = JSON.stringify(r);
  o.resume = JSON.stringify(d.resume || '');
  return o;
}

/** Keeps change times (mt) up to date as the engine saves; tombstones (deleted items) keep their time too. */
export class Tracker {
  snap: Record<string, string> = {};
  mt: Record<string, number> = {};
  async start(d: Data): Promise<void> {
    this.mt = await loadMeta();
    this.snap = snapshot(d);
  }
  /** Called with every save: marks what changed since the last one. */
  saved(d: Data): boolean {
    const now = Date.now(), next = snapshot(d);
    let changed = false;
    for (const k of Object.keys(next)) if (next[k] !== this.snap[k]) { this.mt[k] = now; changed = true; }
    for (const k of Object.keys(this.snap)) if (!(k in next)) { this.mt[k] = now; changed = true; }
    // A tombstone past the window leaves the change-time map too (compact() in gsync.ts leaves it out of the file).
    let pruned = false;
    for (const k of Object.keys(this.mt)) if (!(k in next) && now - this.mt[k] > TOMBSTONE_MS) { delete this.mt[k]; pruned = true; }
    this.snap = next;
    if (changed || pruned) void saveMeta(this.mt);
    return changed;
  }
  /** Called with the dataset right after a backup restore: the restored records are historical values,
   * not fresh edits, so their change times are cleared (rebased). They then export at t=0, so the next
   * sync reconciles per record without the restored copy out-ranking the other device: any synced entry
   * with a real change time wins (newer edits win; deletions stay deleted instead of being resurrected),
   * a restored record with no synced entry is kept and re-uploaded, and pre-restore tombstones are
   * dropped (a restore is not a delete). Later genuine edits still diff against the restored snapshot
   * in saved() and get fresh change times. With sync on, Engine.restore already renumbered child records
   * (events, contacts, interviews, prep) to fresh ids, so a synced entry left at the small id they used
   * to have cannot replace an unrelated restored child; jobs keep their ids so edits and deletions still
   * reconcile against them. */
  restored(d: Data): void {
    this.snap = snapshot(d);
    this.mt = {};
    void saveMeta(this.mt);
  }
  items(d: Data): Items {
    const it: Items = {};
    for (const t of TABLES) for (const r of d[t] as Rec[]) it[t + ':' + r.id] = { t: this.mt[t + ':' + r.id] || 0, v: r };
    it.resume = { t: this.mt.resume || 0, v: d.resume || '' };
    for (const k of Object.keys(this.mt)) if (!(k in it) && this.mt[k]) it[k] = { t: this.mt[k], v: null };
    return it;
  }
}

/** Puts merged items into the data set; returns nothing, the caller saves. */
function applyItems(d: Data, items: Items, keys: string[]): void {
  for (const k of keys) {
    const x = items[k];
    if (k === 'resume') { d.resume = (x.v as string) ?? ''; continue; }
    const [t, sid] = k.split(':') as [Table, string];
    if (!TABLES.includes(t)) continue;
    const id = Number(sid), list = d[t] as Rec[], i = list.findIndex((r) => r.id === id);
    if (x.v === null) { if (i >= 0) list.splice(i, 1); }
    else if (i >= 0) list[i] = x.v as Rec;
    else list.push(x.v as Rec);
  }
  for (const t of TABLES) (d[t] as Rec[]).sort((a, b) => a.id - b.id);
}

/** Before the first Combine: local records whose ids mean something else in Drive get new ids. */
function renumber(d: Data, remote: Items, tr: Tracker): void {
  // Issue #507: the new ids come from a counter seeded once from Date.now()*100, stepping past any id
  // already used in that table here or anywhere in the Drive copy (a tombstone there still owns its
  // key). Drawing each id at random from about 1,100 values instead meant that with a few hundred
  // conflicting events two records almost surely got the same new id — and since sync items are keyed
  // by table:id, the second of the pair then overwrote the first and it was lost on the next sync.
  const taken = new Map<Table, Set<number>>();
  for (const t of TABLES) taken.set(t, new Set<number>());
  for (const t of TABLES) for (const r of d[t] as Rec[]) taken.get(t)!.add(r.id);
  for (const k of Object.keys(remote)) {
    const [t, sid = ''] = k.split(':');
    const ids = taken.get(t as Table);
    if (ids && /^\d+$/.test(sid)) ids.add(Number(sid));
  }
  let next = Date.now() * 100;
  const fresh = (t: Table): number => {
    const ids = taken.get(t)!;
    while (ids.has(next)) next++;
    ids.add(next);
    return next++;
  };
  const jobMap = new Map<number, number>();
  for (const t of TABLES) {
    for (const r of d[t] as Rec[]) {
      const k = t + ':' + r.id, other = remote[k];
      if (!other) continue;
      const o = other.v as Rec | null; // null: deleted in Drive, so this id is taken by another record
      const same = !!o && (t === 'jobs' ? o.created_at === r.created_at : JSON.stringify(o) === JSON.stringify(r));
      if (same) continue;
      const nid = fresh(t);
      if (t === 'jobs') jobMap.set(r.id, nid);
      delete tr.snap[k]; // the old key now means the record from Drive: no delete mark for it
      delete tr.mt[k];
      r.id = nid;
    }
  }
  if (jobMap.size) for (const t of TABLES) if (t !== 'jobs') for (const r of d[t] as Rec[]) if (r.job_id != null && jobMap.has(r.job_id)) r.job_id = jobMap.get(r.job_id);
}

export function startSync(engine: Engine, tr: Tracker): Sync | null {
  if (!clientId()) return null;
  const chip = document.createElement('button');
  chip.id = 'gsc'; chip.type = 'button'; chip.hidden = true;
  let sync: Sync | null = null, applying = false;
  const shown = (s: SyncState) => {
    chip.hidden = !s.on || !(s.tap || s.busy);
    chip.textContent = s.busy ? 'Syncing...' : 'Sync';
    chip.disabled = s.busy;
    window.dispatchEvent(new CustomEvent('jobledger:sync'));
  };
  sync = new Sync('jobledger', clientId(), {
    items: async () => tr.items(engine.d),
    async apply(items, keys) {
      applying = true;
      try {
        applyItems(engine.d, items, keys);
        tr.snap = snapshot(engine.d);
        for (const k of keys) tr.mt[k] = items[k].t;
        await saveMeta(tr.mt);
        await save(engine.d);
      } finally {
        applying = false;
      }
      window.dispatchEvent(new CustomEvent('jobledger:data'));
    },
    hasData: () => engine.d.jobs.length > 0,
    async prepare(remote) {
      renumber(engine.d, remote, tr);
      tr.saved(engine.d);
      await save(engine.d);
    },
  }, shown);
  chip.addEventListener('click', () => sync && sync.now(true));
  document.body.appendChild(chip);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && sync) void sync.now(false); });
  (window as unknown as { __JL_SYNC__: Sync }).__JL_SYNC__ = sync;
  // the engine's save callback calls this after each change
  (window as unknown as { __JL_SYNC_CHANGED__: () => void }).__JL_SYNC_CHANGED__ = () => { if (!applying && sync) sync.changed(); };
  shown(sync.state);
  return sync;
}

import { api, ApiError, getAiKey, getToken, setAiKey, setToken } from './api';
import { calendarName, downloadName } from './engine/local';
import { dataKept, lastChangedAt } from './engine/store';
import { FREE_JOB_CAP, isPro, restoreGateMessage } from './pro';
import { CLOSED_LABEL, Interview, Job, Match, Pulse, Rewrite, SOURCES, STAGES } from './types';
import { checkForUpdate, snoozeVersion, ReleaseInfo } from './update';
import { calLink, contactedAgo, esc, fullDate, haptic, userTimeZone, isoDay, MONTHS_SHORT, plural, safeUrl, shortDate, tile, whenLocal } from './util';

/** Which build this is: served by the Python server, the installable phone app, the demo, or the Play build. */
const BUILD: 'server' | 'phone' | 'demo' | 'play' = ((window as unknown as { __JL_MODE__?: string }).__JL_MODE__ as 'phone' | 'demo' | 'play') || 'server';
/** Touch-primary input (Req. 9): HTML5 drag-and-drop between columns does not work there. */
const TOUCH = typeof matchMedia === 'function'
  && (matchMedia('(pointer: coarse)').matches || navigator.maxTouchPoints > 0);
const ADD_DEFAULTS_KEY = 'jobledger.addDefaults';
function addDefaults(): { stage: number; source: string } {
  try {
    const parsed = JSON.parse(localStorage.getItem(ADD_DEFAULTS_KEY) || 'null') as { stage?: unknown; source?: unknown } | null;
    return {
      stage: parsed?.stage === 1 ? 1 : 0,
      source: typeof parsed?.source === 'string' ? parsed.source : '',
    };
  } catch { return { stage: 0, source: '' }; }
}
function saveAddDefaults(data: Record<string, unknown>): void {
  try {
    localStorage.setItem(ADD_DEFAULTS_KEY, JSON.stringify({
      stage: Number(data.stage) === 1 ? 1 : 0,
      source: typeof data.source === 'string' ? data.source : '',
    }));
  } catch { /* remembering add defaults must never block adding a job */ }
}
/** The JobLedger server the phone app is connected to, if any. */
const REMOTE: string = (window as unknown as { __JL_REMOTE__?: string }).__JL_REMOTE__ || '';
/** Where the data lives: 'server' (a JobLedger server), 'phone' (saved on this device), 'demo' (sample data, not saved) or 'play' (the Play build's device storage). */
const MODE: 'server' | 'phone' | 'demo' | 'play' = BUILD === 'phone' && REMOTE ? 'server' : BUILD;
type View = 'board' | 'job' | 'pulse' | 'data';
interface State {
  view: View; jobs: Job[]; sel: number | null; detail: Job | null; pulse: Pulse | null; match: Match | null; resume: string;
  resumeDraft: boolean;
  showClosed: boolean; form: 'add' | 'edit' | null; confirmDelete: boolean; pendingRestore: any | null; confirmErase: boolean;
  needToken: boolean; error: string; importError: string; loaded: boolean; moveMenu: number | null; boardStage: number | null;
  rewrites: Record<string, Rewrite | 'busy'>; draft: boolean; editInterview: number | null;
  query: string; hits: Set<number> | null; whereError: boolean;
  duplicateContact: { id: number; name: string } | null;
}
const S: State = {
  view: 'board', jobs: [], sel: null, detail: null, pulse: null, match: null, resume: '', resumeDraft: false, showClosed: false, form: null,
  confirmDelete: false, pendingRestore: null, confirmErase: false, needToken: false, error: '', importError: '', loaded: false, moveMenu: null, boardStage: null, rewrites: {}, draft: false, editInterview: null,
  query: '', hits: null, whereError: false, duplicateContact: null,
};
/* ---------- Issue #76: the board's how-to hint collapses after the first card open or move ---------- */
// The user learns the board once. After they open or move a card, hide the how-to paragraph
// on every later visit. The flag lives in localStorage with the same try/catch pattern as the
// theme so private-mode or a full quota never blocks the UI.
const HINT_KEY = 'jobledger.hint.seen';
function hintSeen(): boolean { try { return localStorage.getItem(HINT_KEY) === '1'; } catch { return false; } }
function markHintSeen(): void { try { localStorage.setItem(HINT_KEY, '1'); } catch { /* ignore */ } }
/* ---------- Issue #26: in-app update prompt (GitHub Releases feed; see src/update.ts) ---------- */
// The Play build defers to Play's own updater, and that gate is now in place in
// checkUpdateAtBoot below (Issue #405): the Play build returns before any request, so it never
// reaches the GitHub feed and never shows a banner whose button sideloads an APK (Play policy
// forbids a self-update, Req. 2). The server, phone and demo builds check as before.
// The banner is a standalone slim element above the view, so render() cycles never disturb it
// and it never blocks the UI (no modal).
let pendingUpdate: ReleaseInfo | null = null;
function renderUpdateBanner(): void {
  let el = document.getElementById('update-banner');
  if (!pendingUpdate) { el?.remove(); return; }
  if (!el) {
    el = document.createElement('div');
    el.id = 'update-banner';
    const wrap = document.querySelector('.wrap');
    const main = document.getElementById('view');
    if (wrap && main) wrap.insertBefore(el, main); else document.body.prepend(el);
  }
  const u = pendingUpdate;
  el.className = 'banner update-banner';
  el.setAttribute('role', 'status');
  el.innerHTML = `<span>Update available — JobLedger ${esc(u.version)} is ready.</span><span class="update-actions">`
    + `<a class="btn" href="${esc(safeUrl(u.htmlUrl))}" target="_blank" rel="noopener noreferrer" data-update-info>Release notes</a>`
    + `<a class="btn pri" href="${esc(safeUrl(u.downloadUrl))}" target="_blank" rel="noopener noreferrer" data-update-go>Update</a>`
    + `<button class="update-dismiss" type="button" data-update-dismiss aria-label="Dismiss update ${esc(u.version)}">\u00d7</button></span>`;
}
async function checkUpdateAtBoot(): Promise<void> {
  // Issue #405: installed Play builds update through Google Play itself. The GitHub Releases
  // feed and its APK button are not allowed there, so the Play build returns before any
  // request is made (checkForUpdate is never called, not even to write its daily-check stamp).
  if (BUILD === 'play') return;
  try { pendingUpdate = await checkForUpdate(); } catch { pendingUpdate = null; } // fail silent, by design
  renderUpdateBanner();
}

const viewEl = document.getElementById('view') as HTMLElement;
const stripEl = document.getElementById('strip') as HTMLElement;
const tabsEl = document.getElementById('tabs') as HTMLElement;
const toastEl = document.getElementById('toast') as HTMLElement;
const stColor = (i: number) => `var(--st${i})`;
let toastTimer: number | undefined;
let toastFrame: number | undefined;
/* Issue #112: a role=status live region is announced only when its content changes, so the
   second of two identical messages ('Saved.', 'Saved.') went unspoken, and a message that
   replaced one still on screen could be swallowed with it. Clear the region now and set the
   text in the next animation frame, so every call is a fresh change a screen reader reads out.
   The pending frame is cancelled per call (a burst shows its last message) and the dismiss
   timer is cleared before the new one is armed, so no earlier call can cut a message short.
   The region is hidden while it is empty and shown in the same frame that sets its text, so
   a box with no words in it is never painted. */
/* Issue #446: a toast with a button (Undo) stays 6 s, and a delete toast 8 s, so a TalkBack or
   one-handed user can reach the button. Its dismiss timer pauses while the pointer is on the toast
   or pressing it, or focus is inside it, and resumes with the time it had left once all three let go. */
type ToastAction = 'button' | 'delete';
const toastHeld = { hover: false, press: false, focus: false };
let toastLeft = 0; // ms left on the dismiss timer
let toastRunning = false;
let toastSince = 0; // when the running timer was last armed
function toastPause(): void {
  if (!toastRunning) return;
  clearTimeout(toastTimer);
  toastRunning = false;
  toastLeft = Math.max(0, toastLeft - (Date.now() - toastSince));
}
function toastResume(): void {
  if (toastRunning || !toastEl.classList.contains('on') || Object.values(toastHeld).includes(true)) return;
  toastRunning = true;
  toastSince = Date.now();
  toastTimer = window.setTimeout(() => { toastRunning = false; toastEl.classList.remove('on'); }, toastLeft);
}
function toastHold(why: keyof typeof toastHeld, on: boolean): void {
  toastHeld[why] = on;
  if (on) toastPause(); else toastResume();
}
toastEl.addEventListener('pointerenter', () => toastHold('hover', true));
toastEl.addEventListener('pointerleave', () => { toastHeld.press = false; toastHold('hover', false); });
toastEl.addEventListener('pointerdown', () => toastHold('press', true));
toastEl.addEventListener('pointerup', () => toastHold('press', false));
toastEl.addEventListener('pointercancel', () => toastHold('press', false));
toastEl.addEventListener('focusin', () => toastHold('focus', true));
toastEl.addEventListener('focusout', () => toastHold('focus', false));
function toast(msg: string, action?: ToastAction): void {
  clearTimeout(toastTimer);
  toastRunning = false;
  // A pointer or focus still resting on the box carries over to this message; nothing else does.
  toastHeld.hover = toastEl.matches(':hover');
  toastHeld.press = false;
  toastHeld.focus = toastEl.contains(document.activeElement);
  if (toastFrame !== undefined) window.cancelAnimationFrame(toastFrame);
  toastEl.classList.remove('on');
  toastEl.classList.toggle('act', action !== undefined);
  toastEl.textContent = '';
  toastFrame = window.requestAnimationFrame(() => {
    toastFrame = undefined;
    toastEl.textContent = msg;
    toastEl.classList.add('on');
    toastLeft = Math.max(action === 'delete' ? 8000 : action ? 6000 : 2200, msg.length * 45);
    toastResume();
  });
}
// Test seam (tests/test_ui.py): no toast carries a button on main yet, so the timing tests reach toast() here.
(window as unknown as { __jlToast: typeof toast }).__jlToast = toast;
const active = () => S.jobs.filter((j) => !j.closed_reason);
const closed = () => S.jobs.filter((j) => j.closed_reason);
/** Today in the viewer's own calendar, as "YYYY-MM-DD" — the shape every date input holds. */
const todayIso = (): string => {
  const t = new Date();
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
};
const plusDaysIso = (days: number): string => {
  const t = new Date();
  t.setDate(t.getDate() + days);
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
};
/* Issue #488: which backup a chosen file is, before it replaces everything. Three similar files on a
   phone are indistinguishable by name, and the person is deciding whether this is yesterday's backup
   or an old one. The file's own exported_at (epoch seconds, written by both the phone engine's
   backup() and the server's Tracker.backup) names the day it was saved, read in the viewer's own
   calendar as "3 Dec 2026"; the jobs and contacts it holds say how much it brings, and the current
   job count says what it replaces. A file saved before the field existed, or one whose exported_at
   is not a real time, reads "Backup of unknown date" instead of being given a guessed one. */
function backupSavedOn(exportedAt: unknown): string | null {
  if (typeof exportedAt !== 'number' || !Number.isFinite(exportedAt) || exportedAt <= 0) return null;
  const d = new Date(exportedAt * 1000);
  if (Number.isNaN(d.getTime())) return null;
  return `${d.getDate()} ${MONTHS_SHORT[d.getMonth()]} ${d.getFullYear()}`;
}
function restoreSummary(backup: { jobs: unknown[]; contacts?: unknown[]; exported_at?: unknown }, currentJobs: number): string {
  const on = backupSavedOn(backup.exported_at);
  const jobs = backup.jobs.length, contacts = Array.isArray(backup.contacts) ? backup.contacts.length : 0;
  return `${on ? `Backup saved ${on}` : 'Backup of unknown date'}: ${plural(jobs, 'job')}, ${plural(contacts, 'contact')}. This replaces your current ${plural(currentJobs, 'job')}.`;
}
/** Issue #311 (DESIGN W1, fewer taps): the add-interview date-time prefilled with the next weekday at
 *  10:00 in the viewer's own local time, as a datetime-local value. "Next weekday" is the day after
 *  today, so a Friday or a Saturday lands on Monday (the weekend is skipped); the person can still
 *  change the day and the time before saving. */
function nextInterviewAt(): string {
  const t = new Date();
  t.setDate(t.getDate() + 1);
  while (t.getDay() === 0 || t.getDay() === 6) t.setDate(t.getDate() + 1);
  const p = (n: number): string => String(n).padStart(2, '0');
  return `${t.getFullYear()}-${p(t.getMonth() + 1)}-${p(t.getDate())}T10:00`;
}
/* ---------- Issue #212: the date of the last backup, so the Data tab can nudge ---------- */
// All data lives on this device; the user's own backup file is the only protection against a
// lost phone or cleared storage. The date is kept in localStorage with the same try/catch as the
// theme key, so private mode or a full quota never blocks the UI. In the demo build nothing is
// stored: its sample data is not real and its backup button cannot download.
const BACKUP_KEY = 'jobledger.lastBackup';
/* Issue #474: what the last backup held — job count, contact count and file name — kept in the same
   key family as its date. A person facing a new phone, or a restore prompt listing three similar
   files, can then tell which one is the right one. Local storage only; none of this touches the
   network, and it holds no job, person or resume text. */
const BACKUP_JOBS_KEY = 'jobledger.lastBackup.jobs';
const BACKUP_CONTACTS_KEY = 'jobledger.lastBackup.contacts';
const BACKUP_FILE_KEY = 'jobledger.lastBackup.file';
/* Issue #49: the exact moment of the last backup (ms), so a change made after it can be told apart from
   one made before it. A backup recorded before this key existed falls back to the end of its own day. */
const BACKUP_AT_KEY = 'jobledger.lastBackup.at';
const BACKUP_REMINDER_DAYS = 14;
/* Issue #49: the backup banner, once dismissed, stays hidden until this time (ms). */
const BACKUP_BANNER_HIDE_KEY = 'jobledger.backupBanner.hideUntil';
const BACKUP_BANNER_HIDE_DAYS = 7;
function lastBackupOn(): string | null {
  try { return localStorage.getItem(BACKUP_KEY); } catch { return null; }
}
/** Whole days since the stored backup date, or null when there is none or it is not a date we wrote. */
function backupDaysAgo(iso: string | null): number | null {
  const m = iso ? /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso) : null;
  if (!m) return null;
  const then = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])).getTime();
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  return Math.round((today - then) / 86400000);
}
interface BackupFacts { jobs: number; contacts: number; file: string }
/** The counts and file name recorded with the last backup, or null when none were kept (a backup
 *  made by a build before Issue #474) or the stored values do not make sense. */
function lastBackupFacts(): BackupFacts | null {
  try {
    const jobs = Number(localStorage.getItem(BACKUP_JOBS_KEY));
    const contacts = Number(localStorage.getItem(BACKUP_CONTACTS_KEY));
    const file = localStorage.getItem(BACKUP_FILE_KEY) || '';
    if (!file || !Number.isInteger(jobs) || jobs < 0 || !Number.isInteger(contacts) || contacts < 0) return null;
    return { jobs, contacts, file };
  } catch { return null; }
}
/** Issue #474: the one plain line the Data tab shows and Copy summary copies. It names the date,
 *  the job count, the people count and the file name — never a job, a person, the resume or a
 *  token — so it is safe to paste anywhere. Before the first backup it simply says so; a date
 *  stored before the counts were kept still shows, with no made-up numbers beside it. */
/** Issue #49: "today", "1 day ago" or "N days ago", or null when there is no date to count from. */
function backupAgeWords(days: number | null): string | null {
  if (days === null) return null;
  if (days <= 0) return 'today';
  return days === 1 ? '1 day ago' : `${days} days ago`;
}
function backupSummaryText(): string {
  const day = lastBackupOn();
  const ago = backupAgeWords(backupDaysAgo(day));
  if (!day || ago === null) return 'No backup yet';
  const facts = lastBackupFacts();
  return facts
    ? `Last backup: ${ago} (${isoDay(day)}) \u00b7 ${plural(facts.jobs, 'job')} \u00b7 ${plural(facts.contacts, 'person', 'people')} \u00b7 ${facts.file}`
    : `Last backup: ${ago} (${isoDay(day)})`;
}
function markBackup(file: string, jobs: number, contacts: number): void {
  try {
    localStorage.setItem(BACKUP_KEY, todayIso());
    localStorage.setItem(BACKUP_AT_KEY, String(Date.now()));
    localStorage.setItem(BACKUP_JOBS_KEY, String(jobs));
    localStorage.setItem(BACKUP_CONTACTS_KEY, String(contacts));
    localStorage.setItem(BACKUP_FILE_KEY, file);
  } catch { /* ignore */ }
}
function forgetBackup(): void {
  try {
    localStorage.removeItem(BACKUP_KEY);
    localStorage.removeItem(BACKUP_AT_KEY);
    localStorage.removeItem(BACKUP_JOBS_KEY);
    localStorage.removeItem(BACKUP_CONTACTS_KEY);
    localStorage.removeItem(BACKUP_FILE_KEY);
  } catch { /* ignore */ }
}
/** Issue #49: when the last backup was made, in ms. A backup from before the moment was kept counts from
 *  the end of its own day, so a change made that same day is never taken for one after the backup. */
function lastBackupAt(iso: string | null): number | null {
  try {
    const at = Number(localStorage.getItem(BACKUP_AT_KEY));
    if (Number.isFinite(at) && at > 0) return at;
  } catch { /* fall back to the day */ }
  const m = iso ? /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso) : null;
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + 1).getTime() : null;
}
/** Issue #49: whether the data changed after the last backup. A restore or a sync is a change too; it
 *  never moves the backup date itself, so the reminder stays honest about what is on disk. */
function changedSinceBackup(iso: string | null): boolean {
  const at = lastBackupAt(iso);
  return at !== null && lastChangedAt() > at;
}
/** Issue #49: "Last backup: N days ago" on the board and Pulse, once there is a backup and jobs to protect. */
function backupAgeLine(): string {
  const ago = MODE === 'demo' || S.jobs.length === 0 ? null : backupAgeWords(backupDaysAgo(lastBackupOn()));
  return ago ? `<p class="hint backup-age" style="margin:0 0 8px">Last backup: ${esc(ago)}</p>` : '';
}
/** Issue #49: the banner shows once the backup is 14 or more days old, the phone has a job, the data
 *  changed since that backup, and the person has not dismissed it in the last 7 days. */
function backupBannerDue(): boolean {
  if (MODE === 'demo' || S.needToken || S.jobs.length === 0) return false;
  const iso = lastBackupOn();
  const days = backupDaysAgo(iso);
  if (days === null || days < BACKUP_REMINDER_DAYS || !changedSinceBackup(iso)) return false;
  try { return Date.now() >= Number(localStorage.getItem(BACKUP_BANNER_HIDE_KEY) || 0); } catch { return true; }
}
/* Issue #49: a slim, non-blocking reminder above the view, placed like the update prompt. It never
   blocks a control, and "Dismiss" hides it for 7 days. The Data tab button uses the tab's own data-view. */
function renderBackupBanner(): void {
  let el = document.getElementById('backup-banner');
  if (!backupBannerDue()) { el?.remove(); return; }
  if (!el) {
    el = document.createElement('div');
    el.id = 'backup-banner';
    el.addEventListener('click', (ev) => {
      const t = (ev.target as HTMLElement).closest<HTMLElement>('[data-backup-hide]');
      if (!t) return;
      try { localStorage.setItem(BACKUP_BANNER_HIDE_KEY, String(Date.now() + BACKUP_BANNER_HIDE_DAYS * 86400000)); } catch { /* ignore */ }
      renderBackupBanner();
      focusView();
    });
    const wrap = document.querySelector('.wrap');
    const main = document.getElementById('view');
    if (wrap && main) wrap.insertBefore(el, main); else document.body.prepend(el);
  }
  const html = `<span>Your last backup was ${esc(backupAgeWords(backupDaysAgo(lastBackupOn())) ?? '')}, and your jobs have changed since. Download a backup to keep them safe.</span>`
    + `<span class="backup-actions"><button class="btn" type="button" data-view="data">Data tab</button>`
    + `<button class="update-dismiss" type="button" data-backup-hide aria-label="Hide this reminder for 7 days">×</button></span>`;
  el.className = 'banner backup-banner';
  el.setAttribute('role', 'status');
  if (el.innerHTML !== html) el.innerHTML = html;  // unchanged text is not re-set, so a live region does not re-announce it
}

async function guard<T>(fn: () => Promise<T>): Promise<T | undefined> {
  try {
    S.error = '';
    return await fn();
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) { S.needToken = true; render(); return undefined; }
    // Issue #1192: the job this view shows was deleted (here or on another device) before the request ran.
    if (e instanceof ApiError && e.status === 404 && S.sel !== null) { clearGoneJob(); render(); return undefined; }
    S.error = e instanceof Error ? e.message : String(e);
    toast(S.error);
    render();
    return undefined;
  }
}
/* Issue #1192: the job this view shows is gone. Drop the stale selection and its detail, go to the
   board and say so in one line. The caller renders. */
function clearGoneJob(): void {
  S.sel = null; S.detail = null; S.match = null; S.confirmDelete = false; S.form = null; S.moveMenu = null;
  if (S.view === 'job') S.view = 'board';
  S.error = '';
  toast('That job is gone.');
}
async function refresh(): Promise<void> {
  const q = S.query.trim();
  const [jobs, pulse, resume, hits] = await Promise.all([api.jobs(), api.pulse(), api.resume(), q ? api.search(q) : Promise.resolve(null)]);
  S.jobs = jobs; S.pulse = pulse;
  if (!S.resumeDraft) S.resume = resume.text;
  S.loaded = true;
  if (q === S.query.trim()) S.hits = hits ? new Set(hits.ids) : null;
  if (S.sel !== null) {
    if (!jobs.some((j) => j.id === S.sel)) clearGoneJob();
    else [S.detail, S.match] = await Promise.all([api.job(S.sel), api.match(S.sel)]);
  }
}
async function reload(): Promise<void> { await guard(refresh); render(); }
function setDetail(j: Job): void { S.detail = j; S.sel = j.id; }

/* ---------- views */
function renderTabs(): void {
  const t: [View, string][] = [['board', 'Board'], ['job', 'Job'], ['pulse', 'Pulse'], ['data', 'Data']];
  // Issue #144: the Pulse tab carries the engine's own due count (pulse.follow_ups_due), so a
  // follow-up due today or overdue is visible without opening the tab. No date rule is redone
  // here; 0 hides the badge and leaves the tab's name as plain "Pulse".
  const due = S.pulse?.follow_ups_due.length ?? 0;
  // Roving tabindex: only the active tab is in the Tab order; Left/Right/Home/End move between the others.
  tabsEl.innerHTML = t.map(([v, n]) => {
    const counted = v === 'pulse' && due > 0;
    const label = counted ? ` aria-label="Pulse, ${plural(due, 'follow-up')} due"` : '';
    const badge = counted ? ` <span class="tabcount" aria-hidden="true">${due}</span>` : '';
    return `<button class="tab" id="tab-${v}" role="tab" aria-controls="view" data-view="${v}" aria-selected="${S.view === v}" tabindex="${S.view === v ? 0 : -1}"${label}>${n}${badge}</button>`;
  }).join('');
  viewEl.setAttribute('aria-labelledby', `tab-${S.view}`);
}
/** Issue #140: which stage the phone board shows — the one the reader picked in the strip, else the
    first stage that holds a card (so the board never opens on an empty column), else Saved. */
function boardStageNow(): number {
  if (S.boardStage !== null) return S.boardStage;
  const i = STAGES.findIndex((_, n) => active().some((j) => j.stage === n));
  return i === -1 ? 0 : i;
}
function renderStrip(): void {
  // Req. 12 (U-2) + Issue #140: at phone widths the strip is the board's stage switch, and
  // aria-pressed marks the stage on screen (data-jump handled in the click/keydown listeners below).
  const cur = boardStageNow();
  // Issue #1029: the name carries the same count the tile shows ("Applied, 3 jobs").
  stripEl.innerHTML = STAGES.map((n, i) => {
    const count = active().filter((j) => j.stage === i).length;
    return `<div style="--c:${stColor(i)}" data-jump="${i}" role="button" tabindex="0" aria-pressed="${cur === i}" aria-label="${n}, ${plural(count, 'job')}"><span>${n}</span><b>${count}</b></div>`;
  }).join('');
}
// Req. 12 (U-2): scroll the board's stage column into view; a no-op when the board
// is not on screen or all columns already fit (wide layouts).
function jumpToColumn(i: number): void {
  document.querySelector(`[data-col="${i}"]`)?.scrollIntoView({ block: 'nearest', inline: 'start', behavior: 'smooth' });
}
/* Issue #140: at phone widths the board shows one stage at a time and the strip switches it.
   Selected in place rather than by re-rendering, so keyboard focus stays on the strip entry that
   was pressed. Above 560px every column shows and the same selection only scrolls it into view. */
function selectStage(i: number): void {
  S.boardStage = i;
  stripEl.querySelectorAll<HTMLElement>('[data-jump]').forEach((n) => {
    n.setAttribute('aria-pressed', String(Number(n.dataset.jump) === i));
  });
  viewEl.querySelectorAll<HTMLElement>('.board [data-col]').forEach((n) => {
    n.classList.toggle('sel', Number(n.dataset.col) === i);
  });
  jumpToColumn(i);
}
function card(j: Job, draggable: boolean): string {
  const tag = j.closed_reason ? `<span class="pill">${CLOSED_LABEL[j.closed_reason]}</span>`
    : j.reply_label ? `<span class="pill warn">${esc(j.reply_label)}</span>`
    : j.next_interview ? `<span class="pill good" title="Next interview">${esc(whenLocal(j.next_interview))}</span>`
    : j.follow_up_due ? '<span class="pill warn">Follow-up due</span>' : '';
  const body = `<button class="cardbody" data-open="${j.id}" aria-label="Open ${esc(j.company)}, ${esc(j.title)}"><span class="ch">${tile(j.company, j.id)}<span><b>${esc(j.company)}</b><small>${esc(j.title)}</small></span></span>
    <span class="row"><span class="mono mute">${j.closed_reason ? 'closed' : j.days_in_stage + 'd here'}</span>${tag}</span></button>`;
  // Req. 9: a per-card Move menu, so a stage change from the board costs two taps on touch devices
  // (open menu, pick stage) and is keyboard-reachable on desktop. Closed cards keep open-only.
  if (!draggable) return `<div class="card" data-open="${j.id}">${body}</div>`;
  const open = S.moveMenu === j.id;
  const menu = open ? `<div class="movemenu" role="menu" aria-label="Move ${esc(j.company)} to stage">${STAGES.map((n, i) =>
    `<button class="menui${i === j.stage ? ' cur' : ''}" role="menuitemradio" aria-checked="${i === j.stage}" data-move-to="${i}" data-open="${j.id}"><i style="--c:${stColor(i)}"></i>${n}</button>`).join('')}</div>` : '';
  // Issue #46 (A-6): the two most frequent board maintenance taps as in-card buttons. The contact
  // stamp is hidden unless the job has someone to stamp; the follow-up button always shows for an
  // open job and sets follow_up_on to today + 7. Both buttons stop the click from opening the job.
  const first = (j.contacts ?? [])[0];
  const acts = `<div class="cardacts">`
    + `<button class="cardact" data-card-fu="${j.id}" title="Set a follow-up for 7 days from today" aria-label="Set a follow-up for ${esc(j.company)} to 7 days from today">Follow up</button>`
    + (first ? `<button class="cardact" data-card-contacted="${j.id}" data-contact-id="${first.id}" title="Mark ${esc(first.name)} contacted today" aria-label="Mark ${esc(first.name)} at ${esc(j.company)} contacted today">Contacted</button>` : '')
    + `</div>`;
  return `<div class="card" draggable="true" data-open="${j.id}">${body}<button class="movebtn" data-move="${j.id}" aria-haspopup="menu" aria-expanded="${open}" title="Move to another stage" aria-label="Move ${esc(j.company)} to another stage">⇄</button>${menu}${acts}</div>`;
}
const shown = (j: Job) => S.hits === null || S.hits.has(j.id);
/** Issue #238: a column leads with the follow-ups due, most overdue first — the day each came due
    (its follow-up date, or the day its idle nudge fired), earliest first — then the rest in the
    board's own order. The sort is stable, so cards due the same day keep that order. */
function boardOrder(list: Job[]): Job[] {
  const key = (j: Job): string | null => (j.follow_up_due ? j.reminder_on ?? '' : null);
  return list.map((j, i) => ({ j, i })).sort((a, b) => {
    const ka = key(a.j), kb = key(b.j);
    if (ka !== null && kb !== null) { if (ka !== kb) return ka < kb ? -1 : 1; }
    else if (ka !== null) return -1;
    else if (kb !== null) return 1;
    return a.i - b.i;
  }).map((entry) => entry.j);
}
function boardResults(): string {
  const searching = S.hits !== null;
  const cur = boardStageNow();
  const cols = STAGES.map((n, i) => {
    const list = boardOrder(active().filter((j) => j.stage === i && shown(j)));
    // Issue #73: an empty column always says how a job gets into it. Saved opens the Add job form;
    // the later stages name the Move button on touch (no drag there) or the drag on a pointer.
    const empty = searching ? 'No matches.'
      : i === 0 ? '<button class="btn" data-add>Add job</button>'
      : TOUCH ? 'Move a job here from its Move button.' : 'Drop a job here.';
    // Issue #140: .sel marks the stage the phone board shows; above 560px every column shows.
    return `<section class="col${cur === i ? ' sel' : ''}" data-col="${i}" aria-label="${n}"><h3><span class="dot" style="--c:${stColor(i)}"></span>${n}<span class="mono mute">${list.length}</span></h3>${
      list.map((j) => card(j, true)).join('') || `<div class="empty">${empty}</div>`}</section>`;
  }).join('');
  const c = closed().filter(shown);
  const open = S.showClosed;
  const closedSec = c.length
    ? `<div class="sect"><button class="btn" data-toggle-closed aria-expanded="${open}">${open ? 'Hide' : 'Show'} closed (${c.length})</button>${open ? `<div class="closed-list">${c.map((j) => card(j, false)).join('')}</div>` : ''}</div>` : '';
  const count = searching
    ? `<p class="hint search-count" role="status">${S.hits!.size ? `${plural(S.hits!.size, 'job')} match \u201c${esc(S.query.trim())}\u201d${c.length ? ', including closed ones' : ''}.` : `Nothing matches \u201c${esc(S.query.trim())}\u201d.`} <button class="linkbtn" data-search-clear>Clear search</button></p>`
    : '';
  // Issue #140: a search stacks every stage at phone widths — a match can be in any column.
  return `${count}<div class="board${searching ? ' all' : ''}">${cols}</div>${closedSec}`;
}
/** Where a job's data is kept, in one line — true for the build the reader is in. */
function dataWhere(): string {
  return MODE === 'server' ? 'Saved in your own database. Nothing is sent anywhere.'
    : MODE === 'demo' ? 'Sample data, kept on this page only.'
    : 'Saved on this phone. Nothing is sent anywhere.';
}
/* Issue #73: first run explained in one place — what the board is for, the same Add job form as
   the toolbar's button (data-add), and where the data goes. Shown only when the board is empty. */
function firstRun(): string {
  return `<div class="empty firstrun" data-first-run><p>Nothing is on your board yet. Add the first job you are going after.</p>`
    + `<button class="btn pri" data-add>Add your first job</button>`
    + `<p class="firstrun-where">${dataWhere()}</p></div>`;
}
function board(): string {
  const search = S.jobs.length
    ? `<label class="search"><span class="sr">Search jobs</span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" fill="none" stroke="currentColor" stroke-width="2"/><path d="m20 20-4-4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg><input type="search" data-search placeholder="Search company, title, notes, people" value="${esc(S.query)}" autocomplete="off" enterkeyhint="search"></label>` : '';
  const proHint = BUILD === 'play' && !isPro() ? `<span class="hint mono pro-hint" role="status">Free tier: ${S.jobs.length}/${FREE_JOB_CAP} applications</span>` : '';
  // Issue #76: hide the how-to paragraph once the user has opened or moved a card at least once.
  const howTo = hintSeen() ? '' : `<p class="hint board-hint">${TOUCH ? 'Tap a stage above to switch to it, tap a card to open it, or use its Move button to change stage.' : 'Drag a card to another column to move it, or tap it to open.'}</p>`;
  return `<div class="row toolbar">${search}<button class="btn pri" data-add>Add job</button>${proHint}</div>${backupAgeLine()}${howTo}${S.form === 'add' ? jobForm(null) : ''}
    ${S.jobs.length === 0 && S.loaded ? firstRun() : ''}
    <div data-results>${boardResults()}</div>`;
}
function jobForm(j: Job | null): string {
  const v = (k: keyof Job) => esc(j ? (j[k] as string) ?? '' : '');
  const defaults = j ? null : addDefaults();
  return `<form class="panel" data-form="${j ? 'edit' : 'add'}" style="margin-bottom:14px"><h3>${j ? 'Edit job' : 'Add a job'}</h3>
    <div class="grid2">
      <label class="f">Company<input name="company" required maxlength="120" autocapitalize="words" autocomplete="off" enterkeyhint="next" value="${v('company')}"></label>
      <label class="f">Title<input name="title" required maxlength="160" autocapitalize="words" autocomplete="off" enterkeyhint="next" value="${v('title')}"></label>
      <label class="f">Location<input name="location" maxlength="120" autocapitalize="words" autocomplete="off" enterkeyhint="next" value="${v('location')}"></label>
      <label class="f">Pay<input name="pay" maxlength="80" inputmode="text" enterkeyhint="next" value="${v('pay')}"></label>
      <label class="f">Posting link<span class="inline"><input name="url" type="url" maxlength="500" placeholder="https://" value="${v('url')}">${MODE === 'server' ? '<button class="btn" type="button" data-fill-link>Fill from link</button>' : ''}</span></label>
      <label class="f">Posted on<input name="posted_on" type="date" value="${v('posted_on')}"></label>
      <label class="f">Where you found it<input name="source" maxlength="80" list="sources" enterkeyhint="done" placeholder="LinkedIn, referral…" value="${j ? v('source') : esc(defaults?.source ?? '')}"><datalist id="sources">${SOURCES.map((x) => `<option value="${esc(x)}">`).join('')}</datalist></label>
      ${j ? '' : `<label class="f">Starting stage<select name="stage">${STAGES.slice(0, 2).map((n, i) => `<option value="${i}"${i === defaults?.stage ? ' selected' : ''}>${n}</option>`).join('')}</select></label>`}
    </div>
    <label class="f">Posting text or notes about the role<textarea name="description" maxlength="60000" spellcheck="false">${v('description')}</textarea></label>
    ${MODE === 'server' ? '' : `<div class="btns" style="margin-top:-6px"><button class="btn" type="button" data-paste-posting>Paste from clipboard</button></div><p class="hint" style="margin:0 0 10px">On the phone app, paste the posting text — matching runs on it.</p>`}
    ${S.error ? `<p class="err" role="alert">${esc(S.error)}</p>` : ''}
    <div class="btns"><button class="btn pri" type="submit">${j ? 'Save changes' : 'Add job'}</button><button class="btn" type="button" data-cancel-form>Cancel</button></div></form>`;
}
function contactsPanel(j: Job): string {
  const today = todayIso();
  const list = (j.contacts ?? []).map((c) => {
    // Issue #596: the row says how long ago in words — 'Contacted today', 'Contacted 2 days ago',
    // then the day itself ('Last contacted 12 Oct', naming its year outside this one, as Issue #331
    // does on the timeline). The exact day is on the title and folded into the row's accessible
    // name, so a screen reader gets it too. A day still ahead (it should not exist after #542)
    // reads as that day, never a negative count; a blank day shows nothing about contact.
    const age = contactedAgo(c.last_contacted_on, today);
    const when = age ? ` · <span class="contact-when" title="${esc(age.exact)}" data-contact-when style="font-size:13px">${esc(age.text)} <span class="sr">(${esc(age.exact)})</span></span>` : '';
    return `<div class="fu" data-contact-row="${c.id}" tabindex="-1"><span><b>${esc(c.name)}</b>${c.role ? ` <span class="mute">· ${esc(c.role)}</span>` : ''}<br><small class="mute">${c.email ? `<a class="job-link" href="mailto:${esc(c.email)}">${esc(c.email)}</a>` : 'no email'}${when}</small></span>
    <span class="btns"><button class="btn" data-contacted="${c.id}">Contacted today</button><button class="btn danger" data-del-contact="${c.id}" aria-label="Remove ${esc(c.name)}">Remove</button></span></div>`;
  }).join('');
  return `<section class="panel"><h3>People</h3>${list || '<div class="empty">Add the recruiter or hiring manager so you can find them later.</div>'}
    ${S.duplicateContact ? `<p class="err contact-duplicate" role="alert">Already added: ${esc(S.duplicateContact.name)} <button class="btn" type="button" data-contact-open="${S.duplicateContact.id}">Open</button></p>` : ''}
    <form data-contact-form class="grid2"><label class="f">Name<input name="name" required maxlength="120" autocapitalize="words" autocomplete="off" enterkeyhint="next"></label><label class="f">Role<input name="role" maxlength="120" placeholder="Recruiter" autocapitalize="words" autocomplete="off" enterkeyhint="next"></label>
      <label class="f">Email<input name="email" type="email" maxlength="200" inputmode="email" autocapitalize="none" autocomplete="off" spellcheck="false" enterkeyhint="done"></label><label class="f">Last contacted<input name="last_contacted_on" type="date"></label>
      <div class="btns" style="grid-column:1/-1"><button class="btn pri" type="submit">Add person</button></div></form></section>`;
}
/** The Length steps the interview form offers. Issue #467: the form also carries a stored value that
 *  is not one of these, so a 75-minute interview made by an import or the API keeps its 75 instead
 *  of silently becoming the nearest step when it is edited. */
const INTERVIEW_LENGTHS = [30, 45, 60, 90, 120];
/** Issue #467: one form serves Add and Edit, so an interview that moved is changed rather than
 *  removed and retyped — the timeline event and the .ics UID stay put. With an interview it holds
 *  that interview's own values and saves through PATCH /interviews/:id; without one it is the Add
 *  form, unchanged, with the next weekday at 10:00 and 45 minutes. */
function interviewForm(iv: Interview | null): string {
  const minutes = iv ? iv.minutes : 45;
  const steps = INTERVIEW_LENGTHS.includes(minutes) ? INTERVIEW_LENGTHS : [...INTERVIEW_LENGTHS, minutes].sort((a, b) => a - b);
  return `<form data-interview-form${iv ? ` data-interview-edit="${iv.id}"` : ''} class="grid2"><label class="f">Date and time<input name="starts_at" type="datetime-local" required value="${esc(iv ? iv.starts_at.slice(0, 16) : nextInterviewAt())}"></label>
      <label class="f">Length<select name="minutes">${steps.map((m) => `<option value="${m}"${m === minutes ? ' selected' : ''}>${m} min</option>`).join('')}</select></label>
      <label class="f">What<input name="label" maxlength="120" placeholder="Phone screen with Dana" value="${esc(iv ? iv.label : '')}"></label>
      <label class="f">Where<input name="place" maxlength="300" placeholder="Video link or address" value="${esc(iv ? iv.place : '')}"></label>
      <div class="btns" style="grid-column:1/-1"><button class="btn pri" type="submit">${iv ? 'Save' : 'Add interview'}</button>${iv ? '<button class="btn" type="button" data-cancel-interview>Cancel</button>' : ''}</div></form>`;
}
function interviewsPanel(j: Job): string {
  const today = todayIso();
  const editing = S.editInterview !== null && (j.interviews ?? []).some((iv) => iv.id === S.editInterview);
  const list = (j.interviews ?? []).map((iv) => {
    if (editing && iv.id === S.editInterview) return `<div class="fu" data-interview-row="${iv.id}">${interviewForm(iv)}</div>`;
    const place = iv.place ? (safeUrl(iv.place) ? `<a class="job-link" href="${esc(iv.place)}" target="_blank" rel="noopener noreferrer">Join link</a>` : esc(iv.place)) : '';
    const cal = !iv.past && calLink(iv.calendar_link) ? `<a class="btn" href="${esc(calLink(iv.calendar_link))}" target="_blank" rel="noopener noreferrer">Add to Google Calendar</a>` : '';
    const nudge = iv.past && !j.closed_reason && (!j.follow_up_on || j.follow_up_on <= today)
      ? '<button class="btn" data-follow-up-tomorrow>Set follow-up for tomorrow</button>' : '';
    // Issue #467: a moved interview is the most common change, so it gets its own button instead
    // of Remove-and-retype, which would drop the timeline event and reset the calendar UID.
    return `<div class="fu${iv.past ? ' past' : ''}"><span><b>${esc(iv.label || 'Interview')}</b><br><small class="mute">${esc(whenLocal(iv.starts_at))} · ${iv.minutes} min${place ? ' · ' + place : ''}${iv.past ? ' · done' : ''}</small></span>
      <span class="btns">${nudge}${cal}<button class="btn" data-edit-interview="${iv.id}" aria-label="Edit ${esc(iv.label || 'interview')}">Edit</button><button class="btn danger" data-del-interview="${iv.id}" aria-label="Remove ${esc(iv.label || 'interview')}">Remove</button></span></div>`;
  }).join('');
  return `<section class="panel"><h3>Interviews</h3>${list || '<div class="empty">No interviews scheduled yet.</div>'}
    ${editing ? '' : interviewForm(null)}
    <span class="mute" style="font-size:12.5px">While an interview is coming up, this job is not flagged for a follow-up. The Data tab's calendar file includes interviews, with an alert an hour before.</span></section>`;
}
function prepPanel(j: Job): string {
  const items = (j.prep ?? []).map((p) => `<div class="fu"><label class="prep-row" style="display:flex;gap:10px;align-items:center;min-width:0"><input type="checkbox" data-prep="${p.id}" ${p.done ? 'checked' : ''}><span style="${p.done ? 'text-decoration:line-through;color:var(--mute)' : ''}">${esc(p.text)}</span></label><button class="btn danger" data-del-prep="${p.id}" aria-label="Remove item">Remove</button></div>`).join('');
  const done = (j.prep ?? []).filter((p) => p.done).length;
  return `<section class="panel"><h3>Interview prep${j.prep?.length ? ` <span class="mono mute">${done}/${j.prep.length}</span>` : ''}</h3>${items || '<div class="empty">No checklist yet.</div>'}
    <form data-prep-form class="btns" style="flex-wrap:nowrap"><label class="f" style="flex:1"><span class="sr">New checklist item</span><input name="text" maxlength="200" placeholder="Add an item" required></label><button class="btn" type="submit">Add</button></form>
    <div class="btns"><button class="btn" data-prep-defaults>Add a standard checklist</button></div></section>`;
}
function draftText(j: Job): { subject: string; body: string; to: string } {
  const first = ((j.contacts ?? []).find((x) => x.email) ?? (j.contacts ?? [])[0])?.name.split(/\s+/)[0];
  const opener = j.stage === 1 ? `I applied for the ${j.title} role about ${plural(j.days_in_stage, 'day')} ago and wanted to check on the status.`
    : j.stage === 2 ? `Thank you for the conversation about the ${j.title} role. I wanted to check on next steps.`
    : j.stage === 3 ? `Thank you for the time you spent interviewing me for the ${j.title} role. I wanted to check on where things stand.`
    : `I wanted to check in about the ${j.title} role.`;
  return {
    to: (j.contacts ?? []).find((x) => x.email)?.email ?? '',
    subject: j.stage === 3 ? `Thank you: ${j.title} interview` : `Following up on ${j.title} at ${j.company}`,
    body: `Hi ${first || 'there'},\n\n${opener} I remain very interested and I am happy to share anything else that would help.\n\nThank you,\n[Your name]`,
  };
}
function draftPanel(j: Job): string {
  if (!S.draft) return '<div class="btns"><button class="btn" data-draft>Draft follow-up email</button></div>';
  const d = draftText(j);
  const mail = `mailto:${encodeURIComponent(d.to).replace('%40', '@')}?subject=${encodeURIComponent(d.subject)}&body=${encodeURIComponent(d.body)}`;
  return `<div class="sug"><label class="f">Subject<input data-draft-subject value="${esc(d.subject)}"></label><label class="f">Message<textarea data-draft-body rows="8" spellcheck="false">${esc(d.body)}</textarea></label>
    <div class="btns"><button class="btn pri" data-copy-draft>Copy to clipboard</button><a class="btn job-link" href="${esc(mail)}">Open in email app</a><button class="btn" data-draft-close>Close</button></div>
    <span class="mute" style="font-size:12.5px">A plain template. Edit it, then copy it or open it in your email app. Nothing is sent from here.</span></div>`;
}
function reminderPanel(j: Job): string {
  if (!j.reminder_on) return '';
  const when = `${isoDay(j.reminder_on)}, 9:00 AM`;
  const link = calLink(j.calendar_link);
  return `<div class="remind"><span class="mute" style="font-size:13px">Get reminded even when JobLedger is closed: put ${j.reminder_is_nudge ? 'the nudge day' : 'this date'} (<b>${esc(when)}</b>) in your calendar. If the date changes, add it again.</span>
    <div class="btns">${link ? `<a class="btn" href="${esc(link)}" target="_blank" rel="noopener noreferrer" data-gcal>Add to Google Calendar</a>` : ''}<button class="btn" data-ics>Download .ics</button></div></div>`;
}
/* Issue #294: a close event stored before the copy changed still carries the raw key in its text
   ("No response. Marked as ghosted."). The timeline maps those words as it draws, so an old job
   reads exactly like a new one — nothing is rewritten, and the key stays in the stored event. */
const LEGACY_EVENT_TEXT: Record<string, string> = { 'No response. Marked as ghosted.': 'No response.' };
const eventText = (text: string): string => LEGACY_EVENT_TEXT[text] ?? text;
/* Issue #366 (SPEC W3): the job view opens on the one thing to do next, so what needs attention
   reads in two seconds. In order: the next upcoming interview, then the follow-up date — worded
   "Follow up now" once that day is here or past — and nothing at all for a job with neither, so
   the line is hidden rather than shown empty. Closed jobs are off the board and get no line. The
   words carry the meaning (plain text and the shared date formatters), never colour alone. */
function nextLine(j: Job): string {
  if (j.closed_reason) return '';
  let what: string;
  if (j.next_interview) what = `Interview ${esc(whenLocal(j.next_interview))}`;
  else if (j.follow_up_on) what = j.follow_up_on <= todayIso() ? 'Follow up now' : `Follow up ${esc(isoDay(j.follow_up_on))}`;
  else return '';
  return `<p class="next" data-next><span class="mono mute">Next</span> <b>${what}</b></p>`;
}
function jobView(): string {
  const j = S.detail;
  if (!j) return `<div class="empty">Pick a job from the board to see its details.</div>`;
  const url = safeUrl(j.url);
  const reopenBar = j.closed_reason
    ? `<div class="banner"><span>${CLOSED_LABEL[j.closed_reason]}. This job is off your board.</span><button class="btn" data-reopen>Reopen</button></div>` : '';
  // Item #1163: the row is a named group, so a screen reader announces what the three buttons do
  // ("Close as, group") rather than meeting bare 'Rejected', 'Withdrawn', 'Ghosted'. The id is
  // per job, so it stays unique on the page.
  const closeBtns = j.closed_reason ? '' : `<div class="btns" role="group" aria-labelledby="close-as-${j.id}"><span class="mute close-label" id="close-as-${j.id}">Close as:</span>${['rejected', 'withdrawn', 'ghosted'].map((r) => `<button class="btn" data-close="${r}">${CLOSED_LABEL[r]}</button>`).join('')}</div>`;
  const del = S.confirmDelete
    ? `<div class="confirm" role="alert"><span>Delete this job and its whole history? This cannot be undone.</span><button class="btn danger" data-delete-yes>Delete</button><button class="btn" data-delete-no>Keep it</button></div>`
    : `<button class="btn danger" data-delete>Delete job</button>`;
  // Issue #331: an event from an earlier year names its year, so a timeline that spans New Year
  // reads unambiguously; the full date is on the element's title either way.
  const events = (j.events ?? []).map((e) => `<li><span class="mono mute" title="${esc(fullDate(e.at))}">${shortDate(e.at)}</span><span class="pt"></span><span>${esc(eventText(e.text))}${e.kind === 'note' ? ' <span class="mono mute kind">note</span>' : ''}</span></li>`).join('');
  // Issue #71: one tap advances the job a stage from the job view too (SPEC W1/Req. 9).
  // Offers have nowhere left to go and closed jobs are off the board, so it is omitted for both.
  const advance = !j.closed_reason && j.stage < STAGES.length - 1
    ? `<div class="btns"><button class="btn pri advance" data-advance>Move to ${STAGES[j.stage + 1]}</button></div>` : '';
  return `<button class="back" data-go="board">&larr; Back to board</button>
  ${nextLine(j)}
  ${S.form === 'edit' ? jobForm(j) : ''}
  <section class="hero">
    <div class="hero-top"><div class="ch" style="gap:14px">${tile(j.company, j.id)}<span><span class="mono mute">${esc(j.company)}</span><h2>${esc(j.title)}</h2></span></div>
      <div class="chips">${j.location ? `<span class="chip">${esc(j.location)}</span>` : ''}${j.pay ? `<span class="chip">${esc(j.pay)}</span>` : ''}${j.posted_on ? `<span class="chip">Posted ${esc(isoDay(j.posted_on))}</span>` : ''}${j.source ? `<span class="chip">via ${esc(j.source)}</span>` : ''}${j.follow_up_due ? '<span class="pill warn">Follow-up due</span>' : ''}</div></div>
    ${reopenBar}
    <div class="track" role="group" aria-label="Stage">${STAGES.map((n, i) => `<button class="step ${i < j.stage ? 'done' : ''}" style="--c:${stColor(i)}" data-stage="${i}" aria-pressed="${j.stage === i}"><i></i>${n}</button>`).join('')}</div>
    ${advance}
    <div class="btns"><button class="btn" data-edit>Edit details</button>${url ? `<a class="btn job-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Open posting</a>` : ''}</div>
  </section>
  ${matchPanel()}
  <div class="bench">
    <section class="panel"><h3>Follow-up</h3>
      <p class="hint" style="margin:0">${j.closed_reason ? 'Closed jobs are never flagged.' : j.stage === 4 ? (j.follow_up_on ? 'Your reply date. It is flagged once that day arrives.' : 'Offers are not flagged unless you set a reply date.') : j.follow_up_on ? 'You set a date. It is flagged once that day arrives.' : `Without a date, applied-to-interview jobs are flagged after ${S.pulse?.stale_days ?? 10} idle days. You have been quiet for ${plural(j.idle_days, 'day')}.`}</p>
      <div class="btns"><label class="f" style="flex:1;min-width:150px"><span class="sr">Follow-up date</span><input type="date" data-fu value="${esc(j.follow_up_on ?? '')}" ${j.closed_reason ? 'disabled' : ''}></label>${j.follow_up_on ? '<button class="btn" data-fu-clear>Clear date</button>' : ''}</div>
      ${reminderPanel(j)}
      ${draftPanel(j)}
      ${closeBtns}
      ${j.description ? `<h3>Posting</h3><div class="desc">${esc(j.description)}</div>` : ''}
      ${del}
    </section>
    <section class="panel"><h3>History and notes</h3>
      <form data-note-form class="btns" style="flex-wrap:nowrap;align-items:flex-end"><label class="f" style="flex:1"><span class="sr">New note</span><textarea name="text" rows="2" maxlength="2000" spellcheck="false" placeholder="Add a note: who you spoke to, what comes next"></textarea></label><button class="btn pri" type="submit">Add note</button></form>
      <ul class="tl">${events}</ul>
    </section>
  </div>
  <div class="bench" style="margin-top:14px">${interviewsPanel(j)}${prepPanel(j)}</div>
  <div class="bench" style="margin-top:14px">${contactsPanel(j)}</div>`;
}
const MATCH_BADGE: Record<string, [string, string]> = { match: ['good', 'Match'], partial: ['warn', 'Partial'], gap: ['bad', 'Gap'] };
function ring(score: number): string {
  const r = 34, c = 2 * Math.PI * r, col = score >= 70 ? 'var(--good)' : score >= 40 ? 'var(--accent)' : 'var(--warn)';
  return `<svg class="ring" viewBox="0 0 84 84" role="img" aria-label="${score} percent covered"><circle cx="42" cy="42" r="${r}" fill="none" stroke="var(--line)" stroke-width="8"/><circle cx="42" cy="42" r="${r}" fill="none" stroke="${col}" stroke-width="8" stroke-linecap="round" stroke-dasharray="${(c * score) / 100} ${c}" transform="rotate(-90 42 42)"/><text x="42" y="49" text-anchor="middle">${score}</text></svg>`;
}
function suggestUi(req: string): string {
  const rw = S.rewrites[req];
  const key = `data-suggest="${esc(req)}"`;
  if (rw === 'busy') return '<span class="why mute">Asking for a suggestion…</span>';
  if (!rw) return `<span class="why"><button class="btn" ${key}>Suggest wording</button></span>`;
  if (!rw.ok) return `<span class="why"><span class="pill warn">Suggestion blocked</span> ${esc(rw.reason)} <button class="btn" ${key}>Try again</button></span>`;
  if (rw.unchanged) return `<span class="why"><span class="pill good">Already reads well</span> No change suggested for this line.</span>`;
  return `<div class="why sug"><div class="src"><span class="mono">Your line</span><br>${esc(rw.source)}</div>
    <div class="new"><span class="mono mute">Suggested, changes highlighted</span><br>${(rw.parts ?? []).map(([t, c]) => (c ? `<mark>${esc(t)}</mark>` : esc(t))).join('')}</div>
    <div class="btns"><button class="btn pri" data-copy-suggestion="${esc(req)}">Copy suggestion</button><button class="btn" ${key}>Another</button></div>
    <span class="mute" style="font-size:12.5px">Check it says only what is true before you use it.</span></div>`;
}
function matchPanel(): string {
  const m = S.match;
  const shield = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/></svg>';
  const aiHint = getAiKey() || BUILD === 'play' ? '' : ' Optional: add your own Anthropic API key on the Data tab to get wording suggestions.';
  const note = `<div class="guard">${shield}<span>Matching compares words only. It shows lines copied from your own resume as evidence and never writes or adds anything, so it cannot invent experience. A "Match" means shared wording, not a promise you qualify.${aiHint}</span></div>`;
  let inner: string;
  if (!m || !m.has_posting) inner = '<div class="empty">Paste the posting text with <b>Edit details</b> to see how it lines up with your resume.</div>';
  else if (m.note) inner = `<div class="empty">${esc(m.note)}</div>`;
  else if (!m.has_resume) inner = '<div class="empty">Add your resume first. <button class="btn" data-view="data">Open Data</button></div>';
  else if (!m.requirements.length) inner = '<div class="empty">No requirement lines were found in that posting. Bulleted requirements work best.</div>';
  else {
    inner = `<div class="score">${ring(m.score ?? 0)}<div><b>${m.counts.match} of ${m.requirements.length} requirements covered</b><div class="mute" style="font-size:13px">${plural(m.counts.gap, 'gap')} to be ready to talk about</div></div></div>
      <div>${m.requirements.map((r) => {
        const [tone, label] = MATCH_BADGE[r.status];
        const ev = r.evidence ? `<span class="why"><span class="mono">Your resume</span><br>${r.evidence.parts.map(([t, hit]) => (hit ? `<mark>${esc(t)}</mark>` : esc(t))).join('')}${r.status === 'partial' && r.missing.length ? `<br><span class="mute">Not seen in that line: ${esc(r.missing.slice(0, 5).join(', '))}</span>` : ''}</span>`
          : '<span class="why">Not on your resume. If it comes up, say so plainly.</span>';
        return `<div class="req"><span class="pill ${tone}">${label}</span><b>${esc(r.requirement)}</b>${ev}${r.evidence && getAiKey() ? suggestUi(r.requirement) : ''}</div>`;
      }).join('')}</div>`;
  }
  return `<section class="panel" style="margin-bottom:14px"><h3>How the posting matches your resume</h3>${inner}${note}</section>`;
}
const shortDay = (iso: string): string => { const [y, m, d] = iso.split('-').map(Number); return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: 'numeric', day: 'numeric' }); };
function pulseView(): string {
  const p = S.pulse;
  if (!p) return '';
  const max = Math.max(...p.reached, 1);
  const closedTotal = p.closed.rejected + p.closed.withdrawn + p.closed.ghosted;
  const due = p.follow_ups_due.map((d) => `<div class="fu"><span><b>${esc(d.company)}</b><br><small class="mute">${esc(d.title)} · ${esc(d.stage_name)} · ${d.reply_label ? esc(d.reply_label) : d.follow_up_on ? 'follow-up ' + esc(isoDay(d.follow_up_on)) : plural(d.idle_days, 'day') + ' quiet'}</small></span><button class="btn" data-open="${d.id}">Open</button></div>`).join('');
  const soon = p.upcoming_interviews.map((u) => `<div class="fu"><span><b>${esc(whenLocal(u.starts_at))}</b><br><small class="mute">${esc(u.label || 'Interview')} · ${esc(u.company)} · ${esc(u.title)}${u.prep_total ? ` · Prep ${u.prep_done} of ${u.prep_total}` : ''}</small></span><span class="btns">${calLink(u.calendar_link) ? `<a class="btn" href="${esc(calLink(u.calendar_link))}" target="_blank" rel="noopener noreferrer">Add to calendar</a>` : ''}<button class="btn" data-open="${u.job_id}">Open</button></span></div>`).join('');
  const wmax = Math.max(...p.weekly_applied.map((w) => w.applied), 1);
  const weeklyHistory = p.weekly_applied.slice(-2);
  const weeklySummary = p.weekly_applied.some((w) => w.applied > 0)
    ? `<p class="hint" style="margin:0 0 8px">${plural(weeklyHistory[weeklyHistory.length - 1]?.applied ?? 0, 'application')} this week, ${weeklyHistory[weeklyHistory.length - 2]?.applied ?? 0} last week.</p>`
    : '';
  const weeks = p.weekly_applied.map((w, i) => `<div class="wk" title="Week of ${esc(isoDay(w.week_of))}: ${plural(w.applied, 'application')}"><b>${w.applied || ''}</b><span style="height:calc((100% - 40px) * ${(w.applied / wmax).toFixed(3)})"></span><small>${i === p.weekly_applied.length - 1 ? 'Now' : esc(shortDay(w.week_of))}</small></div>`).join('');
  // Issue #346: the chart is one role=img, so its label has to name every week and its number —
  // the sighted tooltip (each bar's title) is never announced. The span runs from the first week
  // in the history to the current one, and each pair reads "week of Oct 12, 2026, 2". A week with
  // 0 applications is still named, so the whole history is spoken instead of eight bare numbers.
  const weekNames = p.weekly_applied.map((w) => `week of ${isoDay(w.week_of)}, ${w.applied}`);
  const weekLabel = weekNames.length
    ? `Applications per week, ${isoDay(p.weekly_applied[0].week_of)} to ${isoDay(p.weekly_applied[p.weekly_applied.length - 1].week_of)}: ${weekNames.join('; ')}`
    : 'Applications per week';
  const src = p.by_source.map((r) => `<tr><td>${esc(r.source)}</td><td class="num">${r.applied}</td><td class="num">${r.heard_back}</td><td class="num">${Math.round((r.heard_back / r.applied) * 100)}%</td></tr>`).join('');
  return `${backupAgeLine()}<div class="tiles">
    <div class="tile"><div class="mono mute">Active</div><div class="v">${p.active}</div><small>${plural(p.in_flight, 'application')} in flight</small></div>
    <div class="tile"><div class="mono mute">Heard back</div><div class="v">${p.response_rate_pct === null ? '–' : p.response_rate_pct + '%'}</div><small>${p.heard_back} of ${plural(p.applied_total, 'application')}</small></div>
    <div class="tile"><div class="mono mute">Days to a reply</div><div class="v">${p.median_days_to_reply ?? '–'}</div><small>median, applied to first answer</small></div>
    <div class="tile"><div class="mono mute">Follow-ups due</div><div class="v">${p.follow_ups_due.length}</div><small>waiting ${p.stale_days}+ days or past your date</small></div></div>
  <div class="two">
    <section class="panel"><h3>Coming up</h3>${soon || '<div class="empty">No interviews in the next two weeks.</div>'}</section>
    <section class="panel"><h3>Follow-ups due</h3>${due || '<div class="empty">Nothing is waiting. Nice.</div>'}</section>
    <section class="panel"><h3>Applications per week</h3>${weeklySummary}<div class="weeks" role="img" aria-label="${esc(weekLabel)}">${weeks}</div></section>
    <section class="panel"><h3>How far applications get</h3><div class="mono mute">Jobs that ever reached this stage</div>
      ${STAGES.map((n, i) => `<div class="bar"><span>${n}</span><span class="trk"><i style="--c:${stColor(i)};width:${(p.reached[i] / max) * 100}%"></i></span><b>${p.reached[i]}</b></div>`).join('')}
      <p class="hint" style="margin:0">${closedTotal ? `Closed: ${p.closed.rejected} rejected, ${p.closed.ghosted} no response, ${p.closed.withdrawn} withdrawn.` : 'Nothing closed yet.'}</p>
    </section>
    <section class="panel"><h3>Where your applications came from</h3>${src ? `<table class="srct"><thead><tr><th>Source</th><th class="num">Applied</th><th class="num">Heard back</th><th class="num">Rate</th></tr></thead><tbody>${src}</tbody></table>
      <p class="hint" style="margin:0">"Heard back" means it reached a screen or later, or was rejected. Set the source with Edit details.</p>` : '<div class="empty">Apply to a few jobs to see this.</div>'}</section>
  </div>`;
}
function wherePanel(): string {
  const here = esc(location.origin);
  const body = REMOTE
    ? `<p class="hint" style="margin:0">Using your JobLedger server at <b>${esc(REMOTE)}</b>. Fill from link works here. The jobs saved on this phone are still on the phone, untouched.</p>
      <div class="btns"><button class="btn" data-use-phone>Keep data on this phone instead</button></div>`
    : `<p class="hint" style="margin:0">Saved on this phone. If you run the JobLedger server on a computer or in the cloud, you can use it from here instead, which adds Fill from link. Start the server with <code>JL_TOKEN</code> set to a password and <code>JL_ORIGINS=${here}</code>, over https.</p>
      <label class="f">Server address<input name="server" type="url" placeholder="https://your-computer.tail1234.ts.net" autocomplete="off" inputmode="url"></label>
      <div class="btns"><button class="btn pri" type="submit">Use this server</button></div>`;
  return `<form class="panel" data-where-form style="grid-column:1/-1"><h3>Where your data is kept</h3>${body}
    ${S.error && S.whereError ? `<p class="err" role="alert">${esc(S.error)}</p>` : ''}
    <span class="mute" style="font-size:12.5px">Switching does not copy jobs. To move them, download a backup on one side and restore it on the other.</span></form>`;
}
type GSyncState = { on: boolean; email: string; last: number; busy: boolean; tap: boolean; choose: boolean; msg: string };
type GSync = { state: GSyncState; link(): Promise<void>; now(tap?: boolean): Promise<void>; off(): void; choose(h: string): Promise<void> };
const gsync = (): GSync | undefined => (window as unknown as { __JL_SYNC__?: GSync }).__JL_SYNC__;
/** Optional Google Drive sync (phone app with data on the device). Hidden in the Play build until Drive sync returns (Req. 6). */
function syncPanel(): string {
  const G = gsync();
  if (!G || MODE !== 'phone' || BUILD === 'play') return '';
  const s = G.state, when = s.last ? new Date(s.last).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : 'not yet';
  const body = !s.on
    ? `<p class="hint" style="margin:0">Optional. Keep JobLedger the same on your phone and computer: sign in with a Google account and JobLedger keeps a copy in a private app folder in your Google Drive. The app works fully without it.</p>
      <div class="btns"><button class="btn pri" data-gs-on ${s.busy ? 'disabled' : ''}>Turn on sync</button></div>`
    : s.choose
      ? `<p class="hint" style="margin:0">This device and your Google Drive both have jobs. What should sync do?</p>
      <div class="btns"><button class="btn pri" data-gs-ch="combine">Combine both</button><button class="btn" data-gs-ch="drive">Use the Drive copy</button><button class="btn" data-gs-ch="device">Replace the Drive copy</button></div>
      <p class="hint" style="margin:0">Combine keeps every job; where both changed the same job, the newer change wins.</p>`
      : `<p class="hint" style="margin:0">Syncing${s.email ? ' as <b>' + esc(s.email) + '</b>' : ''}. Last synced ${esc(when)}.${s.tap ? ' Tap Sync now to sync again (Google access lasts about an hour).' : ' Changes sync on their own.'}</p>
      <div class="btns"><button class="btn pri" data-gs-now ${s.busy ? 'disabled' : ''}>${s.busy ? 'Syncing…' : 'Sync now'}</button><button class="btn" data-gs-off>Turn off on this device</button></div>`;
  return `<section class="panel" style="grid-column:1/-1"><h3>Sync with Google Drive</h3>${body}${s.msg ? `<p class="hint" role="status" style="margin:0">${esc(s.msg)}</p>` : ''}</section>`;
}
/* Issue #184: the import hint has to name every column the CSV importer reads, in plain words, or
   someone preparing a spreadsheet by hand cannot discover them (source and description were read
   but never named). The words sit beside the header names here so the two cannot drift apart one
   way; tests/test_ui.py holds this list to the columns the importer itself reads
   (jobledger/service.py, src/engine/local.ts) the other way. */
const IMPORT_COLUMNS: { header: string; plain: string; required?: boolean }[] = [
  { header: 'company', plain: 'company', required: true },
  { header: 'title', plain: 'title', required: true },
  { header: 'location', plain: 'location' },
  { header: 'pay', plain: 'pay' },
  { header: 'url', plain: 'posting link' },
  { header: 'posted_on', plain: 'posted date' },
  { header: 'applied_on', plain: 'date applied' },
  { header: 'source', plain: 'where you found it' },
  { header: 'description', plain: 'posting text' },
  { header: 'stage', plain: 'current stage' },
  { header: 'status', plain: 'status' },
  { header: 'follow_up_on', plain: 'follow-up date' },
];
function importHint(): string {
  const words = (required: boolean) => IMPORT_COLUMNS.filter((c) => !!c.required === required).map((c) => c.plain);
  const optional = words(false);
  return `<p class="hint" style="margin:0" data-import-hint>A CSV with ${words(true).join(' and ')} columns. `
    + `Optional columns: ${optional.slice(0, -1).join(', ')} and ${optional[optional.length - 1]}. Your own export works too.</p>`;
}
function dataView(): string {
  const theme = (() => { try { return localStorage.getItem('jobledger.theme') || 'system'; } catch { return 'system'; } })();
  const pr = S.pendingRestore;
  // Issue #172: a restore of the user's own backup is never blocked. On the Play build, when that
  // backup already holds more jobs than the free tier allows, the confirm step says so first: every
  // job in it is kept, and only adding new jobs afterwards needs Pro.
  const restoreGate = pr ? restoreGateMessage(BUILD, isPro(), pr.jobs.length) : null;
  // Issue #212: when the user last made a backup, and a calm nudge when it is missing or stale. Any
  // job on the board is worth protecting; with no jobs there is nothing to nag about. The demo
  // stores nothing and its sample data cannot be backed up, so it shows neither line.
  const trackBackup = MODE !== 'demo';
  const lastBackup = trackBackup ? lastBackupOn() : null;
  const backupAge = backupDaysAgo(lastBackup);
  // Issue #474: what that backup held, so Copy summary has facts to offer. The button only appears
  // when a real backup was recorded — counts and file name included — so before the first one (or
  // when the stored date is not one we wrote) it stays hidden and the line reads "No backup yet".
  const backupFacts = trackBackup && backupAge !== null ? lastBackupFacts() : null;
  const backupWhen = !trackBackup ? ''
    : backupAge !== null ? `<p class="hint backup-when" data-backup-facts>${esc(backupSummaryText())}</p>`
    : '<p class="hint backup-none" data-backup-facts>No backup yet</p>';
  const backupNudge = trackBackup && S.jobs.length > 0 && (backupAge === null || backupAge >= BACKUP_REMINDER_DAYS)
    ? '<p class="hint backup-remind">Download a backup to keep your job search safe if this phone is lost or its data is cleared.</p>' : '';
  return `<div class="two">${syncPanel()}${BUILD === 'phone' ? wherePanel() : ''}
    <section class="panel"><h3>Your data</h3>
      <p class="hint" style="margin:0">${MODE === 'server' ? (REMOTE ? `Everything lives on your JobLedger server at ${esc(REMOTE)}.` : 'Everything lives in a SQLite file on the machine running the server. Nothing is sent anywhere.')
        : MODE === 'phone' ? 'Everything is saved on this device, in this browser. Nothing is sent anywhere. Download a backup now and then: it is your copy if the phone is lost or the browser data is cleared, and the JobLedger server on a computer can restore it too.'
        : MODE === 'play' ? 'Everything is saved in the app on this device. Nothing is sent anywhere. Download a backup now and then: it is your copy if the phone is lost or the app data is cleared.'
        : 'This is a preview with sample data. Changes stay on this page until you reload, and nothing is saved.'}</p>
      ${backupWhen}${backupNudge}
      ${MODE === 'phone' || MODE === 'play' ? `<p class="hint keep-hint">${dataKept() ? 'Your data is protected from automatic clean-up.' : 'Your browser may clear this data if the phone runs low on space. Export a backup now and then.'}</p>` : ''}
      <div class="btns"><button class="btn" data-export-csv>Export CSV</button><button class="btn" data-backup>Download backup (JSON)</button>${backupFacts ? '<button class="btn" data-copy-backup>Copy summary</button>' : ''}</div>
      <h3>Follow-up reminders</h3>
      <p class="hint" style="margin:0">One calendar file with a 9:00 AM event and alert for every open job's follow-up (your date, or the day its idle nudge fires). Import it into your calendar app on the web, Outlook or Apple Calendar so reminders reach you while JobLedger is closed. Importing again updates events in calendars that support it.</p>
      <div class="btns"><button class="btn" data-ics-all>Download all follow-ups (.ics)</button></div>
      <h3>Import from a spreadsheet</h3>
      ${importHint()}
      <label class="f"><span class="sr">CSV file</span><input type="file" accept=".csv,text/csv" data-import-file></label>
      ${S.importError ? `<p class="err" role="alert" data-import-error>${esc(S.importError)}</p>` : ''}
      <h3>Restore from a backup</h3>
      <p class="hint" style="margin:0">Restoring replaces all current jobs and history with the file's contents. Any file name works — JobLedger names its own backups by date and job count, but a renamed copy restores the same.</p>
      <label class="f"><span class="sr">Backup file</span><input type="file" accept="application/json,.json" data-restore-file></label>
      ${pr ? `<div class="confirm" role="alert"><span data-restore-summary>${esc(restoreSummary(pr, S.jobs.length))}${gsync()?.state.on ? ' <b>Sync is on:</b> the restored file replaces the data on this device only. The next sync reconciles with your Drive copy — newer changes from your other devices win over the restored file, and jobs deleted there stay deleted. Restoring never pushes the backup over newer synced changes.' : ''}${restoreGate ? ' ' + esc(restoreGate) : ''}</span><button class="btn danger" data-restore-yes>Replace my data</button><button class="btn" data-restore-no>Cancel</button></div>` : ''}
      ${S.error ? `<p class="err" role="alert">${esc(S.error)}</p>` : ''}
      ${MODE === 'phone' || MODE === 'play' ? `<h3>Erase everything on this phone</h3>
      <p class="hint" style="margin:0">Removes every job, its history, people, checklists, interviews, your resume and the last-backup date from this ${MODE === 'play' ? 'app' : 'browser'}. It cannot be undone.</p>
      ${S.confirmErase ? `<div class="confirm" role="alert"><span>Erase everything on this phone? This removes ${plural(S.jobs.length, 'job')} and everything saved with them.</span><button class="btn" data-backup>Download a backup first</button><button class="btn danger" data-erase-yes>Erase</button><button class="btn" data-erase-no>Cancel</button></div>`
        : '<div class="btns"><button class="btn danger" data-erase>Erase everything on this phone</button></div>'}` : ''}
    </section>
    <form class="panel" data-resume-form><h3>Your resume</h3>
      <p class="hint" style="margin:0">Paste your resume, one accomplishment per line (bullets are fine). It is stored only in your database and is used for matching on each job.</p>
      <label class="f"><span class="sr">Resume text</span><textarea name="text" rows="9" maxlength="60000" spellcheck="false">${esc(S.resume)}</textarea></label>
      <div class="btns"><button class="btn pri" type="submit">Save resume</button>${S.resumeDraft ? '<span class="hint" data-resume-unsaved>Not saved yet</span>' : ''}</div></form>
    ${BUILD === 'play' ? '' : `<form class="panel" data-key-form><h3>Wording suggestions (optional)</h3>
      <p class="hint" style="margin:0">Off by default and free. If you add your own Anthropic API key, a button appears under each matched requirement that asks Claude to reword that one resume line. Each suggestion costs a fraction of a cent on your own account. The key is kept in this browser and sent only with those requests.</p>
      <label class="f">API key<input name="key" type="password" autocomplete="off" placeholder="${getAiKey() ? 'A key is saved in this browser' : 'sk-ant-…'}"></label>
      <div class="btns"><button class="btn pri" type="submit">Save key</button>${getAiKey() ? '<button class="btn" type="button" data-key-remove>Remove key</button>' : ''}</div></form>`}
    <section class="panel"><h3>Appearance</h3>
      <label class="f">Theme<select data-theme>${['system', 'light', 'dark'].map((t) => `<option value="${t}"${t === theme ? ' selected' : ''}>${t[0].toUpperCase() + t.slice(1)}</option>`).join('')}</select></label>
      ${getToken() ? '<div class="btns"><button class="btn" data-signout>Forget access token</button></div>' : ''}
      ${BUILD === 'play' ? '' : `<h3>Install on your phone</h3>
      <p class="hint" style="margin:0">${MODE === 'phone' ? 'In Chrome on Android, open the menu (three dots) and tap Install app. JobLedger then gets its own icon and works offline, with your data kept on the phone.'
        : MODE === 'demo' ? 'The phone app is this same interface, saving your real data on the phone. Open the JobLedger app link from the README in Chrome on Android, then tap Install app in the menu.'
        : 'When this page is opened over HTTPS, Chrome on Android offers Install app, which gives JobLedger its own icon. The easy way: install Tailscale on your computer and phone, then start JobLedger with <code>python -m jobledger --tailscale</code>. It prints a private https address only your own devices can open.'}</p>`}
    </section></div>`;
}
function gate(): string {
  return `<form class="panel gate" data-token-form><h3>Access token needed</h3><p class="hint" style="margin:0">This server is protected. Enter the token that was set as JL_TOKEN.</p>
    <label class="f">Token<input name="token" type="password" autocomplete="current-password" required></label>
    ${getToken() ? '<p class="err" role="alert">That token was not accepted.</p>' : ''}
    <div class="btns"><button class="btn pri" type="submit">Continue</button></div></form>`;
}
/* render() replaces #view, which drops keyboard and TalkBack focus to <body>. An action that changes
   the view or closes a form sets focusNext; the next render() runs it once and then clears it, so
   later re-renders (saves, refreshes, search) never pull focus back. */
let focusNext: (() => void) | null = null;
const focusView = (): void => { focusNext = () => viewEl.focus(); };
const focusSelector = (sel: string): void => { focusNext = () => document.querySelector<HTMLElement>(sel)?.focus(); };
/* Issue #413: closing the Add job or Edit details form (Cancel or Escape) hands focus back to the button that opened it. */
function closeForm(): void {
  focusSelector(S.form === 'edit' ? '[data-edit]' : '[data-add]');
  S.form = null; S.error = '';
}
function openForm(form: 'add' | 'edit'): void {
  S.form = form;
  history.pushState({ jobledgerForm: form }, '');
}
function closeFormFromBack(): void {
  if (S.form === null) return;
  closeForm();
  render();
}
/* Issue #413: a form is dirty once any field differs from the value it was rendered with (defaultValue / defaultSelected). */
function formIsDirty(f: HTMLFormElement): boolean {
  return [...f.elements].some((el) => {
    if (el instanceof HTMLSelectElement) return [...el.options].some((o) => o.selected !== o.defaultSelected);
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) return el.value !== el.defaultValue;
    return false;
  });
}
function render(): void {
  renderTabs();
  const refocus = focusNext;
  focusNext = null;
  if (S.needToken) { stripEl.innerHTML = ''; viewEl.innerHTML = gate(); }
  else {
    renderStrip();
    viewEl.innerHTML = S.view === 'board' ? board() : S.view === 'job' ? jobView() : S.view === 'pulse' ? pulseView() : dataView();
  }
  renderBackupBanner();
  refocus?.();
}

/* ---------- actions */
/* Issue #512: the browser picks a theme-color meta by the OS setting, not by the in-app theme,
   so a manual choice has to rewrite both metas' live content to the surface that theme paints.
   The value is read from the --bg token in src/style.css, so no colour is repeated here; the
   template ships the two defaults, one per OS setting, and 'System' hands each meta its own back. */
function themeSurface(theme: 'light' | 'dark'): string {
  const root = document.documentElement;
  const was = root.getAttribute('data-theme');
  root.setAttribute('data-theme', theme);
  const bg = getComputedStyle(root).getPropertyValue('--bg').trim();
  if (was === null) root.removeAttribute('data-theme'); else root.setAttribute('data-theme', was);
  return bg;
}
function syncThemeColor(choice: string): void {
  document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]').forEach((m) => {
    const media = m.getAttribute('media') || '';
    m.content = themeSurface(choice === 'light' || choice === 'dark' ? choice : media.includes('dark') ? 'dark' : 'light');
  });
}
function applyTheme(t: string): void {
  if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t);
  else document.documentElement.removeAttribute('data-theme');
  syncThemeColor(t);
}
async function open(id: number): Promise<void> {
  focusView();
  S.sel = id; S.confirmDelete = false; S.form = null; S.view = 'job'; S.rewrites = {}; S.draft = false; S.moveMenu = null; S.editInterview = null;
  const j = await guard(() => api.job(id));
  if (j) { setDetail(j); S.match = (await guard(() => api.match(id))) ?? null; }
  render();
}
async function moveTo(id: number, stage: number): Promise<void> {
  markHintSeen(); // Issue #76: a move from the board also retires the how-to hint
  const j = await guard(() => api.move(id, stage));
  if (j) { setDetail(j); toast(`Moved to ${STAGES[stage]}.`); haptic('tick'); } // H-3: a stage move is a light tick
  await reload();
}
/* Issue #19: render() replaces the board DOM, so a focused Move button or menu
   item is detached and focus would fall to <body>. Restore it explicitly:
   opening a menu (role="menu") moves focus to its first item — the ARIA menu
   pattern — and closing it (toggle, selection, or Escape) returns focus to
   that same card's Move button, which keeps aria-expanded coherent. */
function focusMoveButton(id: number): void {
  document.querySelector<HTMLElement>(`[data-move="${id}"]`)?.focus();
}
function focusFirstMoveItem(id: number): void {
  document.querySelector<HTMLElement>(`.movemenu [data-move-to][data-open="${id}"]`)?.focus();
}
function formData(f: HTMLFormElement): Record<string, unknown> {
  const o: Record<string, unknown> = {};
  new FormData(f).forEach((v, k) => { o[k] = k === 'stage' ? Number(v) : String(v); });
  return o;
}

document.addEventListener('click', async (ev) => {
  const t = (ev.target as HTMLElement).closest<HTMLElement>('[data-view],[data-open],[data-go],[data-add],[data-cancel-form],[data-cancel-interview],[data-edit-interview],[data-toggle-closed],[data-stage],[data-advance],[data-close],[data-reopen],[data-edit],[data-delete],[data-delete-yes],[data-delete-no],[data-fu-clear],[data-follow-up-tomorrow],[data-export-csv],[data-backup],[data-copy-backup],[data-restore-yes],[data-restore-no],[data-erase],[data-erase-yes],[data-erase-no],[data-signout],[data-contacted],[data-del-contact],[data-del-prep],[data-prep-defaults],[data-draft],[data-draft-close],[data-copy-draft],[data-suggest],[data-copy-suggestion],[data-key-remove],[data-search-clear],[data-ics],[data-ics-all],[data-fill-link],[data-paste-posting],[data-del-interview],[data-use-phone],[data-gs-on],[data-gs-now],[data-gs-off],[data-gs-ch],[data-move],[data-move-to],[data-jump],[data-update-dismiss],[data-card-fu],[data-card-contacted],[data-contact-open]');
  if (!t) return;
  const d = t.dataset;
  if (d.contactOpen !== undefined) {
    const id = Number(d.contactOpen);
    S.duplicateContact = null;
    render();
    const row = document.querySelector<HTMLElement>(`[data-contact-row="${id}"]`);
    row?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    row?.focus({ preventScroll: true });
    return;
  }
  if (d.followUpTomorrow !== undefined && S.sel !== null) {
    const when = plusDaysIso(1);
    const j = await guard(() => api.update(S.sel!, { follow_up_on: when }));
    if (j) { setDetail(j); toast('Follow-up date set.'); haptic('confirm'); }
    await reload(); return;
  }
  if (d.updateDismiss !== undefined) { // Issue #26: snooze this version; a newer one re-prompts
    if (pendingUpdate) snoozeVersion(pendingUpdate.version);
    pendingUpdate = null; renderUpdateBanner(); return;
  }
  if (d.jump !== undefined) { selectStage(Number(d.jump)); return; }
  if (d.move !== undefined) { // Req. 9: toggle the per-card Move menu (board)
    const id = Number(d.move);
    const opening = S.moveMenu !== id;
    S.moveMenu = opening ? id : null;
    render();
    if (opening) focusFirstMoveItem(id); else focusMoveButton(id);
    return;
  }
  if (d.moveTo !== undefined && d.open !== undefined) { // Req. 9: stage picked from the Move menu
    const id = Number(d.open), stage = Number(d.moveTo);
    S.moveMenu = null;
    const cur = S.jobs.find((j) => j.id === id);
    if (cur && cur.stage !== stage) await moveTo(id, stage); else render();
    focusMoveButton(id);
    return;
  }
  if (d.editInterview !== undefined) { // Issue #467: open the Add form in place, holding this interview
    S.editInterview = Number(d.editInterview);
    // render() rebuilds the panel, so put focus in the form it just drew rather than on <body>.
    focusSelector(`[data-interview-edit="${S.editInterview}"] input[name=starts_at]`);
    render();
    return;
  }
  if (d.cancelInterview !== undefined) { // Issue #467: Cancel keeps the interview as it was
    const id = S.editInterview;
    S.editInterview = null;
    if (id !== null) focusSelector(`[data-edit-interview="${id}"]`);
    render();
    return;
  }
  if (d.cardFu !== undefined) { // Issue #46 (A-6): board shortcut — follow_up_on = today + 7
    const id = Number(d.cardFu);
    const when = plusDaysIso(7);
    const j = await guard(() => api.update(id, { follow_up_on: when }));
    if (j) { toast(`Follow-up set for ${isoDay(when)}.`); haptic('tick'); } // H-3: the "+1 week follow-up" is a stepper
    await reload(); return;
  }
  if (d.cardContacted !== undefined) { // Issue #46 (A-6): board shortcut — stamp the first contact
    const id = Number(d.cardContacted), cid = Number(d.contactId);
    const j = await guard(() => api.updateContact(id, cid, { last_contacted_on: todayIso() }));
    if (j) {
      const c = (j.contacts ?? []).find((x) => x.id === cid);
      toast(c ? `Marked ${c.name} contacted today.` : 'Marked contacted today.');
      haptic('confirm'); // H-2: "Contacted today"
    }
    await reload(); return;
  }
  if (d.gsOn !== undefined) { void gsync()?.link(); return; }
  if (d.gsNow !== undefined) { void gsync()?.now(true); return; }
  if (d.gsOff !== undefined) { gsync()?.off(); return; }
  if (d.gsCh) { void gsync()?.choose(d.gsCh); return; }
  if (d.view) {
    if (S.form !== null) history.back();
    focusView();
    S.view = d.view as View; S.form = null; S.error = ''; S.whereError = false; S.editInterview = null;
    if (S.view === 'job' && !S.detail && S.jobs.length) { await open((active()[0] ?? S.jobs[0]).id); return; }
    if (S.view === 'pulse') await guard(refresh);
  } else if (d.open) { markHintSeen(); await open(Number(d.open)); return; }
  else if (d.go) { if (S.form !== null) history.back(); focusView(); S.view = d.go as View; S.form = null; S.editInterview = null; }
  else if (d.add !== undefined) {
    if (S.form === 'add') { closeForm(); history.back(); }
    else { focusView(); openForm('add'); S.error = ''; }
  }
  else if (d.edit !== undefined && S.sel !== null) {
    if (S.form === 'edit') { closeForm(); history.back(); }
    else { focusView(); openForm('edit'); S.error = ''; }
  }
  else if (d.cancelForm !== undefined) { closeForm(); history.back(); }
  else if (d.toggleClosed !== undefined) S.showClosed = !S.showClosed;
  else if (d.searchClear !== undefined) { S.query = ''; S.hits = null; render(); document.querySelector<HTMLInputElement>('[data-search]')?.focus(); return; }
  else if (d.stage !== undefined && S.sel !== null) { await moveTo(S.sel, Number(d.stage)); return; }
  else if (d.advance !== undefined && S.sel !== null && S.detail) { // Issue #71: one tap advances from the job view
    if (!S.detail.closed_reason && S.detail.stage < STAGES.length - 1) await moveTo(S.sel, S.detail.stage + 1);
    return;
  }
  else if (d.close && S.sel !== null) { const j = await guard(() => api.close(S.sel!, d.close!)); if (j) { setDetail(j); toast('Moved off your board.'); haptic('confirm'); } await reload(); return; } // H-2: closing a job
  else if (d.reopen !== undefined && S.sel !== null) { const j = await guard(() => api.reopen(S.sel!)); if (j) { setDetail(j); toast('Back on your board.'); } await reload(); return; }
  else if (d.edit !== undefined) { S.form = 'edit'; S.error = ''; }
  else if (d.delete !== undefined) S.confirmDelete = true;
  else if (d.deleteNo !== undefined) S.confirmDelete = false;
  else if (d.deleteYes !== undefined && S.sel !== null) {
    await guard(() => api.remove(S.sel!));
    S.sel = null; S.detail = null; S.confirmDelete = false; S.view = 'board'; toast('Job deleted.'); haptic('confirm'); // H-2: the delete confirm
    await reload(); return;
  } else if (d.fuClear !== undefined && S.sel !== null) { const j = await guard(() => api.update(S.sel!, { follow_up_on: null })); if (j) setDetail(j); await reload(); return; }
  else if (d.contacted && S.sel !== null) {
    const j = await guard(() => api.updateContact(S.sel!, Number(d.contacted), { last_contacted_on: todayIso() }));
    if (j) { setDetail(j); toast('Marked contacted today.'); haptic('confirm'); } // H-2: "Contacted today"
    await reload(); return;
  }
  else if (d.delContact && S.sel !== null) { const j = await guard(() => api.delContact(S.sel!, Number(d.delContact))); if (j) setDetail(j); await reload(); return; }
  else if (d.delPrep && S.sel !== null) { const j = await guard(() => api.delPrep(S.sel!, Number(d.delPrep))); if (j) setDetail(j); render(); return; }
  else if (d.prepDefaults !== undefined && S.sel !== null) { const j = await guard(() => api.defaultPrep(S.sel!)); if (j) setDetail(j); render(); return; }
  else if (d.draft !== undefined) S.draft = true;
  else if (d.draftClose !== undefined) S.draft = false;
  else if (d.copyDraft !== undefined) {
    const text = `${(document.querySelector('[data-draft-subject]') as HTMLInputElement).value}\n\n${(document.querySelector('[data-draft-body]') as HTMLTextAreaElement).value}`;
    try { await navigator.clipboard.writeText(text); toast('Copied.'); } catch { (document.querySelector('[data-draft-body]') as HTMLTextAreaElement).select(); toast('Press Ctrl+C to copy the selected text.'); }
    return;
  }
  else if (d.suggest && S.sel !== null) {
    const req = d.suggest, id = S.sel;
    S.rewrites[req] = 'busy'; render();
    const r = await guard(() => api.rewrite(id, req));
    if (r) S.rewrites[req] = r; else delete S.rewrites[req];
    render(); return;
  }
  else if (d.copySuggestion) {
    const r = S.rewrites[d.copySuggestion];
    if (r && r !== 'busy' && r.suggestion) { try { await navigator.clipboard.writeText(r.suggestion); toast('Copied.'); } catch { toast('Could not copy. Select the text and copy it.'); } }
    return;
  }
  else if (d.keyRemove !== undefined) { setAiKey(''); S.rewrites = {}; toast('Key removed.'); }
  else if (d.exportCsv !== undefined) { if (await guard(async () => { await api.download('/api/export.csv', downloadName('export', todayIso(), S.jobs.length)); return true; })) toast('Spreadsheet downloaded.'); return; }
  else if (d.usePhone !== undefined) { (window as unknown as { __JL_CONNECT__?: { useThisPhone: () => void } }).__JL_CONNECT__?.useThisPhone(); location.reload(); return; }
  else if (d.delInterview && S.sel !== null) { const j = await guard(() => api.delInterview(S.sel!, Number(d.delInterview))); if (j) { setDetail(j); toast('Interview removed.'); await reload(); } return; }
  else if (d.fillLink !== undefined) { await fillFromLink(t as HTMLButtonElement); return; }
  else if (d.pastePosting !== undefined) {
    const ta = t.closest('form')?.querySelector('textarea[name=description]') as HTMLTextAreaElement | null;
    if (ta) {
      try { ta.value = (await navigator.clipboard.readText()).slice(0, 60000); toast('Pasted.'); }
      catch { toast('Clipboard is blocked — tap the field and paste manually.'); }
    }
    return;
  }
  else if (d.ics !== undefined && S.sel !== null) { if (await guard(async () => { await api.download(`/api/jobs/${S.sel}/calendar.ics?tz=${encodeURIComponent(userTimeZone())}`, calendarName(S.sel, todayIso())); return true; })) toast('Calendar file downloaded.'); return; }
  else if (d.icsAll !== undefined) {
    if (!S.jobs.some((j) => !j.closed_reason && j.reminder_on)) { toast('No open jobs have a follow-up yet.'); return; }
    if (await guard(async () => { await api.download(`/api/calendar.ics?tz=${encodeURIComponent(userTimeZone())}`, calendarName(null, todayIso())); return true; })) toast('Calendar file downloaded.'); return;
  }
  else if (d.backup !== undefined) {
    // Issue #212: a successful download records today as the last backup, so the Data tab can show
    // when it was made and stop nudging until it goes stale. The demo build stores nothing.
    // Issue #474: the same record keeps the job count, the people count and the file name, so the
    // person can match a file to this phone later. Nothing here leaves the device.
    const name = downloadName('backup', todayIso(), S.jobs.length);
    if (await guard(async () => { await api.download('/api/backup', name); return true; })) {
      if (MODE !== 'demo') {
        markBackup(name, S.jobs.length, S.jobs.reduce((n, j) => n + (j.contacts ?? []).length, 0));
        render();
      }
      toast('Backup downloaded.');
    }
    return;
  }
  else if (d.copyBackup !== undefined) {
    // Issue #474: one plain line with the last backup's facts. A blocked clipboard selects the line
    // on screen instead, so it can still be copied by hand.
    const line = backupSummaryText();
    try { await navigator.clipboard.writeText(line); toast('Summary copied.'); }
    catch {
      const el = document.querySelector<HTMLElement>('[data-backup-facts]');
      if (el) {
        const range = document.createRange();
        range.selectNodeContents(el);
        const sel = window.getSelection();
        sel?.removeAllRanges();
        sel?.addRange(range);
      }
      toast('Press Ctrl+C to copy the selected text.');
    }
    return;
  }
  else if (d.restoreNo !== undefined) S.pendingRestore = null;
  else if (d.erase !== undefined) { S.confirmErase = true; focusSelector('[data-erase-no]'); } // Cancel is the default focus
  else if (d.eraseNo !== undefined) S.confirmErase = false;
  else if (d.eraseYes !== undefined && S.confirmErase) {
    haptic('confirm'); // H-2: the erase confirm, once, when pressed
    const r = await guard(() => api.erase());
    S.confirmErase = false;
    if (!r) return; // guard() re-rendered with S.error inside the panel
    forgetBackup(); S.view = 'board'; S.sel = null; S.detail = null; S.pendingRestore = null; S.form = null;
    toast('Everything on this phone is erased.');
    await reload(); return;
  }
  else if (d.restoreYes !== undefined && S.pendingRestore) {
    const r = await guard(() => api.restore(S.pendingRestore));
    // A failed restore keeps the confirm up (guard() re-rendered with S.error inside the panel),
    // so the user can fix the file without picking it again. Only a real success clears the state.
    if (!r) return;
    S.pendingRestore = null; S.sel = null; S.detail = null;
    toast(`Restored ${plural(r.jobs, 'job')}.`);
    haptic('confirm'); // H-2: the final confirm of a restore
    await reload(); return;
  } else if (d.signout !== undefined) { setToken(''); S.needToken = true; }
  render();
});

document.addEventListener('submit', async (ev) => {
  const f = ev.target as HTMLFormElement;
  ev.preventDefault();
  if (f.matches('[data-token-form]')) {
    setToken(String(new FormData(f).get('token') || ''));
    S.needToken = false;
    await reload();
    return;
  }
  if (f.matches('[data-contact-form]') && S.sel !== null) {
    const j = await guard(() => api.addContact(S.sel!, formData(f)));
    if (j) {
      setDetail(j);
      const duplicate = (j as Job & { duplicate_contact?: { id: number; name: string } }).duplicate_contact;
      if (duplicate) { S.duplicateContact = duplicate; render(); return; }
      S.duplicateContact = null; toast('Person added.');
    } else return;
    await reload(); return;
  }
  if (f.matches('[data-interview-form]') && S.sel !== null) {
    const fd = new FormData(f);
    const d = { starts_at: String(fd.get('starts_at') || ''), minutes: Number(fd.get('minutes') || 60), label: String(fd.get('label') || ''), place: String(fd.get('place') || '') };
    // Issue #467: the same form edits an existing interview through PATCH /interviews/:id, so a
    // moved interview keeps its timeline event and its calendar UID instead of being re-added.
    const editing = f.dataset.interviewEdit ? Number(f.dataset.interviewEdit) : null;
    const j = await guard(() => (editing === null ? api.addInterview(S.sel!, d) : api.updateInterview(S.sel!, editing, d)));
    if (!j) return; // guard() re-rendered with the error in the panel; the form stays open
    setDetail(j);
    if (editing === null) { toast('Interview added.'); haptic('confirm'); } // H-2: add interview
    else { S.editInterview = null; toast('Interview updated.'); haptic('confirm'); focusSelector(`[data-edit-interview="${editing}"]`); }
    await reload(); return;
  }
  if (f.matches('[data-prep-form]') && S.sel !== null) {
    const j = await guard(() => api.addPrep(S.sel!, String(new FormData(f).get('text') || '')));
    if (j) { setDetail(j); haptic('confirm'); } // H-2: add prep item
    render(); return;
  }
  if (f.matches('[data-where-form]')) {
    const c = (window as unknown as { __JL_CONNECT__?: { connectServer: (u: string) => Promise<void> } }).__JL_CONNECT__;
    const btn = f.querySelector<HTMLButtonElement>('button[type=submit]');
    if (!c || !btn) return;
    btn.disabled = true; btn.textContent = 'Checking…';
    try {
      await c.connectServer(String(new FormData(f).get('server') || ''));
      location.reload();
    } catch (e) {
      S.error = e instanceof Error ? e.message : String(e); S.whereError = true; render();
    }
    return;
  }
  if (f.matches('[data-key-form]')) {
    const k = String(new FormData(f).get('key') || '').trim();
    if (!k.startsWith('sk-ant-')) { S.error = 'That does not look like an Anthropic API key (it starts with sk-ant-).'; render(); return; }
    setAiKey(k); S.error = ''; toast('Key saved in this browser.'); render(); return;
  }
  if (f.matches('[data-resume-form]')) {
    const text = String(new FormData(f).get('text') || '');
    const r = await guard(() => api.saveResume(text));
    if (r) { S.resume = r.text; S.resumeDraft = false; toast('Resume saved.'); }
    await reload();
    return;
  }
  if (f.matches('[data-note-form]') && S.sel !== null) {
    const text = String(new FormData(f).get('text') || '');
    const j = await guard(() => api.note(S.sel!, text));
    if (j) { setDetail(j); toast('Note added.'); }
    await reload();
    return;
  }
  if (f.dataset.form === 'add') {
    const data = formData(f);
    const j = await guard(() => api.add(data));
    if (j) saveAddDefaults(data);
    // Issue #140: the phone board shows one stage, so it follows the new job into its stage.
    if (j) { S.form = null; S.boardStage = j.stage; toast('Job added.'); haptic('confirm'); await open(j.id); await guard(refresh); render(); } else render(); // H-2: saving a job
  } else if (f.dataset.form === 'edit' && S.sel !== null) {
    const j = await guard(() => api.update(S.sel!, formData(f)));
    if (j) { setDetail(j); S.form = null; toast('Saved.'); haptic('confirm'); focusSelector('[data-edit]'); await reload(); } else render(); // H-2: saving a job
  }
});

document.addEventListener('change', async (ev) => {
  const t = ev.target as HTMLInputElement;
  if (t.matches('[data-fu]') && S.sel !== null) {
    const j = await guard(() => api.update(S.sel!, { follow_up_on: t.value || null }));
    if (j) { setDetail(j); toast(t.value ? 'Follow-up date set.' : 'Follow-up date cleared.'); if (t.value) haptic('confirm'); } // H-2: a follow-up is set
    await reload();
  } else if (t.matches('[data-theme]')) {
    try { localStorage.setItem('jobledger.theme', t.value); } catch { /* ignore */ }
    applyTheme(t.value);
  } else if (t.matches('[data-prep]') && S.sel !== null) {
    const j = await guard(() => api.setPrep(S.sel!, Number(t.dataset.prep), t.checked));
    if (j) setDetail(j);
    render();
  } else if (t.matches('[data-import-file]') && t.files?.[0]) {
    const text = await t.files[0].text();
    S.importError = '';
    const r = await guard(() => api.importCsv(text));
    // Issue #139: a rejected import says which row and which column to fix, and that line stays
    // on screen next to the file picker — the toast alone is gone before a reader with a 40-row
    // sheet has found the cell it names.
    if (r) {
      // Issue #170: a row already in the list is skipped, and the toast says how many were, so a
      // second import of the same file reads as "nothing new" instead of a fresh import.
      const skipped = r.skipped ? `, skipped ${r.skipped} already in your list` : '';
      toast(`Imported ${plural(r.imported, 'job')}${skipped}.`);
      await reload();
    } else { S.importError = S.error; S.error = ''; render(); }
  } else if (t.matches('[data-restore-file]') && t.files?.[0]) {
    // Issue #110: hold the File before clearing the input. Browsers do not fire change on a file
    // input whose value has not changed, so re-picking the same backup used to do nothing. Clear
    // it once the file has been read; the confirm step (pendingRestore) then survives a failed
    // restore below, so the user can press Replace again with the same file still in hand.
    const file = t.files[0];
    const text = await file.text(); // read first, so resetting the input cannot break the read
    t.value = '';
    focusView();
    try {
      const data = JSON.parse(text);
      if (!data || data.app !== 'jobledger' || !Array.isArray(data.jobs)) throw new Error('That file is not a JobLedger backup.');
      S.pendingRestore = data; S.error = '';
    } catch (e) { S.pendingRestore = null; S.error = e instanceof Error && e.message.startsWith('That') ? e.message : 'That file could not be read as a backup.'; }
    // Issue #488: the confirm reads which backup this is before anything is replaced, so Cancel —
    // the safe answer — takes the focus. A file that could not be read leaves focus in the view
    // with the error in place, as before.
    if (S.pendingRestore) focusSelector('[data-restore-no]');
    render();
  }
});

/* fill the add/edit form from a posting link; fields the user already typed are kept */
const FILL_LABEL: Record<string, string> = { company: 'company', title: 'title', location: 'location', pay: 'pay', posted_on: 'posted date', description: 'posting text' };
async function fillFromLink(btn: HTMLButtonElement): Promise<void> {
  const f = btn.closest('form') as HTMLFormElement;
  const url = (f.elements.namedItem('url') as HTMLInputElement).value.trim();
  if (!url) { toast('Paste the posting link first.'); (f.elements.namedItem('url') as HTMLInputElement).focus(); return; }
  btn.disabled = true; const label = btn.textContent; btn.textContent = 'Reading…';
  try {
    const r = await api.posting(url);
    const filled: string[] = [], kept: string[] = [];
    for (const [k, v] of Object.entries(r.fields)) {
      const el = f.elements.namedItem(k) as HTMLInputElement | HTMLTextAreaElement | null;
      if (!el || k === 'url' || !v) continue;
      if (el.value.trim()) { if (el.value.trim() !== v) kept.push(FILL_LABEL[k] ?? k); continue; }
      el.value = v; filled.push(FILL_LABEL[k] ?? k);
    }
    S.error = '';
    toast(filled.length ? `Filled ${filled.join(', ')}${kept.length ? `; kept what you typed for ${kept.join(', ')}` : ''}.${r.source === 'page' ? ' This page had no job data, so check the details.' : ''}`
      : 'Nothing new to fill: those fields already have text.');
  } catch (e) {
    toast(e instanceof Error ? e.message : String(e));
  } finally { btn.disabled = false; btn.textContent = label; }
}

/* search: only the results are redrawn, so the box keeps focus and cursor while typing */
let searchTimer: number | undefined;
let searchSeq = 0;
function showResults(): void {
  const el = document.querySelector<HTMLElement>('[data-results]');
  if (el) el.innerHTML = boardResults(); else render();
}
async function runSearch(): Promise<void> {
  const q = S.query.trim();
  const seq = ++searchSeq;
  if (!q) { S.hits = null; showResults(); return; }
  const r = await guard(() => api.search(q));
  if (seq !== searchSeq || !r) return; // a newer search has started, or it failed (guard showed why)
  S.hits = new Set(r.ids);
  if (closed().some((j) => S.hits!.has(j.id))) S.showClosed = true;
  showResults();
}
document.addEventListener('input', (ev) => {
  const t = ev.target as HTMLInputElement;
  if (t.matches('[data-resume-form] textarea')) {
    S.resume = t.value;
    S.resumeDraft = true;
    // Add the note in place: render() rebuilds the whole page and would drop focus from the textarea.
    if (!document.querySelector('[data-resume-unsaved]')) {
      t.form?.querySelector('.btns')?.insertAdjacentHTML('beforeend', '<span class="hint" data-resume-unsaved>Not saved yet</span>');
    }
    return;
  }
  if (!t.matches('[data-search]')) return;
  S.query = t.value;
  clearTimeout(searchTimer);
  searchTimer = window.setTimeout(runSearch, 150);
});
window.addEventListener('popstate', () => {
  closeFormFromBack();
});
document.addEventListener('keydown', (ev) => {
  const t = ev.target as HTMLInputElement;
  if (ev.key === 'Escape' && t.matches('[data-search]') && t.value) { t.value = ''; S.query = ''; clearTimeout(searchTimer); void runSearch(); }
  else if (ev.key === 'Escape' && S.moveMenu !== null) { const id = S.moveMenu; S.moveMenu = null; render(); focusMoveButton(id); }
  else if (ev.key === 'Escape' && S.form !== null) {
    // Issue #413: Escape closes the open Add job or Edit details form, but only while nothing typed would be lost.
    // Dirty forms stay open; the discard confirm (#332) is not merged yet, so Cancel remains the way to drop typed changes.
    const f = document.querySelector<HTMLFormElement>(`form[data-form="${S.form}"]`);
    if (f && !formIsDirty(f)) { closeForm(); history.back(); render(); }
  }
  else if ((ev.key === 'Enter' || ev.key === ' ') && t.matches('[data-jump]')) { ev.preventDefault(); selectStage(Number(t.dataset.jump)); }
  else if (t.matches('[role="tab"]') && ['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(ev.key)) {
    // ARIA tabs with manual activation: arrows move focus, Enter or Space (the button's click) switches the view.
    ev.preventDefault();
    const tabs = [...tabsEl.querySelectorAll<HTMLElement>('[role="tab"]')];
    const i = tabs.indexOf(t);
    const n = ev.key === 'Home' ? 0 : ev.key === 'End' ? tabs.length - 1 : (i + (ev.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length;
    tabs[n].focus();
  }
});

/* drag and drop between columns */
let dragId: number | null = null;
document.addEventListener('dragstart', (ev) => {
  const c = (ev.target as HTMLElement).closest<HTMLElement>('[data-open][draggable]');
  if (!c) return;
  dragId = Number(c.dataset.open); c.classList.add('drag');
  ev.dataTransfer?.setData('text/plain', String(dragId));
});
document.addEventListener('dragend', () => { dragId = null; document.querySelectorAll('.drag,.over').forEach((n) => n.classList.remove('drag', 'over')); });
document.addEventListener('dragover', (ev) => {
  const col = (ev.target as HTMLElement).closest<HTMLElement>('[data-col]');
  if (col && dragId !== null) { ev.preventDefault(); document.querySelectorAll('.over').forEach((n) => n !== col && n.classList.remove('over')); col.classList.add('over'); }
});
document.addEventListener('drop', async (ev) => {
  const col = (ev.target as HTMLElement).closest<HTMLElement>('[data-col]');
  if (!col || dragId === null) return;
  ev.preventDefault();
  const id = dragId; dragId = null;
  const stage = Number(col.dataset.col);
  if (S.jobs.find((j) => j.id === id)?.stage !== stage) await moveTo(id, stage); else render();
});

// Sync: the panel follows its state; data that arrived from another device is shown at once.
window.addEventListener('jobledger:sync', () => { if (S.view === 'data') render(); });
window.addEventListener('jobledger:data', () => { void reload(); });
window.addEventListener('jobledger:persist', () => { if (S.view === 'data') render(); });
window.addEventListener('jobledger:save-failed', () => toast('This browser would not save your change. Check that it has storage space, then download a backup.'));

/* Issue #239: the Add job shortcut in the web app manifest opens ./?add=1. Open the add-job form
   once on load, then take the parameter out of the address bar with history.replaceState, so a
   later reload or a bookmark of the address does not reopen it. Other query params are kept. */
function takeAddShortcut(): boolean {
  let url: URL;
  try { url = new URL(location.href); } catch { return false; }
  if (url.searchParams.get('add') !== '1') return false;
  url.searchParams.delete('add');
  history.replaceState(history.state, '', url.pathname + url.search + url.hash);
  return true;
}

/* The Due today manifest shortcut selects Pulse once, then removes its parameter from the address.
   Unknown tab values are ignored so future or malformed links open the normal Board. */
function takeTabShortcut(): View | null {
  let url: URL;
  try { url = new URL(location.href); } catch { return null; }
  const tab = url.searchParams.get('tab');
  if (tab !== 'pulse') return null;
  url.searchParams.delete('tab');
  history.replaceState(history.state, '', url.pathname + url.search + url.hash);
  return 'pulse';
}

/* ---------- start */
// The Play build registers no service worker (Req. 1); Capacitor serves the bundle itself.
if (MODE !== 'demo' && MODE !== 'play' && 'serviceWorker' in navigator && (location.protocol === 'https:' || ['localhost', '127.0.0.1'].includes(location.hostname))) {
  navigator.serviceWorker.register('sw.js').catch(() => { /* optional */ });
}
(async () => {
  try { applyTheme(localStorage.getItem('jobledger.theme') || 'system'); } catch { /* ignore */ }
  const shortcutView = takeTabShortcut();
  if (shortcutView) S.view = shortcutView;
  const addShortcut = takeAddShortcut();
  if (addShortcut) openForm('add');
  render();
  void checkUpdateAtBoot(); // Issue #26: at most daily, fail-silent; never blocks first paint (no-op in the Play build, Issue #405)
  await guard(refresh);
  // Issue #1073: the boot render below replaces the form, so the shortcut's focus is set just before it.
  if (addShortcut) focusSelector('form[data-form=add] input[name=company]');
  render();
})();

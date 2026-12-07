// Pro gate for the Play build (Req. 5; Req. 4's billing state machine will write the entitlement flag).
// Free tier: full pipeline, matching, backup/restore, calendar export — capped at 20 tracked
// applications, closed jobs counted. Jason's decisions, 2026-10-20.
export const FREE_JOB_CAP = 20;
/** One-time Pro price in US dollars. The store listing (docs/play-listing-copy.md) must state the same number. */
export const PRO_PRICE_USD = 12.99;
/** How the Pro price reads in a gate message: the dollar amount, once, unlimited. Every gate message
 *  uses this one label (Issue #1201), so a price change lands in a single place instead of leaving a
 *  message on the old amount; tests/test_play.py keeps it equal to PRO_PRICE_USD. */
export const PRO_PRICE_LABEL = '$12.99 once, unlimited';
const PRO_KEY = 'jobledger.pro';
/** Entitlement: true once Req. 4 (Play Billing) validates a receipt or restores a purchase. Until then, locked. */
export function isPro(): boolean {
  try { return localStorage.getItem(PRO_KEY) === '1'; } catch { return false; }
}
/** Pure gate check used by Engine.addJob. Returns the user-facing message when an add would exceed
 * the free tier in the Play build, otherwise null. Phone/PWA, server, and demo builds are never gated. */
export function gateMessage(mode: string, pro: boolean, jobCount: number): string | null {
  if (mode !== 'play' || pro || jobCount < FREE_JOB_CAP) return null;
  return `The free tier tracks ${FREE_JOB_CAP} applications (closed ones count too). Go Pro — ${PRO_PRICE_LABEL} — to keep adding jobs.`;
}
/** Pure gate check used by Engine.importCsv (Issue #24). An import is atomic: when the whole
 * import would exceed the free tier in the Play build, it is rejected before anything is added,
 * with the remaining capacity named. Returns null when the import fits (or is never gated). */
export function importGateMessage(mode: string, pro: boolean, jobCount: number, importCount: number): string | null {
  if (mode !== 'play' || pro || jobCount + importCount <= FREE_JOB_CAP) return null;
  const room = Math.max(FREE_JOB_CAP - jobCount, 0);
  return `This import has ${importCount} job${importCount === 1 ? '' : 's'}, but you only have room for ${room} more — the free tier tracks ${FREE_JOB_CAP} applications (closed ones count too). Nothing was imported. Go Pro — ${PRO_PRICE_LABEL} — to import it all.`;
}
/** Pure check used by the Data tab's restore confirm step (Issue #172). A restore is never blocked:
 * the user's own backup is kept even when it holds more than the free tier allows. But on the Play
 * build, a free user restoring such a backup is told, before replacing anything, that every job in
 * the backup is kept and only adding new jobs afterwards needs Pro. Returns null when there is
 * nothing to say (never gated, Pro, at or under the cap). */
export function restoreGateMessage(mode: string, pro: boolean, jobCount: number): string | null {
  if (mode !== 'play' || pro || jobCount <= FREE_JOB_CAP) return null;
  return `This backup holds ${jobCount} jobs, above the free tier's ${FREE_JOB_CAP} applications (closed ones count too). Restoring keeps all ${jobCount} jobs and their history — adding new jobs needs Pro, ${PRO_PRICE_LABEL}.`;
}

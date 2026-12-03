const ENT: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (s: unknown): string => String(s ?? '').replace(/[&<>"']/g, (c) => ENT[c]);
export const shortDate = (epochSeconds: number): string =>
  new Date(epochSeconds * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
/** The local Date the split wall-clock parts name, or null when they do not name a real day.
 *  new Date() rolls bad parts over (2026-13-45 would come out as 2027-02-14), so the day it built is
 *  compared with the day asked for; the clock time is only range-checked, because a wall time skipped
 *  by a daylight-saving change is still the time the record holds. */
const localDate = (y: number, m: number, d: number, hh = 0, mm = 0): Date | null => {
  if (![y, m, d, hh, mm].every(Number.isInteger)) return null;
  if (m < 1 || m > 12 || d < 1 || d > 31 || hh < 0 || hh > 23 || mm < 0 || mm > 59) return null;
  const date = new Date(y, m - 1, d, hh, mm);
  return date.getFullYear() === y && date.getMonth() === m - 1 && date.getDate() === d ? date : null;
};
/** "2026-10-24" -> "Oct 24, 2026"; empty for text that is not a real date (a hand-edited backup, a half-typed date). */
export const isoDay = (iso: string): string => {
  const [y, m, d] = String(iso ?? '').split('-').map(Number);
  const date = localDate(y, m, d);
  return date ? date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '';
};
/** "2026-10-24" -> "10/24"; empty for text that is not a real date. */
export const shortDay = (iso: string): string => {
  const [y, m, d] = String(iso ?? '').split('-').map(Number);
  const date = localDate(y, m, d);
  return date ? date.toLocaleDateString(undefined, { month: 'numeric', day: 'numeric' }) : '';
};
export const safeUrl = (u: string): string => (/^https?:\/\//i.test(u) ? u : '');
const HUES = [222, 168, 28, 285, 340];
export const tile = (company: string, id: number): string => {
  const h = HUES[id % 5];
  return `<span class="mono-tile" style="--tile-bg:hsl(${h} 70% 92%);--tile-fg:hsl(${h} 55% 30%)" aria-hidden="true">${esc(company.trim()[0]?.toUpperCase() ?? '?')}</span>`;
};
export const plural = (n: number, one: string, many = one + 's'): string => `${n} ${n === 1 ? one : many}`;
/** "2026-10-24T14:30" (local wall-clock time) -> "Sat, Oct 24, 2:30 PM"; empty when the text is not
 *  a real date and time (a hand-edited backup, a half-typed date input, a synced record). */
export const whenLocal = (iso: string, withWeekday = true): string => {
  const [d, t] = String(iso ?? '').split('T');
  const [y, m, day] = d.split('-').map(Number);
  const [hh, mm] = (t || '00:00').split(':').map(Number);
  const date = localDate(y, m, day, hh, mm);
  return date ? date.toLocaleString(undefined, { ...(withWeekday ? { weekday: 'short' } : {}), month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '';
};
/** The viewer's own time zone, e.g. "America/New_York"; empty if the browser does not say. */
export const userTimeZone = (): string => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch { return ''; } };
/** "20261017T090000" read as wall-clock time where the viewer is -> "20261017T130000Z" (UTC). */
export const toUtcStamp = (local: string): string => {
  const m = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})$/.exec(local);
  if (!m) return local; // already UTC (ends in Z) or not a time we understand: leave it alone
  const d = new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
  return d.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
};
/** Google Calendar link with exact times: the start and end are converted to UTC (with a Z) using the viewer's
 *  own time zone, and that zone is added as ctz so Google shows the event in local time. Nothing is left for
 *  Google to guess, whatever zone the Google account itself is set to. */
export const calLink = (url: string | null | undefined): string => {
  if (!url || !/^https:\/\/calendar\.google\.com\//.test(url)) return '';
  const u = new URL(url);
  const dates = u.searchParams.get('dates');
  if (dates) u.searchParams.set('dates', dates.split('/').map(toUtcStamp).join('/'));
  const tz = userTimeZone();
  if (tz && !u.searchParams.has('ctz')) u.searchParams.set('ctz', tz);
  return u.toString();
};

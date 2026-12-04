const ENT: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (s: unknown): string => String(s ?? '').replace(/[&<>"']/g, (c) => ENT[c]);
/** A history entry's date: "Dec 3" in the current year, "Dec 3, 2025" in any other, so a search
 *  that spans New Year reads unambiguously. */
export const shortDate = (epochSeconds: number): string => {
  const d = new Date(epochSeconds * 1000);
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString(undefined, sameYear ? { month: 'short', day: 'numeric' } : { month: 'short', day: 'numeric', year: 'numeric' });
};
/** The same instant with its year always named — the full date behind a short one (its title). */
export const fullDate = (epochSeconds: number): string =>
  new Date(epochSeconds * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
export const isoDay = (iso: string): string => {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
};
export const safeUrl = (u: string): string => (/^https?:\/\//i.test(u) ? u : '');
/** Issue #545: the job board a posting link points at, so the add form can prefill Where you
 *  found it — the Pulse breakdown by source is mostly 'Not set' because most people leave the
 *  field blank, and the link they paste already says it. A short fixed list, matched on the
 *  registrable domain: www., jobs. and boards. subdomains fold to the same name, while a
 *  look-alike such as notlinkedin.com does not. '' for a host not on the list, a value that is
 *  not a link at all, or no link yet. */
const SOURCE_HOSTS: [string, string][] = [
  ['linkedin.com', 'LinkedIn'],
  ['indeed.com', 'Indeed'],
  ['greenhouse.io', 'Greenhouse'],
  ['lever.co', 'Lever'],
  ['myworkdayjobs.com', 'Workday'],
  ['glassdoor.com', 'Glassdoor'],
  ['ziprecruiter.com', 'ZipRecruiter'],
  ['wellfound.com', 'Wellfound'],
];
export const sourceForUrl = (url: string): string => {
  const text = String(url ?? '').trim();
  if (!text) return '';
  let host = '';
  try { host = new URL(text).hostname; } catch {
    try { host = new URL('https://' + text).hostname; } catch { return ''; }
  }
  host = host.toLowerCase().replace(/\.$/, '');
  const hit = SOURCE_HOSTS.find(([domain]) => host === domain || host.endsWith('.' + domain));
  return hit ? hit[1] : '';
};
/** A tile's initial: the first letter or digit of the trimmed name as one whole code point, so a name
 *  starting with an emoji or a rare-script character is never split into half a glyph ('🚀 Rocketry' ->
 *  'R, 'élan' -> 'É', '(stealth) Labs' -> 'S'), or '?' when the name has no letter or digit at all. */
export const initial = (company: string): string => {
  const first = Array.from(company.trim()).find((c) => /[\p{L}\p{N}]/u.test(c));
  // Upper-casing can expand one letter into several ('ß' -> 'SS'); the tile holds a single glyph.
  return first ? Array.from(first.toUpperCase())[0] : '?';
};
const HUES = [222, 168, 28, 285, 340];
export const tile = (company: string, id: number): string => {
  const h = HUES[id % 5];
  return `<span class="mono-tile" style="--tile-bg:hsl(${h} 70% 92%);--tile-fg:hsl(${h} 55% 30%)" aria-hidden="true">${esc(initial(company))}</span>`;
};
export const plural = (n: number, one: string, many = one + 's'): string => `${n} ${n === 1 ? one : many}`;
/** "2026-10-24T14:30" (local wall-clock time) -> "Sat, Oct 24, 2:30 PM" */
export const whenLocal = (iso: string, withWeekday = true): string => {
  const [d, t] = iso.split('T');
  const [y, m, day] = d.split('-').map(Number);
  const [hh, mm] = (t || '00:00').split(':').map(Number);
  return new Date(y, m - 1, day, hh, mm).toLocaleString(undefined, { ...(withWeekday ? { weekday: 'short' } : {}), month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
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

/** The two haptic kinds the standard names (SPEC "Haptics standard", H-1). */
export type HapticKind = 'confirm' | 'tick';
/** RB-1 haptics: one confirm buzz per primary confirm (H-2), a light tick on steppers (H-3).
 *  A no-op where the device has no vibrator and for anyone who asked for reduced motion, and
 *  never the only signal for an outcome (H-5: the toast or visual change carries it too). */
export const haptic = (kind: HapticKind): void => {
  try {
    if (typeof navigator === 'undefined' || typeof navigator.vibrate !== 'function') return;
    if (typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    navigator.vibrate(kind === 'confirm' ? 20 : 10);
  } catch { /* haptics are never load-bearing */ }
};

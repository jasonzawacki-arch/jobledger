const ENT: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (s: unknown): string => String(s ?? '').replace(/[&<>"']/g, (c) => ENT[c]);
export const shortDate = (epochSeconds: number): string =>
  new Date(epochSeconds * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
export const isoDay = (iso: string): string => {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
};
export const safeUrl = (u: string): string => (/^https?:\/\//i.test(u) ? u : '');
/** The video hosts an interview's Where may name without a scheme: the ones an invite pastes as bare
 *  text, plus any zoom.us subdomain (us02web.zoom.us and the like). */
const JOIN_HOSTS = ['meet.google.com', 'teams.microsoft.com', 'zoom.us'];
const ZOOM_SUBDOMAIN = '.zoom.us';
/** A bare `host.tld/path`: a host with a real TLD and at least one path segment, and no whitespace
 *  anywhere — which is what leaves a street address ('12 Main St') as plain text. */
const BARE_LINK = /^([a-z0-9][a-z0-9.-]*\.[a-z]{2,})(\/\S*)$/i;
/** The href to open for an interview's Where, or '' when it is not a link (Issue #423).
 *  People paste the Where as their invite worded it — 'meet.google.com/abc-defg-hij', not
 *  'https://meet.google.com/...' — so a scheme-less host.tld/path opens over https when its host is
 *  one of the video hosts above, and any other bare text stays text. An http(s) address is returned
 *  as stored, which is what it has always done. Display only: the stored place, the Google Calendar
 *  link and the .ics LOCATION all keep the raw string. */
export const joinUrl = (place: string): string => {
  const text = place.trim();
  if (!text) return '';
  if (safeUrl(text)) return text;
  const m = BARE_LINK.exec(text);
  if (!m) return '';
  const host = m[1].toLowerCase();
  return JOIN_HOSTS.includes(host) || host.endsWith(ZOOM_SUBDOMAIN) ? 'https://' + text : '';
};
const HUES = [222, 168, 28, 285, 340];
export const tile = (company: string, id: number): string => {
  const h = HUES[id % 5];
  return `<span class="mono-tile" style="--tile-bg:hsl(${h} 70% 92%);--tile-fg:hsl(${h} 55% 30%)" aria-hidden="true">${esc(company.trim()[0]?.toUpperCase() ?? '?')}</span>`;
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

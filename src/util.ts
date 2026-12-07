const ENT: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (s: unknown): string => String(s ?? '').replace(/[&<>"']/g, (c) => ENT[c]);
/** Month names as the app writes a day, fixed English so a day reads the same whatever the viewer's
 *  locale, and a test can assert the exact words. */
export const MONTHS_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const WEEKDAYS_SHORT = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
/** How a calendar day reads: the weekday (on unless `weekday: false`), the year named only outside
 *  `now`'s year unless `year: 'always'`, and the day `now` is read on (passed in so the words are a pure function). */
export interface DayStyle { weekday?: boolean; year?: 'always' | 'elsewhere'; now?: Date }
/** Issue #1081: the one date style every screen shows, whatever the phone's locale: "Fri 4 Dec", with
 *  the year named outside this one ("Fri 4 Dec 2025"). Fixed English words, so en-US and de-DE read the
 *  same. This is the day-first form contactedAgo already used; Issue #1045 (timeline wording) may
 *  refine it, and every date on a screen goes through here so that change lands in one place. */
export const dayLabel = (d: Date, { weekday = true, year = 'elsewhere', now = new Date() }: DayStyle = {}): string => {
  const named = year === 'always' || d.getFullYear() !== now.getFullYear();
  const words = `${d.getDate()} ${MONTHS_SHORT[d.getMonth()]}${named ? ' ' + d.getFullYear() : ''}`;
  return weekday ? `${WEEKDAYS_SHORT[d.getDay()]} ${words}` : words;
};
/** A day and a clock time, e.g. "Fri 4 Dec, 2:30 PM". The time still follows the viewer's clock format. */
export const dayAndTime = (d: Date, weekday = true): string =>
  `${dayLabel(d, { weekday })}, ${d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}`;
/** A history entry's date: "Fri 4 Dec" in the current year, "Fri 4 Dec 2025" in any other, so a search
 *  that spans New Year reads unambiguously. */
export const shortDate = (epochSeconds: number): string => dayLabel(new Date(epochSeconds * 1000));
/** The same instant with its year always named — the full date behind a short one (its title). */
export const fullDate = (epochSeconds: number): string => dayLabel(new Date(epochSeconds * 1000), { year: 'always' });
export const isoDay = (iso: string): string => {
  const [y, m, d] = iso.split('-').map(Number);
  return dayLabel(new Date(y, m - 1, d));
};
const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;
/** A stored day ("YYYY-MM-DD") as midnight in the viewer's own calendar, or null when it is not a
 *  real day (blank, a word, or a day the calendar rolls over like 2026-02-30). */
const asDay = (iso: string): Date | null => {
  const m = ISO_DAY.exec(iso);
  if (!m) return null;
  const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
  const at = new Date(y, mo - 1, d);
  return at.getFullYear() === y && at.getMonth() === mo - 1 && at.getDate() === d ? at : null;
};
/** What a contact row shows for the last contact: the words to display, and the exact day behind
 *  them (its title, and the day a screen reader hears). */
export interface ContactAge { text: string; exact: string }
/** Issue #596: how long ago a contact was last contacted, in the words the contact row shows.
 *  "Contacted today", "Contacted yesterday", "Contacted 6 days ago", then the day itself
 *  ("Last contacted 12 Oct", naming its year outside this one, as Issue #331 does) once a count
 *  stops being useful. A day still ahead reads as that day, never as a negative count. A blank
 *  or unreadable day gives null, and the row then says nothing about contact. `today` is passed
 *  in, so the words are a pure function of the stored day and the day the row is read on. */
export const contactedAgo = (iso: string, today: string): ContactAge | null => {
  const then = asDay(iso), now = asDay(today);
  if (!then || !now) return null;
  const days = Math.round((now.getTime() - then.getTime()) / 86400000);
  const exact = dayLabel(then, { year: 'always' });
  if (days === 0) return { text: 'Contacted today', exact };
  if (days === 1) return { text: 'Contacted yesterday', exact };
  if (days > 1 && days <= 30) return { text: `Contacted ${days} days ago`, exact };
  return { text: `Last contacted ${dayLabel(then, { now })}`, exact };
};
export const safeUrl = (u: string): string => (/^https?:\/\//i.test(u) ? u : '');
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
  const at = new Date(y, m - 1, day, hh, mm);
  return dayAndTime(at, withWeekday);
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

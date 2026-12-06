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
/** Month names as the app writes a stored day ("12 Oct 2026"), fixed so a day reads the same
 *  whatever the viewer's locale — and a test can assert the exact words. */
export const MONTHS_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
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
  const exact = `${then.getDate()} ${MONTHS_SHORT[then.getMonth()]} ${then.getFullYear()}`;
  if (days === 0) return { text: 'Contacted today', exact };
  if (days === 1) return { text: 'Contacted yesterday', exact };
  if (days > 1 && days <= 30) return { text: `Contacted ${days} days ago`, exact };
  const day = `${then.getDate()} ${MONTHS_SHORT[then.getMonth()]}${then.getFullYear() === now.getFullYear() ? '' : ' ' + then.getFullYear()}`;
  return { text: `Last contacted ${day}`, exact };
};
const WEEKDAYS_SHORT = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
/** Two digits, the shape a stored day is written in ("2026-12-07"). */
const pad2 = (n: number): string => (n < 10 ? '0' : '') + n;
/** Issue #969: the day the board card's 'Follow up' shortcut sets — one week after `today`, moved
 *  forward to the Monday when that week lands on a Saturday or Sunday, so the reminder never fires
 *  on a rest day. `today` is passed in, so the answer is a pure function of it, and a date the
 *  person types by hand never comes through here: it is saved exactly as typed. A value that is
 *  not a real day is handed back unchanged rather than guessed at; the engine refuses it either
 *  way. */
export const followUpDay = (today: string): string => {
  const start = asDay(today);
  if (!start) return today;
  const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 7);
  while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() + 1);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
};
/** A stored day with its weekday, as the board's follow-up toast words it: "Mon, 21 Dec 2026". The
 *  weekday is fixed English like MONTHS_SHORT, so the day reads the same whatever the viewer's
 *  locale and a test can assert the exact words. A day that is not a real one comes back as it
 *  came in, so the line never names a weekday the calendar did not confirm. */
export const weekdayDate = (iso: string): string => {
  const d = asDay(iso);
  return d ? `${WEEKDAYS_SHORT[d.getDay()]}, ${d.getDate()} ${MONTHS_SHORT[d.getMonth()]} ${d.getFullYear()}` : iso;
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

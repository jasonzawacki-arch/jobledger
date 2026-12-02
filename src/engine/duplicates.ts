// Duplicate-posting rule for the phone engine (src/engine/local.ts). It must give the same answers as
// normalize_url, normalize_text and find_duplicate in jobledger/service.py. Change both files together;
// tests/test_duplicates_parity.py runs the same cases through both.

export interface PostingKey { id: number; company: string; title: string; url: string }

/** A posting link however it was typed: any case, no #fragment, no trailing slashes. */
export const normalizeUrl = (url: string): string => url.trim().toLowerCase().split('#')[0].replace(/\/+$/, '');

/** Company or title for comparison: case and runs of spaces ignored. */
export const normalizeText = (text: string): string => text.trim().replace(/\s+/g, ' ').toLowerCase();

/** The first job (lowest id) that is this posting: the same normalized link, or the same company and title.
 *  Open and closed jobs both count. */
export function findDuplicate<T extends PostingKey>(existing: T[], posting: { company: string; title: string; url: string }): T | undefined {
  const url = normalizeUrl(posting.url), company = normalizeText(posting.company), title = normalizeText(posting.title);
  for (const r of [...existing].sort((a, b) => a.id - b.id)) {
    if (url && normalizeUrl(r.url) === url) return r;
    if (normalizeText(r.company) === company && normalizeText(r.title) === title) return r;
  }
  return undefined;
}

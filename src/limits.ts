// Issue #138: the biggest file the interface will read from a file picker. Reading a file is
// File.text(), which pulls all of it into the page before anything can look inside; a
// multi-hundred-MB pick on a phone freezes the tab long before the engine's own limits
// (src/engine/local.ts) can answer. Both sizes are checked against File.size first, so a larger
// file is never read. CSV_MAX_BYTES is the same 2 MB Engine.importCsv enforces on the text it is
// handed, so the picker and the engine agree on one number.
export const CSV_MAX_BYTES = 2_000_000;
/** A backup holds every job, event and note, so restoring one may read more than an import. */
export const RESTORE_MAX_BYTES = 10_000_000;
/** How a limit reads back to the user: whole decimal megabytes, the scale the constants use. */
export function inMb(bytes: number): string {
  return `${bytes / 1_000_000} MB`;
}

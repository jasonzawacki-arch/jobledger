// The one rule for what a picked file must look like to be a JobLedger backup, in the engine's own
// words. The Data tab's restore picker runs it before the replace-everything confirm appears, and
// Engine.restore runs it again when the file is applied, so the app never asks the user to confirm a
// destructive step for a file that cannot restore. Twin of the first checks in jobledger/service.py's
// Tracker.restore — the same two messages, so the phone app and the server refuse a file alike
export function backupError(data: unknown): string | null {
  const o = data as { app?: unknown; version?: unknown; jobs?: unknown; events?: unknown } | null;
  if (!o || typeof o !== 'object' || o.app !== 'jobledger' || o.version !== 1) return 'That file is not a JobLedger backup';
  if (!Array.isArray(o.jobs) || !Array.isArray(o.events)) return 'The backup is missing its jobs or events';
  return null;
}

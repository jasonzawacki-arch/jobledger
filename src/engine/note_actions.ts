// Issue #248: a note in a job's history can be corrected or removed. The two engine methods live on
// Engine (src/engine/local.ts); this small wrapper runs one and catches the refusal, because
// tools/ts_eval.mjs can only read a return value — the Python test in tests/test_engine_parity.py
// proves what the engine refuses and with which status. It is a test seam, not a route: the app
// calls the engine's editNote / deleteNote through the same /api handlers the Python service answers.
import { Engine } from './local';
import type { Data, EventRow } from './local';

export function applyNoteAction(
  data: Data, op: 'edit' | 'delete', jobId: number, noteId: number, text?: unknown,
): { ok: true; events: EventRow[] } | { ok: false; error: string; status: number } {
  const engine = new Engine(data);
  try {
    if (op === 'edit') engine.editNote(jobId, noteId, text);
    else engine.deleteNote(jobId, noteId);
    return { ok: true, events: engine.d.events };
  } catch (err) {
    const m = err as { message?: string; status?: number };
    return { ok: false, error: m.message ?? String(err), status: m.status ?? 0 };
  }
}

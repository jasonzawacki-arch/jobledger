// Drives the phone engine through a list of HTTP requests so tests/test_service_parity.py can compare
// every answer with the server's (jobledger/service.py behind jobledger/api.py). Not part of the app.
import type { Data } from './local';
import { Engine, emptyData } from './local';

export interface Op { method: string; path: string; query?: string; body?: unknown; at?: number }
export interface Step { status: number; body: unknown }

/** Runs the ops in order with the same fixed clock on every step, so time-dependent rules match too. */
export async function run(input: { start: number; data?: Data; ops: Op[] }): Promise<Step[]> {
  let now = input.start;
  const engine = new Engine(input.data ?? emptyData(), { now: () => now });
  const out: Step[] = [];
  for (const op of input.ops) {
    if (op.at !== undefined) now = op.at;
    const r = await engine.handle(op.method, op.path, new URLSearchParams(op.query ?? ''), op.body ?? null, new Headers());
    out.push({ status: r.status, body: r.json !== undefined ? r.json : r.text !== undefined ? r.text : null });
  }
  return out;
}

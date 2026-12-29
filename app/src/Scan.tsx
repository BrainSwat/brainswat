// A coloured light band that sweeps a row or a card once when a task is handed in, merged, done or fails.
// What was already in `events.drawn` at mount, after a change of scope, or while hidden is not replayed.
import { useLayoutEffect, useRef } from "react";
import type { Change, Mood } from "./flow";
import { scanMood } from "./stages";

export interface ScanBand { key: string; mood: Mood }
export interface ScanState {
  scope: string;
  reading: unknown;
  shown: string | null;
  prev: string | null;
  seen: string[];
  play: ScanBand | null;
}

export interface ScanInput {
  drawn: readonly Change[];
  shown: string | null;
  scope: string;
  hidden?: boolean;
  reading?: unknown;
}

/** Which band, if any, plays on this render. Changes present at mount, on a new scope, or while hidden are noted without playing. */
export function nextScan(was: ScanState | null, { drawn, shown, scope, hidden = false, reading }: ScanInput): ScanState {
  const scannable = drawn.flatMap((c) => {
    const mood = scanMood(c);
    return mood && c.task ? [{ key: c.key, mood, taskId: c.task.task_id }] : [];
  });
  const seen = scannable.map((c) => c.key);
  if (!was || was.scope !== scope || hidden) return { scope, reading, shown, prev: null, seen, play: null };
  const prev = reading !== undefined && reading !== was.reading ? was.shown : was.prev;
  const hit = scannable.filter((c) => !was.seen.includes(c.key) && (c.taskId === shown || (prev !== null && c.taskId === prev))).at(-1);
  if (hit) return { scope, reading, shown, prev, seen, play: { key: hit.key, mood: hit.mood } };
  const play = was.play && scannable.some((c) => c.key === was.play!.key) ? was.play : null;
  return { scope, reading, shown, prev, seen, play };
}

export function Scan(input: ScanInput) {
  const last = useRef<ScanState | null>(null);
  const next = nextScan(last.current, input);
  useLayoutEffect(() => { last.current = next; });
  return next.play ? <span key={next.play.key} className={`scan m-${next.play.mood}`} aria-hidden="true"><i /></span> : null;
}

import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { paced } from "./paced";

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

it("a steady stream of events does not put the reading off, nor bring more than one a second", async () => {
  const run = vi.fn(async () => undefined);
  const { ask, stop } = paced(run);
  for (let i = 0; i < 50; i += 1) { ask(); await vi.advanceTimersByTimeAsync(100); } // five seconds, ten events in each
  expect(run.mock.calls.length).toBeGreaterThanOrEqual(4);
  expect(run.mock.calls.length).toBeLessThanOrEqual(5);
  stop();
});

it("a slow answer is waited for, and what was asked meanwhile is read after it", async () => {
  let answer = () => {};
  const run = vi.fn(() => new Promise<void>((resolve) => { answer = resolve; }));
  const { ask, stop } = paced(run);
  ask();
  await vi.advanceTimersByTimeAsync(3000);
  ask(); ask();
  await vi.advanceTimersByTimeAsync(3000);
  expect(run).toHaveBeenCalledTimes(1);
  answer();
  await vi.advanceTimersByTimeAsync(1000);
  expect(run).toHaveBeenCalledTimes(2);
  stop(); answer();
  ask();
  await vi.advanceTimersByTimeAsync(3000);
  expect(run).toHaveBeenCalledTimes(2);
});

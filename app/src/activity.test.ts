import { QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";
import type { Activity } from "./activity";

vi.hoisted(() => { Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined } }); });
let activity: typeof import("./activity");
let query: typeof import("./query");
beforeAll(async () => { activity = await import("./activity"); query = await import("./query"); });

const one = (more: Partial<Activity> = {}): Activity => ({ id: "import:shop", key: "import:shop", kind: "import", project_id: "shop", node_id: null, agent_id: null, subject: "shop", from: "github", to: "server",
  state: "running", step: null, percent: 10, bytes: null, total: null, rate: null, started_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:01Z", ended_at: null, error: null, can_cancel: true, can_retry: false, ...more });
const told = (a: Activity) => activity.heed({ event: "activity", data: JSON.stringify({ event_type: "activity", project_id: "_global", activity: a }) });
const kept = () => query.client.getQueryData<Activity[]>(["activities"]);
let now = Date.parse("2026-01-01T00:00:00Z");
let answers: { url: string; answer: (body: unknown, status?: number) => void }[];

beforeEach(() => {
  vi.useFakeTimers({ now: (now += 60_000) }); // no test comes too soon after the one before
  answers = [];
  vi.stubGlobal("fetch", vi.fn((url: string) => new Promise((resolve) => answers.push({ url, answer: (body, status = 200) => resolve(new Response(JSON.stringify(body), { status })) }))));
});
afterEach(() => { query.client.clear(); vi.useRealTimers(); vi.unstubAllGlobals(); });
/** A part of the page that shows this. */
const show = (queryKey: string[]) => new QueryObserver(query.client, queryKey[0] === "activities" ? (activity.activitiesQuery as never) : { queryKey, queryFn: query.get(`/${queryKey[0]}`) }).subscribe(() => undefined);

it("one that is told of goes into what is known, and nothing is read for it", async () => {
  const gone = show(["activities"]);
  answers[0]!.answer({ activities: [one()] });
  await vi.advanceTimersByTimeAsync(0);
  expect(told(one({ percent: 60, updated_at: "2026-01-01T00:00:05Z" }))).toBe(true);
  expect(kept()).toMatchObject([{ percent: 60 }]);
  told(one({ percent: 30, updated_at: "2026-01-01T00:00:03Z" })); // late
  expect(kept()).toMatchObject([{ percent: 60 }]);
  await vi.advanceTimersByTimeAsync(3000);
  expect(answers.length).toBe(1);
  gone();
});

it("what ended while the list was being read does not run again when the list arrives", async () => {
  const gone = show(["activities"]);
  told(one({ state: "done", updated_at: "2026-01-01T00:00:09Z" }));
  answers[0]!.answer({ activities: [one()] });
  await vi.advanceTimersByTimeAsync(0);
  expect(kept()).toMatchObject([{ state: "done" }]);
  gone();
});

it("a new try takes the place of the one before, and never the other way round", () => {
  const failed = one({ id: "diag:1", key: "install:pc:codex", state: "failed" }), again = one({ id: "diag:2", key: "install:pc:codex", started_at: "2026-01-01T00:05:00Z", updated_at: "2026-01-01T00:05:00Z" });
  const other = one();
  expect(activity.put([failed, other], again).map((a) => a.id)).toEqual(["import:shop", "diag:2"]);
  expect(activity.put([again], failed)).toEqual([again]);
});

it("why it failed is read, in the language of this window", async () => {
  const gone = show(["activities"]);
  answers[0]!.answer({ activities: [one()] });
  await vi.advanceTimersByTimeAsync(0);
  const failed = one({ state: "failed", updated_at: "2026-01-01T00:00:09Z", error: { code: "x", message: "磁盘满了" } });
  expect(told(failed)).toBe(true);
  await vi.advanceTimersByTimeAsync(2000);
  answers[1]!.answer({ activities: [{ ...failed, error: { code: "x", message: "The disk is full" } }] });
  await vi.advanceTimersByTimeAsync(0);
  expect(kept()).toMatchObject([{ state: "failed", error: { message: "The disk is full" } }]);
  gone();
});

it("a server without them has none, and a lost word is looked for", async () => {
  const gone = show(["activities"]);
  answers[0]!.answer({ detail: "Not Found" }, 404);
  await vi.advanceTimersByTimeAsync(0);
  expect(kept()).toEqual([]);
  expect(activity.heed()).toBe(false); // everything else is read again too
  await vi.advanceTimersByTimeAsync(2000);
  expect(answers.map((a) => a.url)).toEqual(["/api/live/activities", "/api/live/activities"]);
  gone();
});

it("a command on an environment has only the commands read again, however many are told", async () => {
  const gone = [show(["env-commands"]), show(["nodes"])];
  answers.forEach((a) => a.answer({}));
  await vi.advanceTimersByTimeAsync(0);
  for (let i = 0; i < 20; i += 1) expect(activity.heed({ event: "env_use", data: JSON.stringify({ env_id: "lab" }) })).toBe(true);
  await vi.advanceTimersByTimeAsync(3000);
  expect(answers.slice(2).map((a) => a.url)).toEqual(["/env-commands"]);
  expect(activity.heed({ event: "task.created", data: "{}" })).toBe(false);
  gone.forEach((stop) => stop());
});

it("says amounts with one unit, and leaves out what is not known", async () => {
  const { amount, size } = await import("./sizes");
  const mb = 1048576;
  expect([size(10), size(300 * 1024), size(3.44 * mb), size(66 * mb), size(2.5 * 1024 * mb)]).toEqual(["1 KB", "300 KB", "3.4 MB", "66 MB", "2.5 GB"]);
  expect([amount(27.2 * mb, 66 * mb), amount(27 * mb, null), amount(0, 66 * mb)]).toEqual(["27 / 66 MB", "27 MB", "0 / 66 MB"]);
});

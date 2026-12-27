import { beforeAll, expect, it, vi } from "vitest";
import type { Activity } from "./activity";
import type { Phase } from "./flow";

vi.hoisted(() => { Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined } }); });
let code: typeof import("./codeText");
beforeAll(async () => { code = await import("./codeText"); });

const one = (more: Partial<Activity>): Activity => ({ id: "x", key: "x", kind: "import", project_id: "shop", node_id: null, agent_id: null, subject: "shop", from: "github", to: "server", state: "running", step: "receive", percent: 10, bytes: 5, total: null, rate: 1,
  started_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", ended_at: null, error: null, can_cancel: true, can_retry: false, ...more });
const planner = one({ id: "turn:1:shop", kind: "planner_code", agent_id: "codex", node_id: "far" });
const taken = { is: "taken", step: 0, mood: "run", mine: false } as Phase;

it("a transfer that only got further is the same to whoever asks which there are", () => {
  expect(code.movesOf([planner, one({ project_id: "other" }), one({ kind: "install" })], "shop")).toEqual([{ id: "turn:1:shop", kind: "planner_code", state: "running", agent_id: "codex", node_id: "far" }]);
  expect(code.movesOf([{ ...planner, percent: 60, bytes: 900, updated_at: "2026-01-01T00:00:09Z" }], "shop")).toEqual(code.movesOf([planner], "shop"));
});

it("the project's card tells of its first code until that is here, and of newer code only while it comes", () => {
  const of = (hasCode: boolean, ...all: Partial<Activity>[]) => code.forProject(code.movesOf(all.map(one), "shop"), hasCode)?.state;
  expect(of(false, { state: "failed" })).toBe("failed");
  expect(of(false, { state: "cancelled" })).toBe("cancelled");
  expect(of(false, { state: "done" })).toBeUndefined();
  expect(of(true, { state: "failed" })).toBeUndefined();
  expect(of(true, { kind: "sync" })).toBe("running");
  expect(of(true, { kind: "planner_code" })).toBeUndefined();
});

it("a planner's card tells of its own code, but not of one the user stopped", () => {
  const of = (state: Activity["state"], agent = "codex") => code.forPlanner(code.movesOf([{ ...planner, state }], "shop"), agent)?.state;
  expect([of("running"), of("failed"), of("cancelled"), of("done"), of("running", "claude")]).toEqual(["running", "failed", undefined, undefined, undefined]);
});

it("every task just taken on a computer waits for the one download there", () => {
  const moves = code.movesOf([one({ id: "task:1", kind: "task_code", node_id: "far", agent_id: "codex" })], "shop");
  expect(code.forTask(moves, "far", taken)?.id).toBe("task:1");
  expect(code.forTask(moves, "here", taken)).toBeUndefined();
  expect(code.forTask(moves, "far", { ...taken, is: "work", step: 1 })).toBeUndefined();
});

it("the line shows code on its way, but not over what waits for the user", () => {
  const [move] = code.movesOf([planner], "shop");
  expect(code.codeLine({ is: "rest", n: 0 }, move)).toEqual({ is: "code", n: 1, back: true });
  expect(code.codeLine({ is: "you", n: 1 }, move).is).toBe("you");
  expect(code.codeLine({ is: "work", n: 2 }, { ...move!, state: "failed" }).is).toBe("work");
});

it("what was stopped is not called a failure", () => {
  expect(code.waitTitle({ state: "failed", activity: "x", error: { code: "lost", message: "" } })).toBe("The code did not arrive");
  expect(code.waitTitle({ state: "failed", activity: "x", error: null })).toBe("Getting the code was stopped");
});

it("only a message that really waits is said to wait", () => {
  const lost = { state: "failed", activity: "x", error: { code: "lost", message: "" } } as const;
  const waits = (over: Partial<Activity>, wait: typeof lost | null, hasCode: boolean) => code.willWait(code.movesOf([one(over)], "shop"), "codex", wait, hasCode);
  expect(waits({ ...planner, state: "running" }, null, true)).toBe(true);
  expect(waits({ ...planner, state: "failed" }, lost, true)).toBe(true); // it is fetched again
  expect(waits({ ...planner, state: "done" }, null, true)).toBe(false);
  expect(waits({ kind: "import", state: "running" }, null, false)).toBe(true);
  expect(waits({ kind: "import", state: "failed" }, lost, false)).toBe(false); // answered at once, without the code
});

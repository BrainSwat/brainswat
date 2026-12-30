import { describe, expect, it, vi } from "vitest";
import type { Desk } from "./Actions";
import type { Move } from "./codeText";
import type { Change } from "./flow";
import type { Brain, Entity, InboxItem, Run, Task, Worker } from "./types";

vi.hoisted(() => { Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" } }); });
const { agentSays, isUrgent } = await import("./rows");
const { isList } = await import("./AgentList");

const entity = { id: "x", kind: "agent", name: "Codex" } as Entity;
const task = (id: string, status: string, more = {}): Task => ({ task_id: id, run_id: "r", title: `Task ${id}`, status, target_agent: "x", attempt_no: 1, updated_at: "2026-12-29T10:00:00Z", ...more }) as Task;
const worker = (more = {}) => ({ agent_id: "x", node_id: "pc", executor_type: "codex", health: "READY", node_status: "ONLINE", max_concurrency: 1, current_load: 0, ...more }) as unknown as Worker;
const says = (tasks: Task[], more: { items?: InboxItem[]; brain?: Brain; worker?: Worker; moves?: Move[]; ended?: Change } = {}) => {
  const run = { run_id: "r", title: "r", status: "ACTIVE", owner_brain_id: "b", tasks } as unknown as Run;
  const ws = { snap: { snapshot: { runs: [run] }, workers: [more.worker ?? worker()], projects: [] }, inbox: more.items ?? [], brains: more.brain ? [more.brain] : [], nodes: [{ node_id: "pc", node_status: "ONLINE", configured_executors: [], executors: [], discovered_tools: [] }], state: { inventory: { agents: [] } } };
  return agentSays({ entity, worker: more.worker ?? worker(), brain: more.brain, desk: { ws, projectId: "shop", entities: [entity] } as unknown as Desk, items: more.items ?? [], ended: more.ended, moves: more.moves ?? [] });
};
const ask = (kind: string, id: string) => ({ kind, task_id: id, project_id: "shop" }) as unknown as InboxItem;
const planner = (project?: string) => ({ brain_id: "b", name: "B", managed: true, driver_state: "IDLE", project_ids: ["shop"], turn: project ? { project_id: project, about: ["task.submitted"], started_at: "2026-12-29T10:00:00Z", step: null } : null }) as unknown as Brain;

describe("a row of the list", () => {
  it("what waits for the operator comes first and goes to the top, with its buttons", () => {
    const row = says([task("a", "RUNNING"), task("b", "IN_REVIEW")], { items: [ask("review", "b"), ask("review", "c")] });
    expect(row).toMatchObject({ mood: "you", word: "Needs your OK", what: "Task b", items: 2, more: 1 });
    expect(isUrgent(row)).toBe(true);
  });
  it("then the task in hand, with the state before its title", () => {
    const row = says([task("a", "RUNNING"), task("b", "QUEUED")]);
    expect(row).toMatchObject({ mood: "run", what: "Task a", more: 1 });
    expect([row.rail?.task.task_id, isUrgent(row)]).toEqual(["a", false]);
  });
  it("a queued one says what holds it up, not only that it waits", () => {
    expect(says([task("a", "QUEUED", { waiting: { reason: "agent_busy" } })])).toMatchObject({ word: "It does 1 at a time; you can allow more", what: "Task a" });
  });
  it("a planner's turn is shown here, one for another project is not", () => {
    expect(says([], { brain: planner("shop") })).toMatchObject({ mood: "run", word: "Reviewing results" });
    expect(says([], { brain: planner("other") })).toMatchObject({ mood: "rest", word: "Ready" });
  });
  it("code on its way, or that did not come and can be fetched again", () => {
    const move = (state: string) => [{ id: "m", kind: "planner_code", state, agent_id: "x", node_id: "pc" } as Move];
    expect(says([], { brain: planner(), moves: move("running") })).toMatchObject({ mood: "run", word: "Getting the code" });
    expect(says([], { brain: planner(), moves: move("failed") })).toMatchObject({ mood: "bad", again: "m" });
  });
  it("a computer that is off, with what waits for it", () => {
    const off = says([task("a", "QUEUED")], { worker: worker({ node_status: "OFFLINE" }) });
    expect(off.what).toBe("1 task waits for it");
    expect(isUrgent(off)).toBe(false);
  });
});
it("turns to the list below 600 px and back only from 640", () => {
  expect([isList(599, false), isList(600, false), isList(620, true), isList(620, false), isList(640, true)]).toEqual([true, false, true, false, false]);
});

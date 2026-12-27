import { QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";

vi.hoisted(() => { Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined } }); });
let workspace: typeof import("./workspace");
let query: typeof import("./query");
beforeAll(async () => { workspace = await import("./workspace"); query = await import("./query"); });

let asked: { what: string; gone: () => boolean; answer: (body: unknown, status?: number) => void }[];
let stops: (() => void)[];
beforeEach(() => {
  asked = [];
  vi.stubGlobal("fetch", vi.fn((url: string, { signal }: RequestInit) => new Promise((resolve, reject) => {
    signal?.addEventListener("abort", () => reject(signal.reason));
    asked.push({ what: url.split("?")[0]!.split("/").at(-1)!, gone: () => signal!.aborted, answer: (body, status = 200) => resolve(new Response(JSON.stringify(body), { status })) });
  })));
  stops = workspace.workspaceQueries("shop").map((one) => new QueryObserver(query.client, one as never).subscribe(() => undefined));
});
afterEach(() => { stops.forEach((stop) => stop()); query.client.clear(); vi.unstubAllGlobals(); });

const quiet = () => new Promise((resolve) => setTimeout(resolve, 5));
const BODY: Record<string, unknown> = { snapshot: { projects: [{ project_id: "shop" }], project_id: "shop", snapshot: { runs: [], last_event_seq: 7, recent_events: [1] } }, inbox: { items: [] }, brains: { brains: [] }, state: { canvases: [] }, nodes: { nodes: [{ node_id: "pc", recent_diagnostics: [1] }] } };
/** Answers what still waits, and says what that was. */
const answer = async (more: Record<string, unknown> = {}) => { const open = asked.splice(0).filter((one) => !one.gone()); open.forEach((one) => one.answer({ ...(BODY[one.what] as object), ...(more[one.what] as object) })); await quiet(); return open.map((one) => one.what); };
const EVERYTHING = ["snapshot", "inbox", "brains", "state", "nodes"];

it("reads everything once, and after a step only what a step can have changed", async () => {
  expect(await answer()).toEqual(EVERYTHING);
  const whole = workspace.readWorkspace("shop");
  expect(await answer()).toEqual(EVERYTHING);
  await whole;
  const step = workspace.readWorkspace("shop", true);
  expect(await answer()).toEqual(EVERYTHING.slice(0, 3));
  await step;
});

it("a step that overtakes a click's reading takes nothing from it: the click waits until all of it is there", async () => {
  await answer();
  let there = false;
  const click = workspace.readWorkspace("shop").then(() => { there = true; });
  await quiet();
  void workspace.readWorkspace("shop", true);
  await quiet();
  const [state, nodes, ...rest] = asked.splice(0).filter((one) => !one.gone()); // of the first reading only these two go on
  expect([state!.what, nodes!.what, ...rest.map((one) => one.what)]).toEqual(["state", "nodes", "snapshot", "inbox", "brains"]);
  state!.answer(BODY.state); nodes!.answer(BODY.nodes);
  await quiet();
  expect(there).toBe(false);
  rest.forEach((one) => one.answer(BODY[one.what]));
  await click;
  expect(there).toBe(true);
});

it("signs of life alone change nothing, what nobody uses is not kept, and a failure leaves what was there", async () => {
  await answer();
  const key = query.snapshotQuery("shop").queryKey, before = query.client.getQueryData(key);
  expect(before).toMatchObject({ snapshot: { runs: [] } });
  expect(JSON.stringify([before, query.client.getQueryData(["nodes"])])).not.toMatch(/recent_/);
  const again = workspace.readWorkspace("shop", true);
  await answer({ snapshot: { snapshot: { runs: [], last_event_seq: 9 } } });
  await again;
  expect(query.client.getQueryData(key)).toBe(before);
  expect(query.lastEvent.get("shop")).toBe(9); // listening begins here all the same
  const lost = workspace.readWorkspace("shop", true);
  await quiet();
  asked.splice(0).forEach((one) => one.answer({ detail: "no" }, 403));
  await lost;
  expect(query.client.getQueryData(key)).toBe(before);
  expect(query.client.getQueryState(key)?.status).toBe("error");
});

it("a project that is gone has nothing waiting, and none is read for no project", async () => {
  asked.find((one) => one.what === "inbox")!.answer({ detail: "unknown project" }, 404);
  await quiet();
  expect(query.client.getQueryData(["inbox", "shop"])).toEqual([]);
  stops.push(new QueryObserver(query.client, workspace.workspaceQueries(null)[1] as never).subscribe(() => undefined));
  await quiet();
  expect(query.client.getQueryData(["inbox", null])).toEqual([]);
  expect(asked.filter((one) => one.what === "inbox").length).toBe(1);
});

it("the five answers are shown together, and what is there stays until the next five have come", () => {
  const one = (data: unknown, more = {}) => ({ data, error: null, isFetching: false, dataUpdatedAt: 10, ...more });
  const five = (word: string, more: Record<string, unknown>[] = []) => [{ projects: [], project_id: word, snapshot: null }, [], [], { canvases: [word] }, []].map((data, i) => one(data, more[i])) as unknown as Parameters<ReturnType<typeof workspace.together>>[0];
  const show = workspace.together(5);
  expect(show(five("a", [{}, {}, {}, { data: undefined, isFetching: true }]))).toMatchObject({ ws: null, failed: null });
  const first = show(five("a"));
  expect(first).toMatchObject({ ws: { snap: { project_id: "a" }, state: { canvases: ["a"] } }, failed: null, tick: 10 });
  expect(show(five("b", [{ isFetching: true }]))).toBe(first); // the canvases came, the runs did not yet
  const lost = show(five("b", [{ error: new Error("no answer") }]));
  expect(lost).toMatchObject({ ws: { state: { canvases: ["b"] } }, failed: "no answer" });
  expect(show(five("b", [{ isFetching: true }]))).toBe(lost); // it is asked again: the word does not come and go
  expect(show(five("b"))).toMatchObject({ failed: null });
  expect(workspace.together(20)(five("a"))).toMatchObject({ ws: null }); // read before the window came to this project
});

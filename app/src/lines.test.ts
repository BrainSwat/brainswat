import { beforeAll, describe, expect, it, vi } from "vitest";
import { changes, type Change, type Kind } from "./flow";
import type { Line } from "./Lines";
import { edgePath, markSpot, pointOn } from "./sequence";
import type { InboxItem, Run, Task } from "./types";

vi.stubGlobal("localStorage", { getItem: () => "en", setItem: () => undefined });
vi.stubGlobal("window", { addEventListener: () => undefined });
let cards: typeof import("./Cards");
let lines: typeof import("./Lines");
let marks: typeof import("./Marks");
let scan: typeof import("./Scan");
let stages: typeof import("./stages");
beforeAll(async () => {
  cards = await import("./Cards");
  lines = await import("./Lines");
  marks = await import("./Marks");
  scan = await import("./Scan");
  stages = await import("./stages");
});

const task = (id: string, more: Partial<Task> = {}): Task => ({ task_id: id, run_id: "r", title: id, status: "RUNNING", target_agent: "x", attempt_no: 1, updated_at: "", dispatcher: "p", ...more });
const run = { run_id: "r", title: "Shop", status: "ACTIVE", started_at: "", owner_brain_id: "p", tasks: [] } as Run;
const change = (kind: Kind, id: string | null, more: Partial<Task> = {}): Change => ({ key: `${id}:${kind}`, kind, agent: id ? "x" : null, task: id ? task(id, more) : null, run });

describe("a mark on a line", () => {
  const [a, b] = [{ x: 0, y: 0, w: 264, h: 180 }, { x: 400, y: 240, w: 264, h: 180 }];
  const d = edgePath(a, b);
  it("starts and ends at the cards", () => {
    expect([pointOn(d, 0), pointOn(d, 1)]).toMatchObject([{ x: 264, y: 90 }, { x: 400, y: 330 }]);
  });
  it("stands in the middle, moves along when something is there, and gives up when there is no room", () => {
    const size = { w: 22, h: 22 };
    expect(markSpot(d, size, [a, b])).toMatchObject({ x: 332, y: 210 });
    const there = { x: 320, y: 195, w: 30, h: 30 };
    const moved = markSpot(d, size, [a, b, there])!;
    expect(moved.y < 195 - 11 || moved.y > 225 + 11).toBe(true);
    expect(markSpot(d, size, [{ x: 0, y: 0, w: 1000, h: 1000 }])).toBeNull();
  });
});

describe("which line an event runs along", () => {
  const give = (planner: string): Line => ({ id: planner, d: "", kind: "give", agent: "x", planner, state: { is: "rest", n: 0 } });
  const project: Line = { ...give("p"), kind: "project" };
  it("a task runs from the orchestrator that gave it, never from one that did not", () => {
    expect([give("p"), give("q"), project].map((l) => lines.runsAlong(l, change("handover", "a")))).toEqual([true, false, false]);
    expect(lines.runsAlong(give("p"), change("handover", "a", { dispatcher: "operator" }))).toBe(false);
  });
  it("what is merged runs to the project, what is handed in to the batch's orchestrator", () => {
    expect([give("p"), project].map((l) => lines.runsAlong(l, change("merged", "a")))).toEqual([false, true]);
    expect([give("p"), give("q")].map((l) => lines.runsAlong(l, change("handin", "a", { dispatcher: "operator" })))).toEqual([true, false]);
  });
});

describe("the mark on a line", () => {
  const bad = (kind: Line["kind"]): Line => ({ id: "l", d: "", kind, agent: "x", state: { is: "bad", n: 1 } });
  it("a task that failed has one, a command that failed on an environment has none", () => {
    expect(lines.lookOf(bad("project"))?.glyph).toBeTruthy();
    expect(lines.lookOf(bad("other"))).toBeNull();
  });
});

describe("what a screen reader is told", () => {
  const ask = (id: string, kind = "review"): InboxItem => ({ kind, run_id: "r", task_id: id, task_title: id, actions: [] });
  it("what ended and what waits for the operator, never a step on the way", () => {
    expect(lines.spoken([change("handover", "a"), change("handin", "b")], [])).toBe("");
    expect(lines.spoken([change("merged", "a")], [ask("b")])).toBe("“b” waits for your approval. “a” is merged");
  });
  it("a failure the operator is asked about once, and many things in one sentence", () => {
    expect(lines.spoken([change("failed", "a")], [ask("a", "failed_exhausted")])).toBe("“a” failed");
    // One sentence for a task, and the latest: not three rounds, and not "goes again" beside "failed".
    expect(lines.spoken([change("retry", "a"), change("retry", "b"), change("retry", "a"), change("failed", "a")], [])).toBe("“b” failed its checks and goes again. “a” failed");
    expect(lines.spoken(["a", "b", "c", "d", "e"].map((id) => change("merged", id)), [])).toBe("“a” is merged. “b” is merged. “c” is merged. 2 more");
  });
});

it("says how long something takes, and nothing below zero when the clocks differ", () => {
  const at = Date.parse("2026-12-24T10:00:00Z");
  const after = (sec: number) => marks.elapsed("2026-12-24T10:00:00Z", at + sec * 1000);
  expect([after(-4), after(9), after(754), after(3661)]).toEqual(["0:00", "0:09", "12:34", "1:01:01"]);
});

it("says a state in words: who reviews, which check, whose decision", () => {
  const say = (is: "review" | "check" | "asks", mine = false, more = {}) => stages.stateWords({ is, step: 2, mood: "run", mine }, more);
  expect([say("review"), say("review", false, { reviewed: true }), say("review", true)]).toEqual(["Waits for review", "In review", "Needs your OK"]);
  expect([say("check"), say("check", false, { checked: { index: 2, total: 3 } })]).toEqual(["Checking", "Checking 2/3"]);
  expect([say("asks"), say("asks", true)]).toEqual(["Orchestrator decides", "You decide"]);
});

it("keeps a time short where there is little room: the hour today, the date of another day", async () => {
  const { clock, shortClock } = await import("./i18n");
  const now = new Date(), before = new Date(now.getTime() - 3 * 86_400_000);
  expect(shortClock(now.toISOString())).toBe(clock(now.toISOString()));
  expect(shortClock(before.toISOString())).not.toContain(":");
  expect(clock(before.toISOString()).startsWith(shortClock(before.toISOString()))).toBe(true);
  expect(shortClock(null)).toBe("");
});

describe("the light band", () => {
  it("only sweeps for hand-in, merge, done, failure and stop, never for starting a merge", () => {
    const mood = (kind: Kind) => stages.scanMood(change(kind, "a"));
    expect((["handin", "merged", "kept", "failed", "stopped"] as Kind[]).map(mood)).toEqual(["review", "ok", "ok", "bad", "bad"]);
    for (const quiet of ["handover", "back", "retry", "cancelled", "undone", "batchDone", "batchStopped", "batchPaused"] as Kind[]) {
      expect(mood(quiet)).toBeNull();
    }
    const merging = changes([{ ...run, tasks: [task("a", { status: "IN_REVIEW" })] }], [{ ...run, tasks: [task("a", { status: "MERGE_VERIFYING" })] }]);
    expect(merging.map(stages.scanMood).filter(Boolean)).toEqual([]);
  });

  it("skips what was already there on mount, on a new scope, or while hidden, and sweeps twice for two changes", () => {
    const handin = change("handin", "a"), merged = change("merged", "a"), retry = change("retry", "a");
    // Already present at mount: silent on mount and while it stays.
    const mounted = scan.nextScan(null, { drawn: [handin], shown: "a", scope: "p1:c1" });
    expect(mounted.play).toBeNull();
    expect(scan.nextScan(mounted, { drawn: [handin], shown: "a", scope: "p1:c1" }).play).toBeNull();
    // Switching conversation or project scope does not replay what is already in drawn.
    const switched = scan.nextScan(mounted, { drawn: [handin], shown: "a", scope: "p1:c2" });
    expect(switched.play).toBeNull();
    expect(scan.nextScan(switched, { drawn: [handin], shown: "a", scope: "p2:c1" }).play).toBeNull();
    // Hidden (covered canvas or page away): silent while hidden and does not replay once revealed.
    const away = scan.nextScan(switched, { drawn: [handin, merged], shown: "a", scope: "p1:c2", hidden: true });
    expect(away.play).toBeNull();
    expect(scan.nextScan(away, { drawn: [handin, merged], shown: "a", scope: "p1:c2", hidden: false }).play).toBeNull();
    // Same row gets hand-in then merge: sweeps twice with distinct keys, undisturbed by non-scanning changes.
    const idle = scan.nextScan(null, { drawn: [], shown: "a", scope: "p1:c1" });
    const first = scan.nextScan(idle, { drawn: [handin], shown: "a", scope: "p1:c1" });
    expect(first.play).toEqual({ key: handin.key, mood: "review" });
    const kept = scan.nextScan(first, { drawn: [handin, retry], shown: "a", scope: "p1:c1" });
    expect(kept.play).toEqual({ key: handin.key, mood: "review" });
    const second = scan.nextScan(kept, { drawn: [handin, retry, merged], shown: "a", scope: "p1:c1" });
    expect(second.play).toEqual({ key: merged.key, mood: "ok" });
  });

  it("on a card, sweeps only the task shown before or after the change", () => {
    const told = (id: string, mood: "run" | "bad" = "run") => ({ task: task(id), phase: { is: mood === "bad" ? "failed" as const : "work" as const, step: 1, mood, mine: false } });
    expect(cards.cardTask({ main: told("a"), does: null, trouble: null })).toBe("a");
    expect(cards.cardTask({ main: told("a"), does: "review", trouble: null })).toBeNull();
    expect(cards.cardTask({ main: null, does: null, trouble: null, ended: change("merged", "a") })).toBe("a");

    // Showing "a"; reading 2 merges "a" and immediately switches the card to "b" (Render A before useEvents, Render B with drawn).
    const r1 = [run], r2 = [run], r3 = [run], r4 = [run];
    const s0 = scan.nextScan(null, { drawn: [], shown: "a", scope: "p1", reading: r1 });
    const s1a = scan.nextScan(s0, { drawn: [], shown: "b", scope: "p1", reading: r2 });
    const s1b = scan.nextScan(s1a, { drawn: [change("merged", "a")], shown: "b", scope: "p1", reading: r2 });
    expect(s1b.play).toEqual({ key: "a:merged", mood: "ok" });
    // Re-rendering while the band is still in drawn keeps it alive instead of cutting it off.
    expect(scan.nextScan(s1b, { drawn: [change("merged", "a")], shown: "b", scope: "p1", reading: r2 }).play).toEqual({ key: "a:merged", mood: "ok" });
    // Reading 3: still showing "b", unseen task "c" fails in the background — card stays quiet.
    const s2a = scan.nextScan(s1b, { drawn: [], shown: "b", scope: "p1", reading: r3 });
    const s2b = scan.nextScan(s2a, { drawn: [change("failed", "c")], shown: "b", scope: "p1", reading: r3 });
    expect(s2b.play).toBeNull();
    // Reading 4: task "d" fails and becomes what the card shows after the change — card sweeps red.
    const s3a = scan.nextScan(s2b, { drawn: [], shown: "d", scope: "p1", reading: r4 });
    const s3b = scan.nextScan(s3a, { drawn: [change("failed", "d")], shown: "d", scope: "p1", reading: r4 });
    expect(s3b.play).toEqual({ key: "d:failed", mood: "bad" });
  });
});

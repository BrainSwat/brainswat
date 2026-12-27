import { describe, expect, it, vi } from "vitest";
import { byOurClock, changed, commandName, cutOff, endedOtherwise, envKind, envLine, envState, envWhere, formOf, found, foundWhere, isComplete, isHere, notYet, onCard, putOn, runners, toEnv, usedBy, waitsFor, withNew } from "./env";
import type { Entity, EnvCommand } from "./types";

vi.hoisted(() => Object.assign(globalThis, { localStorage: { getItem: () => "en" }, navigator: { language: "en", userAgent: "", platform: "" } }));

const nodes = [{ node_id: "home", is_embedded: true }, { node_id: "lab", is_embedded: false }, { node_id: "laptop", is_embedded: false, tailnet: true }];
const env = (more: Partial<Entity> = {}): Entity => ({ id: "e", kind: "env", name: "x", env_type: "ssh", host: "me@box", ...more });
const at = "2026-12-24T10:00:00Z", later = "2026-12-24T11:00:00Z";

describe("can it be used", () => {
  it("a login that is refused is a problem, whatever `state` says, with its reason", () => {
    for (const state of ["IDLE", "FAULT"]) {
      const said = envState({ state, ssh_auth_ok: false, last_probed_at: at, detail: "[via home] TCP box:22 is reachable · ⚠️ SSH key authentication failed (me@box: Permission denied)" });
      expect(said).toEqual({ tone: "wait", text: "Answers, but login fails", why: "SSH key authentication failed (me@box: Permission denied)" });
    }
    expect(envState({ state: "IDLE", ssh_auth_ok: null, last_probed_at: at }).tone).toBe("ok"); // not tried: no container has a login
    expect(envState({ state: "IDLE", ssh_auth_ok: true, last_probed_at: at }).tone).toBe("ok");
    expect([envState(undefined).tone, envState({ state: "IDLE" }).tone]).toEqual(["idle", "idle"]); // nobody checked it
    expect(envState({ state: "FAULT", last_probed_at: at, detail: "[via home] refused" })).toMatchObject({ text: "Cannot be reached", why: "refused" });
  });
  it("a check without an answer in time says nothing about the environment", () => {
    const state = (last_probed_at?: string, ok = true) => ({ inventory: { envs: [env({ status: { state: ok ? "IDLE" : "FAULT", last_probed_at } })] } });
    expect(found("e", { probe: { ok: false, last_probed_at: later }, state: state(at) })).toBeNull();
    expect(found("e", { probe: { ok: false }, state: state(at) })).toBeNull();
    expect(found("e", { probe: { ok: false }, state: state() })).toBeNull();
    expect(found("e", { probe: { ok: false, last_probed_at: later } })).toBeNull();
    expect(found("e", { probe: { ok: false, last_probed_at: later }, state: state(later, false) })?.text).toBe("Cannot be reached");
    expect(found("e", { probe: { ok: true, last_probed_at: later }, state: state(later) })?.tone).toBe("ok");
  });
});

describe("what it is and where it runs", () => {
  it("names an older type instead of calling it SSH", () => {
    expect(envWhere(env({ port: 2222 }), nodes)).toBe("SSH · me@box:2222");
    expect(envWhere(env({ env_type: "local", host: "localhost" }), nodes)).toBe("This computer");
    expect(envWhere(env({ env_type: "local", worker_node_id: "home" }), nodes)).toBe("This computer");
    expect(envWhere(env({ env_type: "local", worker_node_id: "lab" }), nodes)).toBe("Computer lab");
    expect(["tailscale", "k8s", "cloud_sandbox", "new_one"].map((env_type) => envKind({ env_type }, nodes))).toEqual(["Tailscale", "Kubernetes", "Cloud sandbox", "new_one"]);
  });
  it("this computer is one choice, however it is stored", () => {
    expect(["", undefined, "broker-local", "home", "lab"].map((id) => isHere(id, nodes))).toEqual([true, true, true, true, false]);
    for (const bound of ["", "home", "broker-local", "lab"]) expect(runners(bound, nodes).map((r) => r.id)).toEqual(["lab", "laptop"]);
    expect(runners("old", nodes)).toContainEqual({ id: "old", gone: true }); // the binding is still to be seen
  });
  it("an agent on a joined computer reaches only what that computer runs itself", () => {
    expect(cutOff("laptop", env(), nodes)).toBe("laptop");
    expect(cutOff("laptop", env({ worker_node_id: "lab" }), nodes)).toBe("laptop");
    expect(cutOff("laptop", env({ worker_node_id: "laptop" }), nodes)).toBeNull();
    expect([cutOff("lab", env(), nodes), cutOff("home", env(), nodes), cutOff(undefined, env(), nodes)]).toEqual([null, null, null]);
  });
});

describe("saving", () => {
  it("writes only what was changed", () => {
    const stored = [env({ worker_node_id: "lab" }), env({ worker_node_id: "home" }), env({ worker_node_id: "broker-local" }), env({ worker_node_id: "old", port: 2222 }), { id: "e", kind: "env", name: "x", env_type: "local" }];
    for (const one of stored) expect(changed(formOf(one), formOf(one))).toEqual({});
    const start = formOf(stored[3]!);
    expect(changed(start, { ...start, name: " y ", host: "me@other:2222" })).toEqual({ name: "y", host: "me@other" });
    expect(changed(start, { ...start, worker_node_id: "" })).toEqual({ worker_node_id: "" });
    expect(start.host).toBe("me@box:2222");
    expect(changed(start, { ...start, host: "me@box" })).toEqual({ port: null });
    expect(changed(start, { ...start, host: "me@box:22" })).toEqual({ port: 22 });
    expect(toEnv(formOf({ host: "me@fe80::1" }))).toMatchObject({ host: "me@fe80::1", port: null });
  });
  it("one of an older type can be saved, and keeps its type", () => {
    for (const env_type of ["local", "tailscale", "k8s", "cloud_sandbox"]) {
      const start = formOf({ name: "x", env_type });
      expect(isComplete(start)).toBe(true);
      expect(changed(start, { ...start, work_dir: "/srv" })).toEqual({ work_dir: "/srv" });
    }
    expect([isComplete(formOf({})), isComplete(formOf({ host: "box" })), isComplete(formOf({ env_type: "docker" })), isComplete(formOf({ env_type: "wsl" }))]).toEqual([false, true, false, true]);
    expect(toEnv(formOf({ env_type: "wsl" })).name).toBe("WSL");
    expect(toEnv(formOf({ credential_ref: "box" })).name).toBe("box");
  });
});

describe("what is found, and where it is used", () => {
  const ssh = { env_type: "ssh", name: "lab", credential_ref: "lab", host: "me@lab", port: 2222 };
  it("what is in the list already is not offered again, unless it is there from another computer", () => {
    const [ubuntu, db] = [{ env_type: "wsl", name: "Ubuntu", host: "Ubuntu", default: true }, { env_type: "docker", name: "db", host: "db", image: "postgres" }];
    const left = (...envs: Entity[]) => notYet([ssh, ubuntu, db], envs, nodes).map((f) => f.name);
    expect(left()).toEqual(["lab", "Ubuntu", "db"]);
    expect(left(env({ host: "", credential_ref: "lab" }), env({ env_type: "wsl", host: "" }), env({ env_type: "docker", host: "db" }))).toEqual([]);
    expect(left(env({ host: "me@lab", port: 2222 }))).toEqual(["Ubuntu", "db"]);
    expect(left(env({ host: "me@lab", port: 2222, worker_node_id: "lab" }), env({ env_type: "docker", host: "other" }))).toEqual(["lab", "Ubuntu", "db"]);
    expect([ssh, ubuntu, db, { ...ssh, host: "" }].map(foundWhere)).toEqual(["me@lab:2222", "The default distribution", "postgres · running", "Its address is in the SSH configuration"]);
  });
  it("it is used in the projects whose canvas has it, not in those that only share an old canvas", () => {
    const canvas = (id: string, ...cards: string[]) => ({ id, name: `Canvas ${id}`, edges: [], cards: cards.map((entity_id) => ({ entity_id, kind: "x", x: 0, y: 0 })) });
    const state = { project_canvas: { shop: "a", docs: "b" }, inventory: { projects: ["shop", "docs"].map((p) => ({ id: `dir-${p}`, kind: "project", name: p.toUpperCase(), project_id: p })) },
      canvases: [canvas("a", "dir-shop", "e"), canvas("b", "dir-docs"), canvas("c", "dir-docs", "e")] };
    expect(usedBy(state, "e")).toEqual([{ project: "shop", name: "SHOP" }, { project: null, name: "Canvas c" }]);
    expect(usedBy(state, "other")).toEqual([]);
  });
  it("says its address below its name, or how it is where that is the same word", () => {
    expect(envLine(env({ name: "Lab", host: "me@lab", port: 2222 }))).toBe("me@lab:2222");
    expect(envLine(env({ name: "db", host: "db", status: { state: "IDLE", last_probed_at: "2026-12-26T08:00:00Z" } as Entity["status"] }))).toBe("Reachable");
  });
  it("goes on the canvas below what stands there, and only those who were chosen may run commands in it", () => {
    const card = (entity_id: string, kind: string, y: number) => ({ entity_id, kind, x: kind === "agent" ? 0 : 400, y });
    const state = { project_canvas: { shop: "a" }, _computed: { revision: 1 }, inventory: { projects: [{ id: "dir", kind: "project", name: "Shop", project_id: "shop" }], envs: [env({ id: "env-lab" })] },
      canvases: [{ id: "a", name: "a", cards: [card("dir", "project", 40), card("codex", "agent", 900), card("agy", "agent", 0)], edges: [] }] };
    const id = withNew(state, formOf({ env_type: "ssh", name: "Lab", host: "me@lab", port: 2222 }));
    expect([id, state.inventory.envs.at(-1)]).toEqual(["env-lab-2", expect.objectContaining({ kind: "env", name: "Lab", host: "me@lab", port: 2222 })]);
    putOn(state, "shop", id, []);
    const [canvas] = state.canvases;
    expect([canvas!.cards.at(-1), canvas!.edges]).toEqual([expect.objectContaining({ entity_id: id, kind: "env", x: 400, y: 280 }), []]);
    putOn(state, "shop", id, ["codex"]);
    expect([canvas!.cards.length, canvas!.edges]).toEqual([4, [expect.objectContaining({ source: "codex", target: id, permission: "exec" })]]);
  });
});

describe("what runs there", () => {
  let n = 0;
  const now = Date.parse(at);
  const ago = (sec: number) => new Date(now - sec * 1000).toISOString();
  const command = (more: Partial<EnvCommand> = {}): EnvCommand => ({ id: String(n += 1), env_id: "e", project_id: "shop", task_id: "t", task_title: "Task", agent_id: "a", op: "exec", description: "", files: null,
    state: "running", alone: false, stands: false, exit_code: null, asked_at: ago(60), began_at: ago(60), ended_at: null, ...more });
  const ended = (sec: number, more: Partial<EnvCommand> = {}) => command({ state: "ok", ended_at: ago(sec), exit_code: 0, ...more });
  const shown = (commands: EnvCommand[]) => onCard(commands, now).rows.map((c) => c.description);

  it("is named by the agent, a transfer by what it carries", () => {
    const named = (more: Partial<EnvCommand>) => commandName(command(more), "Codex");
    expect([named({ description: "run the tests" }), named({}), named({ op: null })]).toEqual(["run the tests", "Running a command", "Codex"]);
    expect([null, 0, 1, 12].map((files) => named({ op: "sync", files }))).toEqual(["Uploading files", "No file has changed", "Uploading 1 file", "Uploading 12 files"]);
    expect(named({ op: "download", files: 3 })).toBe("Fetching 3 files");
  });
  it("the card shows what runs, what went wrong and what waits, the oldest of each first, and never more than fits", () => {
    const [second, first] = [command({ description: "second" }), command({ description: "first" })];
    const failed = ended(9999, { description: "failed", state: "failed", stands: true });
    const seen = ended(1, { description: "seen", state: "failed" });
    const waits = command({ description: "waits", state: "waiting" });
    expect(shown([waits, second, first, seen, failed])).toEqual(["first", "second", "failed", "waits"]);
    const many = onCard([waits, waits, second, first, failed], now);
    expect([many.rows.map((c) => c.description), many.more]).toEqual([["first", "second", "failed"], 2]);
  });
  it("a success stays for a moment, and only while nothing else is there", () => {
    const just = ended(3, { description: "just" });
    expect(shown([just])).toEqual(["just"]);
    expect(shown([command({ description: "next" }), just])).toEqual(["next"]);
    expect(shown([ended(6)])).toEqual([]);
    expect(shown([just, ended(1, { state: "nothing", description: "later" })])).toEqual([]); // the latest found nothing: no news for the card
  });
  it("says for whom it waits", () => {
    const say = (c: EnvCommand, running: EnvCommand[]) => waitsFor(c, running, (r) => r.description);
    expect(say(command(), [command({ alone: true, description: "speed test" })])).toBe("waits for “speed test”");
    expect(say(command({ alone: true }), [command()])).toBe("runs alone, once all others have ended");
    expect(say(command(), [command()])).toBe("waits for those before it");
  });
  it("a search that found nothing is no failure and no success", () => {
    expect((["ok", "failed", "nothing", "not_run", "lost"] as const).map(endedOtherwise)).toEqual([undefined, undefined, "Returned 1", "Did not run", "No result came"]);
  });
  it("its times are those of this computer, and the same answer gives the same times", () => {
    vi.useFakeTimers({ now });
    const told = { ...command(), asked_at: 1000, began_at: 1002, ended_at: null };
    const [first] = byOurClock({ now: 1010.2, commands: [told] });
    expect([first!.asked_at, first!.began_at, first!.ended_at]).toEqual([ago(10), ago(8), null]);
    vi.advanceTimersByTime(4000);
    expect(byOurClock({ now: 1014.1, commands: [told] })).toEqual([first]);
    vi.useRealTimers();
  });
});

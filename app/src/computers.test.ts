// What the cards of the page "Computers" make of the server's record and of the list of programs.
import { QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeAll, expect, it, vi } from "vitest";
import type { Activity } from "./activity";
import type { MachineNode, Team, Tool, Worker } from "./types";

let page: typeof import("./AgentCard"), query: typeof import("./query"), activity: typeof import("./activity");
beforeAll(async () => {
  Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" }, location: { search: "", pathname: "/", hash: "" } });
  vi.resetModules();
  [page, query, activity] = await Promise.all([import("./AgentCard"), import("./query"), import("./activity")]);
});

const program = (more: Partial<Tool> = {}): Tool => ({ name: "Codex CLI / SDK", executor_type: "codex", binary: "codex", version: null, available: false, install_command: "npm install -g codex", update_command: "codex update", ...more });
const there = program({ version: "codex-cli 0.181.2", available: true, login_state: "logged_in" });
const computer = (more: Partial<MachineNode> = {}) => ({ node_id: "pc", node_status: "ONLINE", host_os: "linux", is_embedded: true, executors: [], configured_executors: [], discovered_tools: [], worker_capabilities: ["worker.parallel_install"], ...more }) as unknown as MachineNode;
const record = (more: Partial<Activity> = {}): Activity => ({ id: "diag:1", key: "install:pc:codex", kind: "install", project_id: null, node_id: "pc", agent_id: null, subject: "codex", from: null, to: null, state: "running", step: null,
  percent: null, bytes: null, total: null, rate: null, started_at: new Date().toISOString(), updated_at: new Date().toISOString(), ended_at: null, error: null, can_cancel: false, can_retry: false, ...more });
const draw = (what: ReactNode, records: Activity[] = []): string => {
  query.client.setQueryData(activity.activitiesQuery.queryKey, records);
  return renderToStaticMarkup(createElement(QueryClientProvider, { client: query.client }, what)).replace(/&#x27;/g, "'");
};
const refresh = async () => undefined;
const spare = (records: Activity[], node = computer(), tool = program()) => draw(createElement(page.Spare, { node, tool, refresh }), records);
const card = (more: Partial<Parameters<typeof page.AgentCard>[0]> = {}, records: Activity[] = []) => draw(createElement(page.AgentCard, { node: computer(), tool: there, projectId: "shop", refresh, ...more }), records);
const worker = (more: Partial<Worker>) => computer({ executors: [{ agent_id: "a1", node_id: "pc", executor_type: "codex", ...more } as unknown as Worker] });

it("an installation shows the share where the total is known, and the time where it is not", () => {
  expect(spare([])).toContain('aria-label="Install Codex"');
  const share = spare([record({ step: "node", percent: 42.7 })]);
  expect(share).toContain("42%");
  expect(share).not.toContain('aria-label="Install Codex"');
  expect(spare([record()])).toMatch(/Installing · <time class="since"/);
});

it("it counts as installed only once the computer has found the program", () => {
  const done = record({ state: "done", ended_at: new Date().toISOString() });
  expect(spare([done])).toContain("Installed; checking");
  expect(card({}, [done])).not.toContain("checking");
});

it("a failure gives the reason and another try; found in the meantime, it is no failure any more", () => {
  const lost = record({ state: "failed", error: { code: "failed", message: "missing_prerequisite: npm not on PATH" } });
  expect(spare([lost])).toMatch(/Not installed.*role="alert".*Node\.js.*Try again/);
  expect(card({}, [lost])).not.toContain('role="alert"');
  expect(card({}, [record({ ...lost, kind: "update" })])).toContain('role="alert"');
});

it("another installation is waited for only where the computer does one at a time", () => {
  const other = record({ id: "diag:2", key: "install:pc:agy", subject: "agy" });
  expect(spare([other])).not.toContain("aria-disabled");
  expect(spare([other], computer({ worker_capabilities: [] }))).toContain('aria-disabled="true"');
  expect(spare([record({ ...other, node_id: "far", key: "install:far:agy" })], computer({ worker_capabilities: [] }))).not.toContain("aria-disabled");
});

it("the card asks to join only while the team has not got it, and says first who is sent the code", () => {
  const node = worker({}), team = (present: string[]) => ({ present }) as unknown as Team;
  expect(card({ node, team: team(["a1"]) })).toContain("On the team");
  const set = computer({ configured_executors: [{ agent_id: "a1", executor_type: "codex" }] as unknown as MachineNode["configured_executors"] });
  expect(card({ node: set, team: team(["a1"]) })).toMatch(/^(?!.*On the team).*Starting/); // its computer does not run it yet
  expect(card({ node, team: team(["other"]) })).toMatch(/Not on the team.*Add it to the team/);
  for (const none of [undefined, team([])]) expect(card({ node, team: none })).toMatch(/^(?!.*Add it).*Ready/);
  const open = program({ name: "OpenCode (ACP)", executor_type: "acp", binary: "opencode", available: true, version: "2.6.7" });
  expect(card({ tool: open, team: team(["other"]) })).toMatch(/send the code to the model's provider.*Agree and add it/);
  expect(card({ node, team: team(["other"]), tool: { ...there, login_state: "logged_out" } })).toMatch(/^(?!.*Add it).*Not signed in/);
});

it("whose account it is stands there only when its command said so", () => {
  const account = { source: "codex app-server", auth_mode: "subscription", checked_at: "2026-12-26T06:00:00Z", windows: [{ name: "5h", remaining_percent: 82 }] };
  const known = card({ node: worker({ account: { ...account, identity: { email: "r***@example.com", plan: "plus" } } } as unknown as Partial<Worker>) });
  expect(known).toMatch(/r\*\*\*@example\.com.*Plus.*82% left/);
  const silent = card({ node: worker({ account } as unknown as Partial<Worker>) });
  expect(silent).toContain("Signed in");
  expect(silent).not.toContain("@");
});

it("what keeps an agent from working stands in the place of its state", () => {
  const node = computer({ configured_executors: [{ agent_id: "b1", executor_type: "acp", binary: "codebuddy" }] as unknown as MachineNode["configured_executors"],
    executors: [{ agent_id: "b1", executor_type: "acp", health: "DEGRADED", health_detail: "WorkBuddy has no credits left" }] as unknown as Worker[] });
  expect(card({ node, tool: program({ name: "WorkBuddy", executor_type: "acp", binary: "codebuddy", available: true, version: "2.1.9" }) })).toContain("No credits left");
});

it("two agents of one program share its card, another ACP agent does not", () => {
  const acp = (agent_id: string, binary: string) => ({ agent_id, executor_type: "acp", binary, command: [binary, "acp"] });
  const node = computer({ configured_executors: [{ agent_id: "a1", executor_type: "codex" }, { agent_id: "a2", executor_type: "codex" }, acp("o1", "opencode"), acp("b1", "codebuddy")] as unknown as MachineNode["configured_executors"] });
  expect(page.agentsWith(node, there)).toEqual(["a1", "a2"]);
  expect(page.agentsWith(node, program({ executor_type: "acp", binary: "opencode" }))).toEqual(["o1"]);
});

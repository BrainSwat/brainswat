// What the page says about an environment (a server, a container, WSL, a computer) and what it saves of one. No React.
import { T } from "./i18n";
import { canvasOf, freeId, link, slug } from "./links";
import type { Line } from "./model";
import type { Entity, EnvCommand, MachineNode, StudioState } from "./types";

type Nodes = Pick<MachineNode, "node_id" | "is_embedded" | "tailnet">[];
type Status = NonNullable<Entity["status"]>;

/* ---------------- which computer runs its commands ---------------- */

const embedded = (nodes: Nodes) => nodes.find((n) => n.is_embedded)?.node_id;
/** "This computer" is stored in three ways: as nothing, under its old name, and by its own ID. */
export const isHere = (id: string | undefined, nodes: Nodes): boolean => !id || id === "broker-local" || id === embedded(nodes);
/** The choices besides "this computer". A computer that is gone stays one while the environment is bound to it. */
export function runners(bound: string | undefined, nodes: Nodes): { id: string; gone: boolean }[] {
  const others = nodes.filter((n) => !n.is_embedded).map((n) => ({ id: n.node_id, gone: false }));
  return isHere(bound, nodes) || others.some((o) => o.id === bound) ? others : [...others, { id: bound!, gone: true }];
}
/** The computer an agent runs on, where that one was joined over Tailscale and does not run the commands of this environment
 *  itself: only the server could pass them on, and it does not do so for a joined computer. */
export function cutOff(agentNode: string | undefined, env: Entity, nodes: Nodes): string | null {
  const node = nodes.find((n) => n.node_id === agentNode);
  return node?.tailnet && env.worker_node_id !== node.node_id ? node.node_id : null;
}

/* ---------------- what it is ---------------- */

export const TYPES: [string, string, string][] = [["ssh", "服务器（SSH）", "Server (SSH)"], ["docker", "Docker 容器", "Docker container"], ["wsl", "WSL", "WSL"]];
/** One of the types that can be chosen here; the others come from the older page and stay what they are. */
export const isChoice = (type: string): boolean => TYPES.some(([t]) => t === type);
export function envKind(env: Pick<Entity, "env_type" | "worker_node_id">, nodes: Nodes): string {
  switch (env.env_type ?? "ssh") {
    case "ssh": return "SSH";
    case "docker": return "Docker";
    case "wsl": return "WSL";
    case "local": return isHere(env.worker_node_id, nodes) ? T("这台电脑", "This computer") : T(`电脑 ${env.worker_node_id}`, `Computer ${env.worker_node_id}`);
    case "tailscale": return "Tailscale";
    case "k8s": return "Kubernetes";
    case "cloud_sandbox": return T("云端沙箱", "Cloud sandbox");
    default: return env.env_type!;
  }
}
/** Its type in one word, for a small label beside its name. */
export const envTag = (env: Pick<Entity, "env_type" | "worker_node_id">, nodes: Nodes): string =>
  (env.env_type ?? "ssh") === "ssh" ? T("服务器", "Server") : env.env_type === "docker" ? T("容器", "Container") : envKind(env, nodes);
/** Its address as it is typed: `me@box:2222`. */
export const addressOf = (env: Pick<Entity, "host" | "port">): string => (env.host && env.port && env.port !== 22 ? `${env.host}:${env.port}` : env.host ?? "");
/** What stands below its name: its address, or how it is where that only says the name again, as for a container. */
export const envLine = (env: Pick<Entity, "name" | "host" | "port" | "status">, from = ""): string => [addressOf(env) !== env.name && addressOf(env), from].filter(Boolean).join(" · ") || envState(env.status).text;
export const envWhere = (env: Entity, nodes: Nodes): string => [envKind(env, nodes), env.env_type !== "local" && addressOf(env)].filter(Boolean).join(" · ");

/* ---------------- what was found on this computer ---------------- */

export interface FoundEnv { env_type: string; name: string; host: string; port?: number | null; credential_ref?: string; image?: string; default?: boolean }
/** Those that are not in the list yet. */
export const notYet = (found: FoundEnv[], envs: Entity[], nodes: Nodes): FoundEnv[] => {
  const here = envs.filter((e) => isHere(e.worker_node_id, nodes));
  const same = (f: FoundEnv) => (e: Entity) => (e.env_type ?? "ssh") === f.env_type && (f.env_type === "ssh"
    ? e.credential_ref === f.credential_ref || (f.host !== "" && addressOf(e) === addressOf(f)) : (e.host || (f.default && f.name)) === f.host);
  return found.filter((f) => !here.some(same(f)));
};
export const foundWhere = (f: FoundEnv): string => (f.env_type === "ssh" ? addressOf(f) || T("地址在 SSH 配置里", "Its address is in the SSH configuration")
  : f.env_type === "docker" ? [f.image, T("运行中", "running")].filter(Boolean).join(" · ") : f.default ? T("默认的发行版", "The default distribution") : T("Linux 发行版", "Linux distribution"));

/** The projects whose canvas has it; `project` is null for a canvas of the older page that belongs to none. */
export function usedBy(state: Pick<StudioState, "canvases" | "inventory" | "project_canvas">, id: string): { project: string | null; name: string }[] {
  return state.canvases.filter((c) => c.cards.some((x) => x.entity_id === id)).flatMap((canvas): { project: string | null; name: string }[] => {
    const projects = (state.inventory.projects ?? []).filter((p) => p.project_id && state.project_canvas?.[p.project_id] === canvas.id);
    return projects.length ? projects.map((p) => ({ project: p.project_id!, name: p.name })) : [{ project: null, name: canvas.name }];
  });
}

/* ---------------- can it be used ---------------- */

/** `ssh_auth_ok` is only false where the computer answered, so it goes before what `state` says. */
export function envState(st: Status | undefined): Line {
  const why = (st?.detail ?? "").replace(/^\[via [^\]]*\]\s*/, "");
  if (!st?.last_probed_at) return { tone: "idle", text: T("还没有检查过", "Not checked yet") };
  if (st.ssh_auth_ok === false) return { tone: "wait", text: T("有回应，但登录不了", "Answers, but login fails"), why: why.split("⚠️").at(-1)!.trim() };
  if (st.state === "FAULT") return { tone: "wait", text: T("连不上", "Cannot be reached"), why };
  return { tone: "ok", text: T("能连上", "Reachable") };
}

export interface Checked { probe: { ok: boolean; detail?: string; last_probed_at?: string }; state?: Pick<StudioState, "inventory"> }
/** What a check found, or `null` when nothing answered in time: then the server left the stored state as it was. */
export function found(id: string, { probe, state }: Checked): Line | null {
  const status = state?.inventory.envs?.find((e) => e.id === id)?.status;
  return status?.last_probed_at && (probe.ok || status.last_probed_at === probe.last_probed_at) ? envState(status) : null;
}

/* ---------------- what runs there ---------------- */

/** What the agent says a command does; a transfer needs no words of its own. */
export function commandName(c: Pick<EnvCommand, "op" | "description" | "files">, agent: string): string {
  const n = c.files, files = `${n} ${n === 1 ? "file" : "files"}`;
  if (c.op === null) return agent;
  if (c.op === "exec") return c.description || T("运行一条命令", "Running a command");
  if (n === 0) return T("文件没有变化", "No file has changed");
  if (c.op === "download") return n === null ? T("取回文件", "Fetching files") : T(`取回 ${n} 个文件`, `Fetching ${files}`);
  return n === null ? T("上传文件", "Uploading files") : T(`上传 ${n} 个文件`, `Uploading ${files}`);
}
/** Why it waits. */
export function waitsFor(c: EnvCommand, running: EnvCommand[], name: (c: EnvCommand) => string): string {
  const first = running.find((r) => r.alone);
  return first ? T(`等「${name(first)}」结束`, `waits for “${name(first)}”`) : c.alone ? T("等别的都结束，单独运行", "runs alone, once all others have ended") : T("等前面的", "waits for those before it");
}
/** How it ended, where that is neither a success nor a failure. */
export function endedOtherwise(state: EnvCommand["state"]): string | undefined {
  switch (state) {
    case "nothing": return T("返回 1", "Returned 1");
    case "not_run": return T("没有运行", "Did not run");
    case "lost": return T("没有等到结果", "No result came");
    default: return undefined;
  }
}

const ROWS = 4;
/** A success stays on the card this long, in milliseconds; then it is only in the list. */
export const FRESH = 5000;
/** What has ended, the latest first. */
export const lately = (commands: EnvCommand[]): EnvCommand[] => commands.filter((c) => c.ended_at).sort((a, b) => Date.parse(b.ended_at!) - Date.parse(a.ended_at!));
/** On the card: what runs, what went wrong, what waits for its turn; with none of these, for a moment, what has just gone well. */
export function onCard(commands: EnvCommand[], now = Date.now()): { rows: EnvCommand[]; more: number } {
  const old = [...commands].reverse(); // they come with the newest first
  const all = [...old.filter((c) => c.state === "running"), ...old.filter((c) => c.stands), ...old.filter((c) => c.state === "waiting")];
  if (!all.length) return { rows: lately(commands).slice(0, 1).filter((c) => c.state === "ok" && now - Date.parse(c.ended_at!) < FRESH), more: 0 };
  const rows = all.slice(0, all.length > ROWS ? ROWS - 1 : ROWS);
  return { rows, more: all.length - rows.length };
}
/** Its times by the clock of this computer, which is not always that of the server; in whole seconds, so that an answer that
 *  says the same is the same. */
export function byOurClock({ now, commands }: { now: number; commands: EnvCommand<number>[] }): EnvCommand[] {
  const ahead = Math.round(Date.now() / 1000 - now);
  const at = (sec: number) => new Date((sec + ahead) * 1000).toISOString(), maybe = (sec: number | null) => (sec === null ? null : at(sec));
  return commands.map((c) => ({ ...c, asked_at: at(c.asked_at), began_at: maybe(c.began_at), ended_at: maybe(c.ended_at) }));
}

/* ---------------- its settings ---------------- */

/** `host`: for a server with its port, as it is typed. */
export interface EnvForm { name: string; env_type: string; host: string; credential_ref: string; work_dir: string; worker_node_id: string; exclusive_only: boolean }
const typesHost = (type = "ssh") => !["docker", "wsl", "local"].includes(type);
export const formOf = (env: Partial<Entity>): EnvForm => ({
  name: env.name ?? "", env_type: env.env_type ?? "ssh", host: typesHost(env.env_type) ? addressOf(env) : env.host ?? "", credential_ref: env.credential_ref ?? "",
  work_dir: env.work_dir ?? "", worker_node_id: env.worker_node_id ?? "", exclusive_only: Boolean(env.exclusive_only),
});
export const toEnv = (f: EnvForm) => {
  const [, host, port] = (typesHost(f.env_type) && /^([^:]+):(\d{1,5})$/.exec(f.host.trim())) || [null, f.host.trim(), null];
  const [name, credential_ref] = [f.name.trim(), f.credential_ref.trim()];
  return { name: name || host || credential_ref || (f.env_type === "wsl" ? "WSL" : f.env_type), env_type: f.env_type, host, port: port ? Number(port) : null, credential_ref,
    work_dir: f.work_dir.trim(), worker_node_id: f.worker_node_id, exclusive_only: f.exclusive_only };
};
/** Only what was changed in the form: everything else stays as it is stored, also what the form does not show. */
export function changed(start: EnvForm, now: EnvForm): Partial<ReturnType<typeof toEnv>> {
  const before = toEnv(start);
  return Object.fromEntries(Object.entries(toEnv(now)).filter(([key, value]) => value !== before[key as keyof typeof before]));
}
/** What decides where a check goes and as whom. */
export const REACHES = ["env_type", "host", "port", "credential_ref", "worker_node_id"] as const;
/** An address is asked for where a new one needs it; one from the older page can be saved as it is. */
export const isComplete = (f: EnvForm): boolean => !isChoice(f.env_type) || f.env_type === "wsl" || Boolean(f.host.trim() || f.credential_ref.trim());

/** Adds one to the list and returns its ID. */
export function withNew(state: StudioState, form: EnvForm): string {
  const id = freeId(`env-${slug(form.name || form.host) || form.env_type}`, (state.inventory.envs ?? []).map((e) => e.id));
  state.inventory.envs = [...state.inventory.envs ?? [], { id, kind: "env", os: "linux", summary_hint: "", base_prompt: "", ...toEnv(form) }];
  return id;
}
/** Puts one on the project's canvas, below what stands there, and lets these agents run commands in it. */
export function putOn(state: StudioState, projectId: string, id: string, who: string[]): void {
  const canvas = canvasOf(state, projectId)!;
  if (!canvas.cards.some((c) => c.entity_id === id)) {
    const low = canvas.cards.filter((c) => c.kind !== "agent").sort((a, b) => b.y - a.y)[0]!;
    canvas.cards.push({ entity_id: id, kind: "env", x: low.x, y: low.y + 240, canvas_prompt_override: "" });
  }
  for (const agent of who) link(state, projectId, agent, id, "exec");
}

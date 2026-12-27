// Environments: servers, containers and WSL that agents may run commands in. There is one list of them for all projects (F97):
// the page "Connections" looks after it, a canvas picks from it.
import { queryOptions, useIsMutating, useQuery } from "@tanstack/react-query";
import { Box, Check, FolderClosed, Server, SquareTerminal, TriangleAlert } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { Desk } from "./Actions";
import { AgentMark, productOf } from "./Agent";
import { api, q } from "./api";
import { Menu, Select, Switch, Tip, sure } from "./controls";
import {
  REACHES, TYPES, changed, cutOff, envKind, envLine, envState, envTag, formOf, found, foundWhere, isChoice, isComplete, isHere, notYet, putOn, runners, toEnv, usedBy, withNew,
  type Checked, type EnvForm, type FoundEnv,
} from "./env";
import { EnvCommandList } from "./EnvCommands";
import { PHONE } from "./frame";
import { T, clock } from "./i18n";
import { Fine } from "./LinkCard";
import { drop, edgeOf, link } from "./links";
import type { Line } from "./model";
import { list } from "./placeText";
import { client, get, readNow, useNodes, useSnapshot } from "./query";
import { State } from "./State";
import type { Entity, MachineNode, Worker } from "./types";
import { Icon, useAct, useSay } from "./ui";
import { useWays } from "./ways";
import { canvasOf, editState, stateQuery } from "./workspace";

/* ---------------- the list ---------------- */

const foundQuery = queryOptions({ queryKey: ["envs-found"], queryFn: get<{ found: FoundEnv[]; docker: string | null }>("/api/live/envs/found"), staleTime: 20_000 });
const readState = () => readNow(stateQuery.queryKey);
const NONE: never[] = [];

/** The list, what was found besides, and the canvas that is open: `project` is null where there is none. */
export function useEnvs() {
  const state = useQuery(stateQuery).data, look = useQuery(foundQuery), nodes = useNodes(), workers = useSnapshot()?.workers ?? NONE;
  const { here, projects } = useWays();
  const board = state && here ? canvasOf(state, here) : null;
  const envs = state?.inventory.envs ?? NONE, agents = state?.inventory.agents ?? NONE;
  return {
    envs, nodes, workers, used: (id: string) => (state ? usedBy(state, id) : NONE), found: notYet(look.data?.found ?? NONE, envs, nodes), docker: look.data?.docker ?? null, looking: look.isFetching, failed: look.error?.message,
    again: () => readNow(foundQuery.queryKey), agents: board ? agents.filter((a) => board.cards.some((c) => c.entity_id === a.id)) : NONE,
    project: board && here ? { id: here, name: projects.find((p) => p.id === here)?.name ?? here, has: (id: string) => board.cards.some((c) => c.entity_id === id) } : null,
  };
}
export type Envs = ReturnType<typeof useEnvs>;

const asks = (id: string) => ["env-check", id];
/** The server looks, or the computer that connects to it; whoever shows it sees that. `now` is null when nobody answered in time: what was known stands. */
async function check(id: string): Promise<{ now: Line | null; detail: string }> {
  const answer = await client.getMutationCache().build(client, { mutationKey: asks(id), mutationFn: () => api<Checked>(`/api/envs/${q(id)}/probe`, "POST", {}) }).execute(undefined).finally(readState);
  return { now: found(id, answer), detail: (answer.probe.detail ?? "").replace(/^\[via [^\]]*\]\s*/, "") };
}
const useChecking = (id: string) => useIsMutating({ mutationKey: asks(id) }) > 0;
const noAnswer = () => T("这次检查没有等到回答。", "This check got no answer.");

/** Adds one to the list, and to the canvas of `on` with who may run commands there. Returns its ID. */
async function add(form: EnvForm, on?: { projectId: string; who: string[] }): Promise<string> {
  let id = "";
  await editState((s) => { id = withNew(s, form); if (on) putOn(s, on.projectId, id, on.who); });
  await readState();
  return id;
}
export const formOfFound = ({ env_type, name, host, port, credential_ref }: FoundEnv): EnvForm => formOf({ env_type, name, host, port, credential_ref });

/** Puts one on the canvas of the open project, a new one into the list first, and says how it went. */
export function usePlacing(project: Envs["project"]) {
  const { busy, act } = useAct();
  const say = useSay();
  return { busy, place: (env: Entity | EnvForm, who: string[]) => act(async () => {
    if (!project) return;
    const known = "id" in env ? env.id : null;
    if (known) await editState((s) => putOn(s, project.id, known, who));
    const id = known ?? await add(env as EnvForm, { projectId: project.id, who });
    if (known) await readState();
    const name = env.name || T("它", "It");
    const back = () => void act(async () => { await editState((s) => drop(s, project.id, id)); await readState(); });
    say(T(`${name} 加到画布了`, `${name} is on the canvas`), back);
    if (!known) void check(id).then(({ now }) => { if (now && now.tone !== "ok") say([now.text, now.why].filter(Boolean).join(T("：", ": ")), true); }, (err: Error) => say(err.message, true));
    return true as const;
  }) };
}

/* ---------------- its look ---------------- */

const PICTURE: Record<string, typeof Server> = { ssh: Server, docker: Box, wsl: SquareTerminal };
export function EnvIcon({ type = "ssh", size = 16 }: { type?: string; size?: number }) {
  const Drawn = PICTURE[type];
  return Drawn ? <Drawn size={size} aria-hidden="true" /> : <Icon name="machine" size={size} />;
}
export const EnvMark = ({ type }: { type?: string }) => <span className="mark place"><EnvIcon type={type} size={18} /></span>;

/** Who may run commands there: nobody before the operator says so. */
export function Who({ envs: { agents, workers, nodes }, env, who, set }: { envs: Envs; env: Partial<Entity>; who: string[]; set: (who: string[]) => void }) {
  if (!agents.length) return <p>{T("画布上还没有 Agent", "There is no agent on the canvas yet")}</p>;
  const all = agents.map((agent) => ({ agent, worker: workers.find((w) => w.agent_id === (agent.agent_id ?? agent.id)), away: cutOffAt(agent, env as Entity, workers, nodes) }));
  const kinds = all.map(({ agent, worker }) => productOf(agent, worker));
  const named = new Set(kinds).size < kinds.length; // two of a kind look the same
  return <div className="whos" role="group" aria-label={T("谁可以在这里运行命令", "Who may run commands here")}>{all.map(({ agent, worker, away }) => { const on = who.includes(agent.id);
    const says = away ? T(`${agent.name} 在 ${away} 上，用不了这个环境`, `${agent.name} runs on ${away} and cannot use this environment`) : on ? T(`${agent.name} 可以运行命令、传文件`, `${agent.name} may run commands and transfer files`) : T(`${agent.name} 不能用`, `${agent.name} may not use it`);
    return <Tip key={agent.id} text={says}><button type="button" aria-pressed={on} aria-label={agent.name} aria-disabled={away ? true : undefined} className={on ? "" : "grey"} onClick={() => { if (!away) set(on ? who.filter((id) => id !== agent.id) : [...who, agent.id]); }}>
      <span className="face"><AgentMark entity={agent} worker={worker} />{on && <i><Check size={10} strokeWidth={3.5} /></i>}</span>{named && <small>{agent.name}</small>}</button></Tip>; })}</div>;
}
/** The question that stands under one that is to be put on the canvas. */
export function Choose({ envs, env, fresh, busy, onPlace, children }: { envs: Envs; env: Partial<Entity>; /** It is not in the list yet. */ fresh?: boolean; busy: boolean; onPlace: (who: string[]) => void; children?: ReactNode }) {
  const [who, setWho] = useState<string[]>([]);
  return <div className="under"><small>{T("谁可以在这里运行命令", "Who may run commands here")}</small><Who envs={envs} env={env} who={who} set={setWho} />
    <div className="acts"><button type="button" className="pri" disabled={busy} onClick={() => onPlace(who)}>{!who.length ? T("先加上，暂时谁都不能用", "Add it; nobody may use it yet") : fresh ? T("连接并加到画布", "Connect and add to the canvas") : T("加到画布", "Add to the canvas")}</button>{children}</div></div>;
}

/* ---------------- its settings ---------------- */

/** `brief`: for a new one, the address and a name; what most never need is folded away. */
export function EnvFields({ start, nodes, busy, label, brief, onSave, before, children }: {
  start: EnvForm; nodes: MachineNode[]; busy: boolean; label: string; brief?: boolean; onSave: (form: EnvForm, change: ReturnType<typeof changed>) => Promise<true | undefined>;
  /** What else is asked, above the buttons. */ before?: (form: EnvForm) => ReactNode; children?: ReactNode;
}) {
  const [f, setF] = useState(start);
  const [saved, setSaved] = useState(start);
  const set = (patch: Partial<EnvForm>) => setF((now) => ({ ...now, ...patch }));
  const [ssh, local, older] = [f.env_type === "ssh", f.env_type === "local", !isChoice(f.env_type)];
  const others = runners(saved.worker_node_id, nodes);
  const here = isHere(saved.worker_node_id, nodes) ? saved.worker_node_id : ""; // stored as it was, unless another one is chosen
  const name = <label key="name">{T("名字", "Name")}<input type="text" maxLength={80} value={f.name} onChange={(e) => set({ name: e.target.value })} placeholder={brief ? T("不填就用地址", "The address, if you leave it empty") : f.host} /></label>;
  const address = !local && <label key="host">{ssh || older ? T("地址", "Address") : f.env_type === "docker" ? T("容器名", "Container name") : T("发行版，不填用默认的", "Distribution; empty uses the default one")}
    <input type="text" autoFocus={brief} value={f.host} onChange={(e) => set({ host: e.target.value })} placeholder={ssh || older ? "me@10.0.0.10:22" : f.env_type === "docker" ? "my-app" : "Ubuntu"} /></label>;
  const alias = ssh && <label key="alias">{T("SSH 配置里的名字", "Its name in the SSH configuration")}<input type="text" value={f.credential_ref} onChange={(e) => set({ credential_ref: e.target.value })} />
    <small>{T("填了就按 ~/.ssh/config 里的这个名字连接，不看上面的地址。", "With one, this name of ~/.ssh/config decides where it goes, not the address above.")}</small></label>;
  const usual = <><label>{T("传文件用的文件夹", "Folder for files")}<input type="text" value={f.work_dir} onChange={(e) => set({ work_dir: e.target.value })} placeholder={T("不填就不能传，例如 /home/me/work", "Empty: no transfers. For example /home/me/work")} /></label>
    <Switch label={T("一次只运行一条命令", "One command at a time")} hint={T("适合跑性能测试的电脑", "For computers that run benchmarks")} on={f.exclusive_only} onPick={(exclusive_only) => set({ exclusive_only })} /></>;
  const type = older ? <div className="setrow still"><span>{T("类型", "Type")}</span><span>{envKind(f, nodes)}</span></div>
    : <div className="seg" role="group" aria-label={T("类型", "Type")}>{TYPES.map(([v, zh, en]) => <button type="button" key={v} aria-pressed={v === f.env_type} onClick={() => set({ env_type: v })}>{T(zh, en)}</button>)}</div>;
  const from = others.length > 0 && <label>{local ? T("哪台电脑", "Which computer") : T("从哪台电脑连过去", "Which computer connects to it")}<Select value={f.worker_node_id} onChange={(e) => set({ worker_node_id: e.target.value })}>
    <option value={here}>{T("这台电脑", "This computer")}</option>{others.map((n) => <option key={n.id} value={n.id}>{n.gone ? T(`${n.id}（已经不在了）`, `${n.id} (no longer joined)`) : n.id}</option>)}</Select></label>;
  const known = Boolean(start.credential_ref); // it decides, so it is not folded away
  return <form className="under envform" onSubmit={(e) => { e.preventDefault(); void onSave(f, changed(saved, f)).then((done) => { if (done) setSaved(f); }); }}>
    {brief ? [address, name] : [name, address]}{known && alias}{!brief && usual}
    <details><summary>{T("更多选项", "More options")}</summary><div>{type}{!known && alias}{from}{brief && usual}</div></details>
    {before?.(f)}
    <div className="acts"><button className="pri" disabled={busy || !isComplete(f)}>{label}</button>{children}</div>
  </form>;
}
/** Saves what was changed, and looks again when it leads somewhere else now. */
function useSaving(env: Entity) {
  const { busy, act } = useAct();
  const say = useSay();
  return { busy, save: (_: EnvForm, change: ReturnType<typeof changed>) => act(async () => {
    const elsewhere = REACHES.some((key) => key in change); // what a check found at the old address says nothing about this one
    await editState((s) => { const e = s.inventory.envs!.find((x) => x.id === env.id); if (e) { Object.assign(e, change); if (elsewhere) delete e.status; } });
    await readState();
    say(T("已保存", "Saved"));
    if (elsewhere) void check(env.id).catch((err: Error) => say(err.message, true));
    return true as const;
  }) };
}

/** By hand, for what was not found. `who`: it goes on the canvas, too. */
export function ByHand({ envs, who: asksWho, onDone }: { envs: Envs; who?: boolean; onDone?: () => void }) {
  const [open, setOpen] = useState(false), [who, setWho] = useState<string[]>([]);
  const { busy, act } = useAct();
  const say = useSay();
  const placing = usePlacing(envs.project);
  if (!open) return <button type="button" className="ghost byhand" onClick={() => setOpen(true)}><Icon name="plus" size={14} />{asksWho ? T("手动填地址", "Enter an address") : T("手动添加服务器", "Add a server by hand")}</button>;
  const onSave = (form: EnvForm) => asksWho ? placing.place({ ...form, name: toEnv(form).name }, who).then((done) => { if (done) { setOpen(false); onDone?.(); } return done; })
    : act(async () => { const id = await add(form); setOpen(false); void check(id).catch((err: Error) => say(err.message, true)); return true as const; });
  return <EnvFields brief start={formOf({})} nodes={envs.nodes} busy={busy || placing.busy} label={asksWho ? T("连接并加到画布", "Connect and add to the canvas") : T("连接", "Connect")} onSave={onSave}
    before={(form) => asksWho && <><small>{T("谁可以在这里运行命令", "Who may run commands here")}</small><Who envs={envs} env={form} who={who} set={setWho} /></>}>
    <button type="button" className="ghost" onClick={() => setOpen(false)}>{T("取消", "Cancel")}</button></EnvFields>;
}

/* ---------------- on the page "Connections" ---------------- */

const LineOf = ({ type, name, tag, says, end, under, seen }: { type?: string; name: string; tag: string; says: ReactNode; end: ReactNode; under?: ReactNode; seen?: boolean }) =>
  <li className={`${under ? "unfolded" : ""} ${seen ? "seen" : ""}`}><div className="envrow"><EnvMark type={type} /><span className="what"><b><span>{name}</span><em>{tag}</em></b>{says}</span><div className="end">{end}</div></div>{under}</li>;

function Mine({ env, envs, open, onOpen }: { env: Entity; envs: Envs; open: string; onOpen: (what: string) => void }) {
  const say = useSay();
  const { act } = useAct();
  const { choose } = useWays();
  const asking = useChecking(env.id);
  const { busy, save } = useSaving(env);
  const placing = usePlacing(envs.project);
  const { project, nodes } = envs;
  const now = envState(env.status), bad = !asking && now.tone === "wait", there = project?.has(env.id) ?? false;
  const at = env.status?.last_probed_at, near = isHere(env.worker_node_id, nodes), used = envs.used(env.id);
  const look = () => void check(env.id).then(({ now: said, detail }) => { if (!said) say(`${noAnswer()}${detail}`, true); }, (err: Error) => say(err.message, true));
  const toCanvas = `add ${env.id}`, edit = `edit ${env.id}`;
  const remove = async () => {
    const names = list(used.map((u) => u.name));
    if (await sure({ title: T(`移除 ${env.name}？`, `Remove ${env.name}?`), text: `${names && T(`${names} 的画布上也会拿掉它。`, `It leaves the canvas of ${names}, too. `)}${T("那边的东西不会动。", "Nothing changes on the other side.")}`, act: T("移除", "Remove"), danger: true }))
      void act(async () => { await api(`/api/live/envs/${q(env.id)}`, "DELETE").finally(readState); say(T(`${env.name} 已移除`, `${env.name} was removed`)); });
  };
  const where = envLine(env, near ? "" : T(`从 ${env.worker_node_id} 连过去`, `from ${env.worker_node_id}`));
  const shown = used.slice(0, 2), rest = used.slice(2);
  return <LineOf type={env.env_type} name={env.name} tag={envTag(env, nodes)} says={<small className={bad ? "bad" : ""} aria-live="polite">{asking ? T("正在连接…", "Connecting…") : bad ? now.why || now.text : where}</small>}
    end={<><span className="uses">{shown.map((u) => <Tip key={u.name} text={T(`在 ${u.name} 的画布上`, `On the canvas of ${u.name}`)}><span tabIndex={0}><FolderClosed size={12} aria-hidden="true" /><span>{u.name}</span></span></Tip>)}
      {rest.length > 0 && <Tip text={rest.map((u) => u.name).join("\n")}><span tabIndex={0}>+{rest.length}</span></Tip>}</span>
      {asking ? <State is="run" at={3} word={T("正在连接", "Connecting")} /> : bad ? <TriangleAlert className="ill" size={16} role="img" aria-label={now.text} /> : now.tone === "ok" && <Tip text={T(`${now.text}，${clock(at)} 检查`, `${now.text}, checked ${clock(at)}`)}><span tabIndex={0}><Fine word={now.text} /></span></Tip>}
      {bad || (now.tone === "idle" && !project) ? <button type="button" onClick={look}>{bad ? T("再试一次", "Try again") : T("检查一下", "Check now")}</button>
        : !project ? null : there ? <button type="button" className="ghost" onClick={() => choose(project.id)}>{T("在画布上看", "See it on the canvas")}</button>
          : <button type="button" disabled={asking} aria-expanded={open === toCanvas} onClick={() => onOpen(toCanvas)}><Icon name="canvas" size={14} />{T("加到画布", "Add to the canvas")}</button>}
      <Menu align="end" trigger={<button type="button" className="ghost only" aria-label={T(`${env.name} 的更多操作`, `More for ${env.name}`)}><Icon name="more" /></button>} entries={[
        { id: "check", label: T("检查一下", "Check now"), icon: <Icon name="renew" />, off: asking, onPick: look },
        near && { id: "terminal", label: T("打开终端", "Open a terminal"), icon: <SquareTerminal size={16} />, onPick: () => void act(async () => say((await openTerminal(env.id)))) },
        { id: "edit", label: T("修改", "Change"), icon: <Icon name="edit" />, onPick: () => onOpen(edit) },
        { id: "remove", label: T("移除", "Remove"), icon: <Icon name="close" />, danger: true, onPick: () => void remove() }]} /></>}
    under={open === toCanvas && project ? <Choose envs={envs} env={env} busy={placing.busy} onPlace={(who) => void placing.place(env, who).then((done) => { if (done) onOpen(""); })}><button type="button" className="ghost" onClick={() => onOpen("")}>{T("取消", "Cancel")}</button></Choose>
      : open === edit ? <EnvFields start={formOf(env)} nodes={nodes} busy={busy} label={T("保存", "Save")} onSave={(form, change) => save(form, change).then((done) => { if (done) onOpen(""); return done; })}><button type="button" className="ghost" onClick={() => onOpen("")}>{T("取消", "Cancel")}</button></EnvFields> : undefined} />;
}
const openTerminal = (id: string) => api<{ detail: string }>(`/api/envs/${q(id)}/open-terminal`, "POST", {}).then((r) => r.detail);

function Found({ one, tag }: { one: FoundEnv; tag: string }) {
  const { busy, act } = useAct();
  const say = useSay();
  return <LineOf seen type={one.env_type} name={one.name} tag={tag} says={<small>{foundWhere(one)}</small>}
    end={<button type="button" disabled={busy} onClick={() => void act(async () => { const id = await add(formOfFound(one)); void check(id).catch((err: Error) => say(err.message, true)); })}>{T("连接", "Connect")}</button>} />;
}
/** Why there may be more than what is listed. */
export const dockerSays = (why: string | null) => why === "docker_denied" ? T("没有权限用 Docker，所以看不到容器。把你的用户加进 docker 组，再重新登录电脑。", "Docker refuses this user, so its containers are not listed. Add your user to the docker group, then sign in to the computer again.")
  : why && T("Docker 没有在运行。打开它，正在跑的容器就会出现在这里。", "Docker is not running. Start it, and the running containers appear here.");

const FEW = 6;
export function EnvList() {
  const envs = useEnvs();
  const [open, setOpen] = useState(""), [all, setAll] = useState(false);
  const shown = all ? envs.found : envs.found.slice(0, FEW), rest = envs.found.length - shown.length;
  const note = envs.failed ?? dockerSays(envs.docker);
  return <div className="lk on envs">
    {envs.envs.length > 0 && <ul>{envs.envs.map((e) => <Mine key={e.id} env={e} envs={envs} open={open} onOpen={(what) => setOpen(open === what ? "" : what)} />)}</ul>}
    <h5><span>{T("这台电脑上找到的", "Found on this computer")}</span>{envs.looking ? <State is="run" at={3} size={14} word={T("正在找", "Looking")} /> : <button type="button" className="ghost only" title={T("重新查找", "Look again")} aria-label={T("重新查找", "Look again")} onClick={() => void envs.again()}><Icon name="renew" size={14} /></button>}</h5>
    {envs.found.length > 0 ? <ul>{shown.map((f) => <Found key={`${f.env_type} ${f.name}`} one={f} tag={envTag(f, envs.nodes)} />)}</ul>
      : !envs.looking && !note && <p className="h">{T("没有找到别的。这里会列出 SSH 配置里的服务器、WSL 和正在跑的容器。", "Nothing else was found. Servers of your SSH configuration, WSL and running containers are listed here.")}</p>}
    {rest > 0 && <button type="button" className="ghost byhand" onClick={() => setAll(true)}>{T(`再看 ${rest} 个`, `${rest} more`)}</button>}
    {note && <p className="h">{note}</p>}
    <ByHand envs={envs} /></div>;
}

/* ---------------- on its card on the canvas ---------------- */

/** The joined computer this agent runs on, where it cannot reach the environment from there. */
export const cutOffAt = (agent: Entity, env: Entity, workers: Worker[], nodes: MachineNode[]) =>
  cutOff(workers.find((w) => w.agent_id === (agent.agent_id ?? agent.id))?.node_id ?? agent.connector?.endpoint.split("://")[0], env, nodes);

export function EnvAccess({ agent, env, desk, label }: { agent: Entity; env: Entity; desk: Desk; label: string }) {
  const { busy, act } = useAct();
  const now = edgeOf(desk.ws.state, desk.projectId, agent.id, env.id)?.permission ?? "";
  const away = cutOffAt(agent, env, desk.ws.snap.workers, desk.ws.nodes);
  if (away) return <div className="lbl">{label}<p className="h">{T(`它在 ${away} 上，用不了这个环境。`, `It runs on ${away} and cannot use this environment.`)}</p></div>;
  return <label className="lbl">{label}<Select disabled={busy} value={now === "hosted-on" ? "inspect-only" : now} onChange={(e) => { const next = e.target.value || null; void act(async () => { await editState((s) => link(s, desk.projectId, agent.id, env.id, next)); await desk.refresh(); }); }}>
    <option value="">{T("不能用", "May not use it")}</option><option value="inspect-only">{T("只能查看状态", "May look at its state")}</option><option value="exec">{T("可以运行命令、传文件", "May run commands and transfer files")}</option></Select></label>;
}

export function EnvStatus({ env, desk }: { env: Entity; desk: Desk }) {
  const { busy, act } = useAct();
  const say = useSay();
  const asking = useChecking(env.id);
  const [missed, setMissed] = useState<string | null>(null); // the last check here got no answer
  const st = env.status;
  const now = envState(st);
  const agents = desk.entities.filter((e) => e.kind === "agent");
  return <><h4>{T("现在", "Now")}</h4>
    <div className={`st ${now.tone}`}><i /><span>{now.text}{st?.last_probed_at && T(`，${clock(st.last_probed_at)} 检查`, `, checked ${clock(st.last_probed_at)}`)}</span></div>
    {now.why && <p className="h">{now.why}</p>}
    {!PHONE && <div className="acts"><button disabled={busy || asking} onClick={() => void act(async () => { setMissed(null); const { now: r, detail } = await check(env.id); if (r) say(r.text, r.tone !== "ok"); else setMissed(detail); })}>{asking ? T("正在检查…", "Checking…") : T("检查一下", "Check now")}</button>
      {isHere(env.worker_node_id, desk.ws.nodes) && <button disabled={busy} onClick={() => void act(async () => say(await openTerminal(env.id)))}>{T("打开终端", "Open a terminal")}</button>}</div>}
    <div aria-live="polite">{missed !== null && <><p className="h">{noAnswer()}{st?.last_probed_at && T("上面是上一次的结果。", " Above is what the last one found.")}</p>{missed && <p className="h">{missed}</p>}</>}</div>
    <EnvCommandList env={env} desk={desk} />
    <h4>{T("谁可以用", "Who may use it")}</h4>
    {!agents.some((a) => edgeOf(desk.ws.state, desk.projectId, a.id, env.id)) && <p className="h">{T("还没有人。选一个 Agent，让它在这里运行命令。", "Nobody yet. Pick an agent to let it run commands here.")}</p>}
    {agents.map((a) => <EnvAccess key={a.id} agent={a} env={env} desk={desk} label={a.name} />)}</>;
}

export function EnvSettings({ env, desk, onTakeOff }: { env: Entity; desk: Desk; onTakeOff: () => void }) {
  const { busy, save } = useSaving(env);
  return <><EnvFields key={env.id} start={formOf(env)} nodes={desk.ws.nodes} busy={busy} label={T("保存", "Save")} onSave={save} />
    <div className="acts"><button type="button" className="ghost out" onClick={onTakeOff}>{T("从画布拿掉", "Take off the canvas")}</button></div>
    <p className="h">{T("拿掉后它还在「连接」里，别的项目照样能用。", "It then stays under Connections, and other projects keep it.")}</p></>;
}

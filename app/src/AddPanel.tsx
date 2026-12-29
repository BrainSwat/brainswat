// "Add to the canvas": agents, code and environments. It stands where a card's settings stand, so that the canvas stays in
// sight and a card is seen to arrive on it.
import { Check } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { Desk } from "./Actions";
import { AgentMark } from "./Agent";
import { AgentSignIn } from "./AgentSignIn";
import { api, q } from "./api";
import { Segments, Select, sure } from "./controls";
import { envLine, envState, envTag, foundWhere } from "./env";
import { ByHand, Choose, EnvMark, dockerSays, formOfFound, useEnvs, usePlacing } from "./Envs";
import { T } from "./i18n";
import { drop, freeId, link, slug } from "./links";
import { plansNow } from "./model";
import { ProjectCode } from "./ProjectCode";
import { PRODUCT, cliOf, signedOutText } from "./signIn";
import { State } from "./State";
import { MANAGED, ToolLine } from "./Tools";
import type { Entity, MachineNode, StudioState, Tool } from "./types";
import { Icon, useAct, useSay } from "./ui";
import { canvasOf, editState } from "./workspace";

/** What is selected while it is open: no card has this ID. */
export const ADDING = "+";

/** One that can be added; `on`: it is on the canvas. `end` stands instead of the plus. */
function Line({ face, name, says, bad, on, end, disabled, open, onPick }: { face: ReactNode; name: ReactNode; says?: ReactNode; bad?: boolean; on?: boolean; end?: ReactNode; disabled?: boolean; open?: boolean; onPick?: () => void }) {
  const words = <span className="what">{face}<span><b>{name}</b>{says && <small className={bad ? "bad" : ""}>{says}</small>}</span></span>;
  if (on) return <div className="ad on">{words}{end ?? <Check size={16} role="img" aria-label={T("已在画布上", "On the canvas")} />}</div>;
  return <button type="button" className="ad" disabled={disabled} aria-expanded={open} onClick={onPick}>{words}<i className="plus"><Icon name="plus" size={14} /></i></button>;
}
const already = () => T("已在画布上", "On the canvas");

/* ---------------- agents ---------------- */

const rank = (tool: Tool) => { const at = Object.keys(PRODUCT).indexOf(cliOf(tool.executor_type, tool.binary)); return at < 0 ? 99 : at; };
const nameOf = (tool: Tool) => PRODUCT[cliOf(tool.executor_type, tool.binary)] ?? tool.name.replace(/ (CLI|\(ACP\))$/, "");
const markOf = (tool: Tool) => <AgentMark entity={{ id: tool.recommended_agent_id ?? tool.binary, kind: "agent", name: nameOf(tool), provider: { type: tool.executor_type } }} />;

/** Put an agent on the project's canvas: it may change the code, and every planner there may give it tasks. */
function join(state: StudioState, desk: Desk, entityId: string): void {
  const canvas = canvasOf(state, desk.projectId)!;
  if (canvas.cards.some((c) => c.entity_id === entityId)) return;
  const project = canvas.cards.find((c) => c.kind === "project" && state.inventory.projects!.some((p) => p.id === c.entity_id && p.project_id === desk.projectId))!;
  const planners = canvas.cards.map((c) => c.entity_id).filter((id) => { const e = state.inventory.agents!.find((a) => a.id === id); return e && plansNow(e, desk.ws.brains, canvas); });
  const others = canvas.cards.filter((c) => c.kind === "agent" && !planners.includes(c.entity_id));
  const low = others.sort((a, b) => b.y - a.y)[0];
  canvas.cards.push({ entity_id: entityId, kind: "agent", x: low?.x ?? project.x - 340, y: low ? low.y + 220 : project.y, canvas_prompt_override: "", role: "worker" });
  link(state, desk.projectId, entityId, project.entity_id, "worktree-rw");
  for (const planner of planners) link(state, desk.projectId, planner, entityId, "delegate");
}

function OwnCommand({ nodes, busy, onAdd }: { nodes: MachineNode[]; busy: boolean; onAdd: (node: MachineNode, tool: Tool) => Promise<unknown> }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(""), [cmd, setCmd] = useState(""), [where, setWhere] = useState("");
  const node = nodes.find((n) => n.node_id === where) ?? nodes[0];
  if (!open) return <button type="button" className="ghost byhand" onClick={() => setOpen(true)}><Icon name="plus" size={14} />{T("别的命令行", "Another command line")}</button>;
  return <form className="under fields" onSubmit={(e) => { e.preventDefault();
    if (node) void onAdd(node, { name: name.trim(), executor_type: "custom", binary: "", version: null, available: true, command_template: cmd.trim(), recommended_agent_id: `local-${slug(name) || "agent"}` }).then((done) => { if (done) setOpen(false); });
  }}>
    <label>{T("名字", "Name")}<input type="text" autoFocus value={name} maxLength={40} onChange={(e) => setName(e.target.value)} /></label>
    <label>{T("运行一次任务的命令", "Command that runs one task")}<input type="text" value={cmd} placeholder="aider --yes --message-file {prompt_file}" onChange={(e) => setCmd(e.target.value)} /></label>
    <p className="h">{T("{prompt_file} 会换成写着任务要求的文件。命令要能自己做完再退出，中途不提问。", "{prompt_file} becomes the file with the task. The command must finish on its own without asking questions.")}</p>
    {nodes.length > 1 && <label>{T("在哪台电脑上", "On which computer")}<Select value={node?.node_id ?? ""} onChange={(e) => setWhere(e.target.value)}>{nodes.map((n) => <option key={n.node_id}>{n.node_id}</option>)}</Select></label>}
    <div className="acts"><button className="pri" disabled={busy || !node || !name.trim() || !cmd.includes("{prompt_file}")}>{T("加到画布", "Add to the canvas")}</button><button type="button" className="ghost" onClick={() => setOpen(false)}>{T("取消", "Cancel")}</button></div></form>;
}

function Agents({ desk }: { desk: Desk }) {
  const { ws } = desk;
  const { busy, act } = useAct();
  const say = useSay();
  const all = ws.state.inventory.agents ?? [], here = new Set(desk.entities.map((e) => e.id));
  const online = ws.nodes.filter((n) => n.node_status === "ONLINE");
  const taken = [...all.map((a) => a.id), ...ws.nodes.flatMap((n) => [...n.configured_executors, ...n.executors].map((x) => x.agent_id))];
  const joined = async (id: string, name: string) => {
    await desk.refresh();
    say(T(`${name} 加到画布了`, `${name} is on the canvas`), () => void act(async () => { await editState((s) => drop(s, desk.projectId, id)); await desk.refresh(); }));
    return true as const;
  };
  const bring = (e: Entity) => void act(async () => { await editState((s) => join(s, desk, e.id)); return joined(e.id, e.name); });
  const fresh = async (node: MachineNode, tool: Tool) => {
    if (tool.executor_type === "acp" && tool.binary === "opencode" && !(await sure({ title: T("加入 OpenCode？", "Add OpenCode?"), text: T("它的免费模型会把代码发给模型提供方。", "Its free models send code to the model provider."), act: T("加入", "Add it") }))) return undefined;
    return act(async () => {
      const base = tool.recommended_agent_id ?? `local-${slug(tool.binary)}-1`;
      const id = freeId(node.is_embedded ? base : `${slug(node.node_id).slice(0, 14)}-${base.replace(/^local-/, "")}`, taken);
      const plain = node.is_embedded ? nameOf(tool) : T(`${nameOf(tool)}（${node.node_id}）`, `${nameOf(tool)} (${node.node_id})`);
      let name = plain;
      for (let n = 2; all.some((a) => a.name === name); n += 1) name = `${plain} ${n}`;
      await api(`/api/live/nodes/${q(node.node_id)}/executors`, "POST", {
        agent_id: id, name, executor_type: tool.executor_type, adapter_mode: tool.adapter_mode ?? "cli_exec", binary: tool.binary || undefined, enabled: true, max_concurrency: 1,
        ...(tool.command_template ? { command_template: tool.command_template } : {}), ...(tool.command ? { command: tool.command } : {}),
      });
      await editState((s) => {
        s.inventory.agents!.push({ id, kind: "agent", agent_id: id, name, role: "worker", provider: { type: tool.executor_type === "custom" ? "custom_cli" : tool.executor_type },
          connector: { type: node.is_embedded ? "local" : "tailscale_worker", endpoint: `${node.node_id}://${id}`, host_env_id: null }, visibility_depth: "2", summary_hint: "", base_prompt: "" });
        join(s, desk, id);
      });
      return joined(id, name);
    });
  };
  const worker = (e: Entity) => ws.snap.workers.find((w) => w.agent_id === (e.agent_id ?? e.id));
  const configured = (e: Entity) => ws.nodes.flatMap((node) => node.configured_executors.map((x) => ({ node, x }))).find(({ x }) => x.agent_id === (e.agent_id ?? e.id));
  // The agents there are, each under its computer: those on the canvas, and those this project does not use yet.
  const known = all.map((agent) => ({ agent, worker: worker(agent), set: configured(agent) })).filter(({ agent, worker: w, set }) => (w ?? set) && agent.provider?.type !== "mock" && w?.executor_type !== "mock")
    .map((one) => ({ ...one, at: one.set?.node.node_id ?? one.worker!.node_id }));
  const places = [...online, ...ws.nodes.filter((n) => n.node_status !== "ONLINE" && known.some((k) => k.at === n.node_id))].sort((a, b) => Number(b.is_embedded) - Number(a.is_embedded));
  const missing = (online.find((n) => n.is_embedded)?.discovered_tools ?? []).filter((t) => !t.available && t.executor_type !== "mock" && !MANAGED.includes(cliOf(t.executor_type, t.binary))).map(nameOf);
  return <>{places.map((node) => {
    const on = node.node_status === "ONLINE", tools = on ? node.discovered_tools.filter((t) => t.executor_type !== "mock").sort((a, b) => rank(a) - rank(b)) : [];
    const mine = known.filter((k) => k.at === node.node_id);
    const toolOf = (k: (typeof mine)[number]) => tools.find((t) => t.available && t.executor_type === (k.set?.x.executor_type ?? k.worker?.executor_type) && (t.executor_type !== "acp" || t.binary === k.set?.x.binary));
    const another = (k: (typeof mine)[number]) => { const tool = toolOf(k), same = mine.filter((m) => toolOf(m) === tool); return tool && same.every((m) => here.has(m.agent.id)) && same.at(-1) === k ? tool : undefined; };
    return <section key={node.node_id}>{places.length > 1 && <h4>{node.is_embedded ? T("这台电脑", "This computer") : node.node_id}{!on && T("，不在线", ", offline")}</h4>}
      {mine.map((k) => { const more = another(k), there = here.has(k.agent.id);
        return <Line key={k.agent.id} face={<AgentMark entity={k.agent} worker={k.worker} />} name={k.agent.name} on={there} says={there ? already() : T("已经设置好，这个项目还没用它", "Set up already, not used in this project")} disabled={busy} onPick={() => bring(k.agent)}
          end={more && <button type="button" className="ghost s" disabled={busy} title={T("和现有的共用登录和额度", "It shares the sign-in and the quota of the one there")} onClick={() => void fresh(node, more)}>{T("再加一个", "Add another")}</button>} />; })}
      {tools.filter((t) => t.available && !mine.some((k) => toolOf(k) === t)).map((tool) => { const cli = cliOf(tool.executor_type, tool.binary);
        if (tool.login_state === "logged_out") return <div key={tool.binary} className="ad out">{markOf(tool)}<div><AgentSignIn cli={cli} node={node} refresh={desk.refresh} inList={{ label: <>{nameOf(tool)}<small>{signedOutText()}</small></>, more: <button type="button" className="ghost s" disabled={busy} onClick={() => void fresh(node, tool)}>{T("加入", "Add")}</button> }} /></div></div>;
        return <Line key={tool.binary} face={markOf(tool)} name={nameOf(tool)} disabled={busy} onPick={() => void fresh(node, tool)}
          says={cli === "opencode" ? T("免费模型会把代码发给模型提供方", "Its free models send the code to the model's provider") : tool.login_state === "logged_in" ? T("已登录", "Signed in") : T("装好了", "Installed")} />; })}
      {!node.tailnet && tools.filter((t) => !t.available && MANAGED.includes(cliOf(t.executor_type, t.binary))).map((tool) => <div key={tool.binary} className="ad out absent">{markOf(tool)}<div><ToolLine node={node} tool={tool} refresh={desk.refresh} /></div></div>)}
    </section>; })}
    <OwnCommand nodes={online} busy={busy} onAdd={fresh} />
    {missing.length > 0 && <p className="h">{T(`也可以用 ${missing.join("、")}：自己装好并登录，再到「电脑」里点「重新检查」。`, `${missing.join(", ")} can join too: install and sign in to it yourself, then use “Check again” under Computers.`)}</p>}</>;
}

/* ---------------- environments ---------------- */

function Environments({ desk }: { desk: Desk }) {
  const envs = useEnvs();
  const { busy, place } = usePlacing(envs.project);
  const [open, setOpen] = useState("");
  const put = (env: Parameters<typeof place>[0]) => (who: string[]) => void place(env, who).then((done) => { if (done) { setOpen(""); void desk.refresh(); } });
  const note = envs.failed ?? dockerSays(envs.docker);
  return <>
    {envs.envs.length > 0 && <section><h4>{T("连接好的", "Connected")}</h4>{envs.envs.map((e) => { const on = envs.project?.has(e.id), now = envState(e.status), bad = !on && now.tone === "wait";
      return <div key={e.id} className={open === e.id ? "unfolded" : ""}><Line on={on} open={open === e.id} face={<EnvMark type={e.env_type} />} name={<><span>{e.name}</span><em>{envTag(e, envs.nodes)}</em></>} bad={bad} says={on ? already() : bad ? now.text : envLine(e)} onPick={() => setOpen(open === e.id ? "" : e.id)} />
        {open === e.id && !on && <Choose envs={envs} env={e} busy={busy} onPlace={put(e)} />}</div>; })}</section>}
    {envs.found.length > 0 && <section><h4>{T("这台电脑上找到的", "Found on this computer")}</h4>{envs.found.map((f) => { const key = `${f.env_type} ${f.name}`;
      return <div key={key} className={open === key ? "unfolded" : ""}><Line open={open === key} face={<EnvMark type={f.env_type} />} name={<><span>{f.name}</span><em>{envTag(f, envs.nodes)}</em></>} says={foundWhere(f)} onPick={() => setOpen(open === key ? "" : key)} />
        {open === key && <Choose envs={envs} env={f} fresh busy={busy} onPlace={put(formOfFound(f))} />}</div>; })}</section>}
    {envs.looking && !envs.found.length && <p className="h looks"><State is="run" at={3} size={14} />{T("正在找这台电脑上的服务器、WSL 和容器", "Looking for servers, WSL and containers on this computer")}</p>}
    {note && <p className="h">{note}</p>}
    <ByHand envs={envs} who onDone={() => void desk.refresh()} /></>;
}

type Part = "agent" | "code" | "env";
export function AddPanel({ desk }: { desk: Desk }) {
  const [part, setPart] = useState<Part>("agent");
  return <><div className="head"><h2>{T("加到画布", "Add to the canvas")}</h2></div>
    <div className="toadd parts"><Segments<Part> label={T("加什么", "What to add")} value={part} onPick={setPart} options={[{ value: "agent", name: "Agent" }, { value: "code", name: T("代码", "Code") }, { value: "env", name: T("环境", "Environments") }]} /></div>
    <div id="body" className="toadd" key={part}>{part === "agent" ? <Agents desk={desk} /> : part === "code" ? <ProjectCode projectId={desk.projectId} adding /> : <Environments desk={desk} />}</div></>;
}

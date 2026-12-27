// The page "Computers": each computer that works here, the agents it has as cards, and what can be installed on it.
import { useQuery } from "@tanstack/react-query";
import { LaptopMinimal, Monitor, Server, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { AgentCard, Spare, agentsWith, type Notes } from "./AgentCard";
import { CodeAtNode } from "./CodeComing";
import { Menu, Opens, Progress, sure } from "./controls";
import { PHONE } from "./frame";
import { T, clock } from "./i18n";
import { AddComputer } from "./More";
import { NetworkCheck } from "./Network";
import { OfficeTile } from "./OfficeTile";
import { ApiError, api, operation, q } from "./api";
import { aboutQuery, client, get, nodesQuery, readNow, useSnapshot } from "./query";
import { PRODUCT, cliOf } from "./signIn";
import { useTailnet } from "./Tailnet";
import { MANAGED } from "./Tools";
import type { MachineNode, Team, Tool } from "./types";
import { Dialog, Icon, Page, useAct, useSay } from "./ui";
import { useWays } from "./ways";

/** What the Broker says an upgrade is waiting for, in the reader's language. */
const WHY: Record<string, [string, string]> = {
  "Worker has an active lease. Wait until idle.": ["有任务在跑，做完再升级", "A task is running; upgrade it afterwards"],
  "Worker is too old to upgrade itself. Install the new version by hand once.": ["版本太旧，要在那台电脑上手动装一次新版", "Too old to upgrade from here; install the new version there once"],
  "Broker releases directory is missing": ["这台电脑上没有可以分发的安装包", "There is no package on this computer to hand out"],
};
const Told = ({ word, text }: { word: string; text: string }) => <Opens plain className="ghost told" label={word} face={<><TriangleAlert size={14} aria-hidden /><span>{word}</span></>}>{() => <p>{text}</p>}</Opens>;

/** Its version, and bringing it to the one used here. `joined`: it came over Tailscale and has a BrainSwat of its own, which
    nobody but its own operator updates. */
function Version({ node, version, joined }: { node: MachineNode; version: string; joined: boolean }) {
  const { busy, act } = useAct();
  const say = useSay();
  const last = node.latest_upgrade, now = <small className="ver">{node.worker_version}</small>;
  const differs = node.version_status === "outdated" || (node.version_status === "unknown" && node.node_status === "ONLINE");
  if (node.is_embedded) return now;
  if (!joined && last?.state === "in_progress") return <div className="upg"><small>{last.waiting_idle ? T("做完手上的任务就升级", "Upgrades after its task") : T("升级中", "Upgrading")}</small><Progress bare label={node.node_id} percent={null} /></div>;
  if (!joined && last?.state === "lost") return <Told word={T("升级后没有连回来", "Not back after the upgrade")} text={T("到那台电脑上看 BrainSwat 是否在运行。", "Check on that computer whether BrainSwat runs.")} />;
  if (!differs || (joined && node.worker_version === version)) return now;
  if (joined) return <>{now}<Told word={T(`这里是 ${version}`, `${version} is used here`)} text={T("到那台电脑上更新 BrainSwat。", "Update BrainSwat on that computer.")} /></>;
  const why = node.upgrade_unavailable_reason;
  return <>{last?.state === "failed" && last.detail && <Told word={T("上次没有升级成", "The last upgrade failed")} text={last.detail} />}
    {node.upgrade_available ? <button type="button" disabled={busy} title={T("它会装上这里的版本，然后重启。没能启动时会自动退回旧版本。", "It installs the version used here and restarts. If that fails it goes back to the old one.")} onClick={() => void act(async () => {
      await api(`/api/live/nodes/${q(node.node_id)}/upgrade`, "POST"); say(T("已请求升级", "Upgrade requested")); await readNow(nodesQuery.queryKey); })}>
      <Icon name="up" size={14} />{T(`升级到 ${version}`, `Upgrade to ${version}`)}</button>
      : <>{now}{why && node.node_status === "ONLINE" && <Told word={T("还不能升级", "Cannot upgrade yet")} text={WHY[why] ? T(...WHY[why]!) : why} />}</>}</>;
}

/** What its own check found, by the name of the check; the computer's own words are a click away. */
const FOUND: [RegExp, zh: string, en: string][] = [
  [/proxy/, "代理挡住了到 BrainSwat 的连接", "The proxy is in the way of BrainSwat"], [/^broker$/, "它连不上 BrainSwat", "It does not reach BrainSwat"],
  [/^temp/, "临时文件夹用不了", "Its temporary folder does not work"], [/^git$/, "Git 用不了", "Git does not work"], [/^python/, "Python 用不了", "Python does not work"],
  [/sandbox|artifact/, "Codex 的沙箱有问题", "Codex's sandbox has a problem"],
];
const foundText = (name: string): string => { const hit = FOUND.find(([is]) => is.test(name)); return hit ? T(hit[1], hit[2]) : T("检查时发现问题", "The check found something"); };

const refresh = () => readNow();
/** Those with a colour of their own first, in the same order on every computer. */
const ORDER = ["codex", "claude_code", "agy", "dsh", "opencode", "codebuddy"];
const rank = (tool: Tool): number => { const at = ORDER.indexOf(cliOf(tool.executor_type, tool.binary)); return at < 0 ? ORDER.length : at; };
const SYSTEMS: Record<string, string> = { windows: "Windows", linux: "Linux", macos: "macOS" };

function Machine({ node, version, joined, projectId, team, notes, onNetwork }: { node: MachineNode; version: string; joined: boolean; projectId: string | null; team?: Team; notes?: Notes; onNetwork: () => void }) {
  const { busy, act } = useAct();
  const say = useSay();
  const online = node.node_status === "ONLINE";
  const tools = node.discovered_tools.filter((t) => t.executor_type !== "mock").sort((a, b) => rank(a) - rank(b));
  const there = tools.filter((t) => t.available), spare = tools.filter((t) => !t.available && (MANAGED.includes(cliOf(t.executor_type, t.binary)) || t.docs_url));
  const issues = (node.env_probe?.issues ?? []).map((x) => ({ name: x.name.split(".").at(-1)!, detail: x.detail })).filter((x) => x.name !== "node"); // that one is about testing BrainSwat itself
  const seen = node.last_seen_at ? clock(new Date(node.last_seen_at * 1000).toISOString()) : "";
  const Pic = node.is_embedded ? LaptopMinimal : node.host_os === "linux" ? Server : Monitor;
  const check = () => void act(async () => {
    await operation((await api<{ diag_id: string }>(`/api/live/nodes/${q(node.node_id)}/diagnostics`, "POST", { kind: "probe" })).diag_id);
    await refresh();
    say(T("检查完了，这是最新状态", "Checked; this is its state now"));
  });
  const remove = async () => {
    const load = node.executors.reduce((n, x) => n + (x.current_load ?? 0), 0);
    if (await sure({ title: T(`移除 ${node.node_id}？`, `Remove ${node.node_id}?`), act: T("移除", "Remove"), danger: true, text: T(`它不再接任务${load ? (joined ? "，正在做的会中断" : "，正在做的会做完") : ""}。${joined ? "要让它再来帮忙，到它上面重新点「加入」。它自己的项目和文件不会动。" : "要重新加入得再配对一次。那台电脑上的文件不会动。"}`,
      `It takes no more tasks${load ? (joined ? "; those under way are cut off" : "; those under way finish") : ""}. ${joined ? "To have it help again, press Join on that computer. Its own projects and files stay." : "Joining again needs a new join command. Files on that computer stay."}`) })) void act(async () => {
      const done = await api<{ stranded_task_ids: string[] }>(`/api/live/nodes/${q(node.node_id)}/retire`, "POST", {});
      await refresh();
      say(done.stranded_task_ids.length ? T(`已移除。${done.stranded_task_ids.length} 个任务没有别的电脑能做，要改派。`, `Removed. ${done.stranded_task_ids.length} tasks have no other computer; give them to another agent.`) : T("已移除", "Removed"));
    });
  };
  return <section className={`computer ${online ? "" : "off"}`} aria-label={node.node_id}>
    <header><span className="device"><Pic size={20} strokeWidth={1.6} aria-hidden /><i className={`light ${online ? "ok" : ""}`} /></span>
      <div><h3>{node.node_id}{node.is_embedded && <em>{T("这台", "This one")}</em>}</h3>
        <p>{[SYSTEMS[node.host_os], online ? T("在线", "Online") : seen ? T(`离线，${seen} 还在`, `Offline, last seen ${seen}`) : T("离线", "Offline")].filter(Boolean).join(" · ")}</p></div>
      <div className="says1">{issues.map((x) => <Told key={x.name + x.detail} word={foundText(x.name)} text={x.detail} />)}<Version node={node} version={version} joined={joined} /></div>
      <Menu align="end" trigger={<button type="button" className="ghost only" aria-busy={busy} aria-label={T(`${node.node_id} 的更多操作`, `More for ${node.node_id}`)}><Icon name="more" /></button>} entries={[
        { id: "check", label: busy ? T("正在检查…", "Checking…") : T("重新检查", "Check again"), icon: <Icon name="renew" />, off: !online || busy, onPick: check },
        (node.is_embedded || !online) && { id: "net", label: T("检查网络", "Check the network"), icon: <Icon name="net" />, onPick: onNetwork },
        !node.is_embedded && { id: "off", label: T("移除这台电脑", "Remove this computer"), icon: <Icon name="close" />, danger: true, off: busy, onPick: () => void remove() }]} /></header>
    <CodeAtNode node={node.node_id} />
    {there.length > 0 && <div className="agents">{there.map((t) => <AgentCard key={t.executor_type + t.binary} node={node} tool={t} projectId={projectId} team={team} notes={notes} refresh={refresh} />)}</div>}
    {online && !joined && (spare.length > 0 || node.is_embedded) && <div className="spares">{spare.map((t) => <Spare key={t.executor_type + t.binary} node={node} tool={t} refresh={refresh} />)}{node.is_embedded && <OfficeTile />}</div>}
  </section>;
}

// Upgrades and new computers change nothing the event stream reports, so the list is read again while it is looked at.
const useLiveNodes = (): MachineNode[] => useQuery({ ...nodesQuery, refetchInterval: 5000 }).data ?? [];

/** On a phone, over the page. */
export const ComputersDialog = ({ onClose }: { onClose: () => void }) => <Dialog title={T("电脑", "Computers")} onClose={onClose}>
  {useLiveNodes().map((node) => { const online = node.node_status === "ONLINE", seen = !online && node.last_seen_at ? clock(new Date(node.last_seen_at * 1000).toISOString()) : "";
    return <div className="machine" key={node.node_id}><h3>{node.node_id}{node.is_embedded && <small>{PHONE ? T("运行 BrainSwat 的电脑", "Runs BrainSwat") : T("这台电脑", "This computer")}</small>}</h3>
      <div className={`st ${online ? "ok" : "off"}`}><i /><span>{online ? T("在线", "Online") : T("离线", "Offline")}{seen && T(`，上次在线 ${seen}`, `, last seen ${seen}`)}</span></div></div>; })}
  <p className="h">{T("添加和更改要在电脑上做。", "Adding and changing them is done on the computer.")}</p></Dialog>;

const NOTES = ["agent-notes"];
function useNotes(nodes: MachineNode[]): Notes | undefined {
  const say = useSay();
  const { data } = useQuery({ queryKey: NOTES, queryFn: get<{ agent_notes: Record<string, string>; limit: number }>("/api/live/agent-notes") });
  return data && { of: data.agent_notes, limit: data.limit,
    sharing: (tool) => nodes.reduce((n, node) => n + agentsWith(node, tool).length, 0),
    save: async (kind, text) => {
      try {
        const { agent_notes } = await api<{ agent_notes: Record<string, string> }>(`/api/live/agent-notes/${q(kind)}`, "PUT", { text });
        client.setQueryData(NOTES, { ...data, agent_notes });
        const name = PRODUCT[kind] ?? "OpenCode";
        say(agent_notes[kind] ? T(`所有 ${name} 从下一个任务、下一轮规划起照这段做`, `Every ${name} follows it from its next task or planning turn on`) : T("说明已清空", "The note is gone"));
        return true;
      } catch (err) { say((err as ApiError).message, true); return false; }
    } };
}

/** The page "Computers". */
export function Computers() {
  const nodes = useLiveNodes(), snap = useSnapshot(), { here, connections } = useWays();
  const { doc: tailnet } = useTailnet();
  const notes = useNotes(nodes);
  // An agent also joins and leaves on the canvas, and a team is set up in the conversation.
  const { data: team } = useQuery({ queryKey: ["team", here], enabled: here !== null, refetchInterval: 5000, queryFn: get<Team>(`/api/live/projects/${q(here ?? "")}/team`) });
  const [over, setOver] = useState<"add" | "network" | null>(null);
  const joined = new Set(tailnet?.helpers.map((h) => h.node_id));
  const version = useQuery(aboutQuery).data?.version ?? "";
  return <Page title={T("电脑", "Computers")} end={snap && <button type="button" onClick={() => setOver("add")}><Icon name="plus" />{T("添加电脑", "Add a computer")}</button>}><div className="computers">
    {[...nodes].sort((a, b) => Number(b.is_embedded) - Number(a.is_embedded) || Number(b.node_status === "ONLINE") - Number(a.node_status === "ONLINE")).map((n) => <Machine key={n.node_id} node={n} version={version} joined={joined.has(n.node_id)} projectId={here} team={team} notes={notes} onNetwork={() => setOver("network")} />)}</div>
    {over === "add" && snap && <Dialog title={T("添加电脑", "Add a computer")} onClose={() => setOver(null)}><AddComputer snap={snap} known={nodes.length} tailnet={tailnet} onTailscale={() => connections("tailscale")} /></Dialog>}
    {over === "network" && <Dialog title={T("网络", "Network")} onClose={() => setOver(null)}><NetworkCheck nodes={nodes} tailnet={tailnet} /></Dialog>}
  </Page>;
}

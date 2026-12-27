// A coding agent on one computer, for the page "Computers": a card in its product's colour. What it needs comes first, then whose
// account it uses and what is left, then the note every agent of its kind reads. One that is not installed is small and grey.
import { Cloud, KeyRound, Pencil, UserRound, Wallet } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { AgentMark, productOf } from "./Agent";
import { AgentSignIn } from "./AgentSignIn";
import { api, q } from "./api";
import { TOP_UP, amounts, outOfMoney, paysByUse, readAt } from "./balance";
import { Menu, Opens, Progress, Tip } from "./controls";
import { T, clock } from "./i18n";
import { leftOf, windowName } from "./model";
import { useReadings } from "./readings";
import { PRODUCT, cliOf, cliOfAgent } from "./signIn";
import { Going, PLANNERS, ToolLine, WhyNot, sizeText, useInstall } from "./Tools";
import type { Entity, MachineNode, Team, Tool, Worker } from "./types";
import { Icon, useAct, useSay } from "./ui";
import { isBuddy, troubleNow } from "./workbuddy";

const nameOf = (tool: Tool): string => PRODUCT[cliOf(tool.executor_type, tool.binary)] ?? tool.name.replace(/ (CLI|\(ACP\))$/, "");
/** The page knows a product by its card; a program has none yet. */
type Named = Pick<Tool, "binary" | "name" | "executor_type">;
const asEntity = (tool: Named): Entity => ({ id: tool.binary, kind: "agent", name: tool.name, provider: { type: tool.executor_type } }) as Entity;
const hue = (tool: Named) => ({ "--a": `var(--p-${productOf(asEntity(tool))})` }) as CSSProperties;

/** The mark of a program in its product's colour, for a list of them elsewhere. */
export const ToolMark = ({ tool, tile }: { tool: Named; tile?: boolean }) => <AgentMark tile={tile} entity={asEntity(tool)} />;

/** One that has to be installed or signed in to first, as a line of a list, with its mark and colour. */
export const ToolRow = ({ node, tool, refresh }: { node: MachineNode; tool: Tool; refresh: () => Promise<void> }) => <div className="ad out" style={hue(tool)}><ToolMark tool={tool} /><div><ToolLine node={node} tool={tool} refresh={refresh} update={false} /></div></div>;

/** The agents a computer has set up with this program: two of them share its sign-in and quota. */
export function agentsWith(node: MachineNode, tool: Tool): string[] {
  const cli = cliOf(tool.executor_type, tool.binary);
  const set = node.configured_executors.filter((x) => x.executor_type === tool.executor_type && (x.executor_type !== "acp" || cliOfAgent(x) === cli)).map((x) => x.agent_id);
  return [...new Set([...set, ...(tool.executor_type === "acp" || tool.executor_type === "custom" ? [] : node.executors.filter((x) => x.executor_type === tool.executor_type).map((x) => x.agent_id))])];
}

const PLAN: Record<string, string> = { prolite: "Pro Lite", chatgpt: "ChatGPT" };
const planName = (plan: string): string => PLAN[plan] ?? plan.charAt(0).toUpperCase() + plan.slice(1).replace(/_/g, " ");
/** The vendor's own command that says whose account it is. */
const TOLD_BY: Record<string, string> = { claude_code: "claude auth status", codex: "codex app-server · account/read" };

/** Whose account, or whose money. A CLI that does not say whose it is only counts as signed in. */
function Account({ tool, worker }: { tool: Tool; worker?: Worker }) {
  const account = worker?.account, who = account?.identity, balance = account?.balance;
  const line = (icon: ReactNode, what: ReactNode, end?: ReactNode) => <div className="whose">{icon}{what}<span className="grow" />{end}</div>;
  if (worker && paysByUse(worker) && !isBuddy(worker)) return line(<Wallet size={14} aria-hidden />, balance
    ? <b className={outOfMoney(account) ? "bad" : ""} title={readAt(balance)}>{amounts(balance)}</b> : <span>{T("还没读到余额", "No balance read yet")}</span>,
    tool.executor_type === "dsh" && outOfMoney(account) ? <a href={TOP_UP} target="_blank" rel="noreferrer">{T("去充值", "Top up")}</a> : <em>{T("按用量付费", "Paid by use")}</em>);
  const plan = who?.plan && <em className="plan">{planName(who.plan)}</em>;
  if (who?.email || who?.organization) return <div className="whose">
    <Opens plain className="ghost mail" label={T("登录信息", "The account")} face={<><UserRound size={14} aria-hidden /><span>{who.email ?? who.organization}</span></>}>{() => <>
      <h3>{T(`${nameOf(tool)} 的登录`, `The account of ${nameOf(tool)}`)}</h3><dl className="facts">
        {who.email && <><dt>{T("账号", "Account")}</dt><dd>{who.email}</dd></>}
        {who.plan && <><dt>{T("套餐", "Plan")}</dt><dd>{planName(who.plan)}</dd></>}
        {who.organization && <><dt>{T("组织", "Organization")}</dt><dd>{who.organization}</dd></>}
        {who.expires_at && <><dt>{T("有效到", "Valid until")}</dt><dd>{clock(who.expires_at)}</dd></>}
        {TOLD_BY[worker!.executor_type] && <><dt>{T("来自", "Told by")}</dt><dd><code>{TOLD_BY[worker!.executor_type]}</code></dd></>}</dl></>}</Opens>
    <span className="grow" />{plan}</div>;
  if (tool.login_state !== "logged_in") return null;
  if (account?.auth_mode === "api") return line(<KeyRound size={14} aria-hidden />, <span>API Key</span>, <em>{T("按用量付费", "Paid by use")}</em>);
  return line(<UserRound size={14} aria-hidden />, <Tip text={T("它的命令行不说是哪个账号", "Its command line does not say which account")}><span tabIndex={0}>{T("已登录", "Signed in")}</span></Tip>, plan);
}

/** What is left of each window, in the product's colour. */
function Quota({ worker }: { worker?: Worker }) {
  const windows = (worker?.account?.windows ?? []).flatMap((w) => { const left = leftOf(w); return left === null ? [] : [{ ...w, left: Math.round(left) }]; });
  if (!windows.length) return null;
  return <div className="lefts">{windows.map((w) => <div key={`${w.group ?? ""}${w.name}`} title={w.resets_at ? T(`${clock(w.resets_at)} 重置`, `Resets ${clock(w.resets_at)}`) : undefined}>
    <small>{windowName(w.name)}</small><i className={w.left < 20 ? "low" : ""}><u style={{ width: `${w.left}%` }} /></i><small>{T(`剩 ${w.left}%`, `${w.left}% left`)}</small></div>)}</div>;
}

/** The words every agent of one kind gets. Written on any of its cards, they change on all of them. */
function Note({ tool, text, limit, sharing, save }: { tool: Tool; text: string; limit: number; sharing: number; save: (text: string) => Promise<boolean> }) {
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const name = nameOf(tool);
  useEffect(() => { const el = box.current; if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); } }, [draft === null]);
  if (draft === null) return <button type="button" className={`brief ${text ? "" : "none"}`} onClick={() => setDraft(text)} aria-label={T(`编辑给所有 ${name} 的说明`, `Edit the note for every ${name}`)}>
    <span>{text || T(`给所有 ${name} 写一句说明`, `Write a line for every ${name}`)}</span><Pencil size={13} aria-hidden /></button>;
  const keep = async () => { setBusy(true); const done = draft.trim() === text || await save(draft); setBusy(false); if (done) setDraft(null); };
  return <form className="writing" onSubmit={(e) => { e.preventDefault(); void keep(); }}>
    <textarea ref={box} rows={3} maxLength={limit} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={T(`给所有 ${name} 的说明`, `Note for every ${name}`)} placeholder={T("例如：回答用中文，改动尽量小", "For example: keep changes small")}
      onKeyDown={(e) => { if (e.nativeEvent.isComposing) return; if (e.key === "Escape") setDraft(null); if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void keep(); } }} />
    <footer><AgentMark tile entity={asEntity(tool)} /><small>{sharing > 1 ? T(`${sharing} 个共用`, `Shared by ${sharing}`) : T("同类共用", "For all of its kind")}</small><span className="grow" />
      <button type="button" className="ghost s" onClick={() => setDraft(null)}>{T("取消", "Cancel")}</button><button className="pri s" disabled={busy}>{T("保存", "Save")}</button></footer></form>;
}

/** What the operator agrees to by letting it join. */
const AGREES: Record<string, () => string> = {
  opencode: () => T("免费模型会把代码发给模型提供方", "Its free models send the code to the model's provider"),
  codebuddy: () => T("做任务用你账户的 credits，代码会发给它的服务", "Its tasks use your account's credits and send the code to its service"),
};

export interface Notes { of: Record<string, string>; limit: number; /** False when it was not kept. */ save: (kind: string, text: string) => Promise<boolean>; sharing: (tool: Tool) => number }

/** `team`: that of the window's project; without a project, or before it has a team, there is nothing to join. */
export function AgentCard({ node, tool, projectId, team, notes, refresh }: { node: MachineNode; tool: Tool; projectId: string | null; team?: Team; notes?: Notes; refresh: () => Promise<void> }) {
  const say = useSay();
  const { busy, act } = useAct();
  const install = useInstall(node, tool, refresh);
  const cli = cliOf(tool.executor_type, tool.binary), name = nameOf(tool), ids = agentsWith(node, tool);
  const mine = node.executors.filter((x) => ids.includes(x.agent_id)).map((x) => ({ ...x, node_id: node.node_id, node_status: node.node_status })); // the list of computers leaves these out
  const worker = mine.find((x) => x.account?.identity || x.account?.balance || x.account?.windows?.length) ?? mine[0];
  const readings = useReadings(worker, false, { refresh, ws: { nodes: [node] } });
  const online = node.node_status === "ONLINE", out = tool.login_state === "logged_out";
  const here = team?.present?.some((id) => ids.includes(id)) ?? false;
  const apart = Boolean(team?.present?.length) && !here;
  const starting = here && online && !mine.length; // on the canvas, but its computer has not begun to run it
  const joins = apart && online && !out && !install.going && (PLANNERS.includes(cli) || tool.executor_type === "acp");
  const trouble = online && !out ? troubleNow(worker) : null;
  const word = install.going ? install.word : out ? T("没有登录", "Not signed in") : trouble ? trouble.title : install.updated ? T("已是最新", "Up to date")
    : starting ? T("正在启用", "Starting") : here ? T("在团队里", "On the team") : apart ? T("还没加入", "Not on the team") : T("可以用", "Ready");
  const join = () => void act(async () => {
    await api(`/api/live/projects/${q(projectId!)}/team`, "POST", { agreed: [tool.binary], ...(node.is_embedded ? {} : { node_id: node.node_id }) });
    await refresh();
    say(T(`${name} 加入了团队`, `${name} joined the team`));
  });
  const reads = online && readings.can.includes("account");
  return <article className={`agent ${out ? "out" : apart ? "apart" : ""} ${online ? "" : "dim"}`} style={hue(tool)} aria-label={name}>
    <header><AgentMark entity={asEntity(tool)} /><div><h3>{name}</h3><p><i className={`light ${trouble ? "wait" : starting ? "" : online && (here || (!apart && !out)) ? "ok" : ""}`} /><span title={trouble?.text}>{word}</span>
      {install.going ? <Going of={install.going} name={name} /> : <span className="ver">{tool.version?.match(/\d+(\.\d+)+/)?.[0]}</span>}</p></div>
      {(install.can || node.tailnet || reads) && <Menu align="end" trigger={<button type="button" className="ghost only more" aria-label={T(`${name} 的更多操作`, `More for ${name}`)}><Icon name="more" /></button>} entries={[
        install.can && { id: "update", label: T("更新", "Update"), hint: install.waits ? T("等另一个装完", "Waits for another installation") : undefined, icon: <Icon name="renew" />, off: install.busy || install.waits || install.going !== null, onPick: install.start },
        !!node.tailnet && { id: "there", label: T("更新", "Update"), hint: T("到那台电脑上更新", "Done on that computer"), icon: <Icon name="renew" />, off: true, onPick: () => undefined },
        reads && { id: "read", label: worker && paysByUse(worker) ? T("重新读余额", "Read the balance again") : T("重新读登录和额度", "Read the account and quota again"), icon: <Icon name="history" />, off: readings.busy("account"), onPick: () => readings.again("account") }]} />}</header>
    {install.going && <Progress bare label={name} percent={install.going.percent} />}
    <WhyNot install={install} />
    {out ? <AgentSignIn cli={cli} node={node} refresh={refresh} onPage told /> : <><Account tool={tool} worker={worker} /><Quota worker={worker} />
      {joins && <>{AGREES[cli] && <p className="sends"><Cloud size={14} aria-hidden />{AGREES[cli]!()}</p>}
        <button type="button" className="wide" disabled={busy} onClick={join}>{AGREES[cli] ? T("同意，让它加入", "Agree and add it") : T("让它加入", "Add it to the team")}</button></>}</>}
    {notes && !out && KINDS.includes(cli) && <Note tool={tool} text={notes.of[cli] ?? ""} limit={notes.limit} sharing={notes.sharing(tool)} save={(text) => notes.save(cli, text)} />}
  </article>;
}
/** Those the server keeps a note for (`ma_studio/agent_notes.py`). */
const KINDS = ["claude_code", "codex", "agy", "dsh", "codebuddy", "opencode"];

/** Not there yet: small and grey. While it is being installed it takes on its colour and the bar moves. */
export function Spare({ node, tool, refresh }: { node: MachineNode; tool: Tool; refresh: () => Promise<void> }) {
  const install = useInstall(node, tool, refresh);
  const { going, trouble } = install, name = nameOf(tool), busy = going !== null || install.checking;
  const what = T(`安装 ${name}`, `Install ${name}`);
  return <div className={`spare ${busy ? "going" : ""} ${install.failed && !busy ? "failed" : ""}`} style={hue(tool)} role="group" aria-label={name}><AgentMark entity={asEntity(tool)} />
    <div><b>{name}</b><small title={trouble?.text}>{going ? <>{install.word} · <Going of={going} name={name} /></> : install.checking ? T("装好了，正在检查", "Installed; checking") : install.failed ? T("没装好", "Not installed") : trouble && !install.can ? trouble.title : sizeText(cliOf(tool.executor_type, tool.binary)) || T("没有安装", "Not installed")}</small></div>
    {!busy && !install.failed && (install.can ? <Tip text={install.waits ? T("等另一个装完", "Waits for another installation") : `${what}\n${install.about}`}><button type="button" className="only" aria-disabled={install.busy || install.waits || undefined} aria-label={what} onClick={() => { if (!install.busy && !install.waits) install.start(); }}><Icon name="get" /></button></Tip>
      : trouble?.link ? <a href={trouble.link} target="_blank" rel="noreferrer">{T("下载 Node.js", "Get Node.js")}</a> : tool.docs_url && <a href={tool.docs_url} target="_blank" rel="noreferrer">{T("怎么安装", "How to")}</a>)}
    {busy && <Progress bare label={name} percent={going?.percent ?? null} />}
    <WhyNot install={install} /></div>;
}

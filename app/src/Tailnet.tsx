// Working together with one's own other computers over Tailscale: the card of that name on the page "Connections".
import { useQuery } from "@tanstack/react-query";
import { Laptop, Monitor, Smartphone } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode, type Ref } from "react";
import { ApiError, api, q } from "./api";
import { Progress, sure } from "./controls";
import { T } from "./i18n";
import { Icon } from "./icons";
import { LinkCard } from "./LinkCard";
import { client, get, readNow } from "./query";
import {
  askingText, detailText, entranceText, haltText, helperText, hostText, jobFailed, jobText, joinQuestion, leaveQuestion, offQuestion, pausedText, peerGroups, peersHint,
  requestMeans, requestText, stageOf, underWay, versionText, type Say,
} from "./tailnetText";
import { State } from "./State";
import { size } from "./sizes";
import type { MachineNode, Tailnet, TailnetAsking, TailnetHost, TailnetPeer, TailnetRequest } from "./types";
import { Command, useAct, useSay } from "./ui";

const ROUTE = "/api/live/tailnet";
const COMING_MS = 60_000;
const web = (url: string | null | undefined) => (url && /^https?:\/\//.test(url) ? url : undefined);

const KEY = ["tailnet"];

/** Read again after every event and, for what sends none (a command run in a terminal), every few seconds. */
export function useTailnet() {
  // A sign-in was started here and has no address yet: what the server said of it at first. When it says something else, it has ended.
  const [asked, setAsked] = useState<string | null>(null);
  // The name of a computer that was let in and has not come yet.
  const [coming, setComing] = useState<string | null>(null);
  const { data: doc = null, error } = useQuery({ queryKey: KEY, queryFn: get<Tailnet>(ROUTE), refetchInterval: ({ state: { data } }) => (data && (underWay(data, asked !== null) || coming !== null) ? 1500 : 10_000) });
  /** An action answers with the whole document; a reading that began before it is old. */
  const send = useCallback(async (path: string, body?: unknown) => {
    const next = await api<Tailnet>(`${ROUTE}/${path}`, "POST", body);
    await client.cancelQueries({ queryKey: KEY });
    client.setQueryData(KEY, next);
    return next;
  }, []);
  const settled = doc !== null && (doc.tailscale.state !== "needs_login" || doc.tailscale.login_url !== null || (!!asked && doc.tailscale.detail !== asked));
  useEffect(() => { if (settled) setAsked(null); }, [settled, asked]);
  const came = coming !== null && !!doc?.helpers.some((h) => h.name === coming);
  useEffect(() => {
    if (coming === null) return;
    if (came) return setComing(null);
    const timer = setTimeout(() => setComing(null), COMING_MS); // it asks every few seconds; after that it went away
    return () => clearTimeout(timer);
  }, [coming, came]);
  return { doc, error: error?.message ?? "", read: readTailnet, send, asked, setAsked, coming, setComing };
}
const readTailnet = () => readNow(KEY);
type Net = ReturnType<typeof useTailnet>;
type Go = (path: string, body?: unknown) => void;

/** A state in words, with what to do about it below. */
function Told({ say, children }: { say: Say; children?: ReactNode }) {
  return <><div className={`st ${say.tone}`} role="status"><i /><span>{say.text}</span></div>
    {say.todo && <p className="h">{say.todo}{web(say.link?.url) && <> <a href={web(say.link!.url)} target="_blank" rel="noreferrer">{say.link!.label}</a></>}</p>}
    {say.command && <Command text={say.command} />}{children}</>;
}

/** A computer in a list: its name, what there is to say about it, what can be done. */
function Computer({ name, say, notes = [], children }: { name: string; say?: Say | null; notes?: (string | false | undefined)[]; children?: ReactNode }) {
  return <div className="t tool pc"><div><b>{name}</b>{say && <span className={`st ${say.tone}`}><i /><span>{say.text}</span></span>}
    {[say?.todo, ...notes].filter(Boolean).map((note) => <small key={String(note)}>{note}</small>)}</div>{children}</div>;
}

/** Tailscale's mark: nine dots. */
export const Dots = () => <svg viewBox="0 0 16 16" aria-hidden="true">{[3, 8, 13].flatMap((y) => [3, 8, 13].map((x) => <circle key={`${x} ${y}`} cx={x} cy={y} r="1.75" fill="currentColor" stroke="none" opacity={y === 8 || (y === 13 && x === 8) ? 1 : 0.32} />))}</svg>;

/** This computer, the other ones and the phones; a line is whole where something is really connected. */
function Mesh({ doc }: { doc: Tailnet }) {
  const others = [...new Set([...doc.helpers, ...doc.hosts.filter((h) => h.state !== "removed")].map((one) => one.name))], phones = doc.phones.list;
  const say = (names: string[], none: string, many: string) => (names.length > 1 ? many : names[0] ?? none);
  return <div className="mesh"><span><Laptop size={20} strokeWidth={1.6} aria-hidden="true" /><small title={doc.tailscale.computer}>{doc.tailscale.computer || T("这台电脑", "This one")}</small></span><i className={others.length ? "on" : ""} />
    <span><Monitor size={20} strokeWidth={1.6} aria-hidden="true" /><small title={others.join("\n")}>{say(others, T("别的电脑", "Others"), T(`${others.length} 台电脑`, `${others.length} computers`))}</small></span><i className={phones.length ? "on" : ""} />
    <span><Smartphone size={20} strokeWidth={1.6} aria-hidden="true" /><small title={phones.map((p) => p.name).join("\n")}>{say(phones.map((p) => p.name), T("手机", "Phone"), T(`${phones.length} 部手机`, `${phones.length} phones`))}</small></span></div>;
}

function Install({ doc: { tailscale, install }, busy, onInstall }: { doc: Tailnet; busy: boolean; onInstall: () => void }) {
  const large = install.download_bytes > 0 && size(install.download_bytes); // not known before the first download
  const failed = jobFailed(install);
  const page = web(install.download_page);
  if (install.supported) return <>{failed && <p className="err">{failed}</p>}
    <p className="h">{T("要先装 Tailscale，一个让你的电脑互相连上的免费软件。安装时 Windows 会问一次管理员权限。", "This needs Tailscale, a free program that links your computers. Windows asks for administrator rights once while it is installed.")}</p>
    <button type="button" className="pri wide" disabled={busy} onClick={onInstall}>{T("下载并启用", "Download and switch on")}{large && <small>{large}</small>}</button>
    {failed && page && <a className="btn ghost wide" href={page} target="_blank" rel="noreferrer">{T("自己下载", "Download it myself")}</a>}</>;
  if (tailscale.command) return <><p className="h">{T("要先装 Tailscale，一个让你的电脑互相连上的免费软件。在这台电脑的终端里运行，装好后这里会自动继续：", "This needs Tailscale, a free program that links your computers. Run this in a terminal on this computer; it goes on here once installed:")}</p>
    <Command text={tailscale.command} /></>;
  return <><p className="h">{T("要先装 Tailscale，一个让你的电脑互相连上的免费软件。在这台电脑上装好、打开，这里会自动继续。", "This needs Tailscale, a free program that links your computers. Install and open it on this computer; it goes on here by itself.")}</p>
    {page && <a className="btn pri wide" href={page} target="_blank" rel="noreferrer">{T("去下载 Tailscale", "Get Tailscale")}</a>}</>;
}

/** `first`: one button in sight is orange, not one for each of them. */
function Request({ one, first, busy, onAnswer }: { one: TailnetRequest; first: boolean; busy: boolean; onAnswer: (what: "approve" | "deny") => void }) {
  return <div className="ask"><b><State is="you" /><span>{requestText(one)}</span></b>
    <p>{one.account}<br />{T(`先看 ${one.name} 上是不是同一个数字：`, `First check that ${one.name} shows the same number:`)}</p>
    <p className="code">{one.code}</p><p>{requestMeans()}</p>
    <div className="acts"><button className={first ? "you" : ""} disabled={busy} onClick={() => onAnswer("approve")}>{T("同意", "Approve")}</button><button disabled={busy} onClick={() => onAnswer("deny")}>{T("拒绝", "Refuse")}</button></div></div>;
}

function Asking({ asking, busy, go }: { asking: TailnetAsking; busy: boolean; go: Go }) {
  const say = askingText(asking);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => box.current?.focus({ preventScroll: true }), []); // the button that was pressed is gone
  return <div ref={box} tabIndex={-1} role="group" aria-label={T(`加入 ${asking.name}`, `Joining ${asking.name}`)}>
    {say.code && <p className="code">{say.code}</p>}<Told say={say} />
    <div className="acts">{say.ended && asking.reason !== "already_joined" && <button disabled={busy} onClick={() => go("join", { peer_id: asking.peer_id })}>{T("再试一次", "Try again")}</button>}
      <button className="ghost" disabled={busy} onClick={() => go("join/cancel")}>{say.ended ? T("知道了", "Got it") : T("取消", "Cancel")}</button></div></div>;
}

function Host({ host, busy, go }: { host: TailnetHost; busy: boolean; go: Go }) {
  const leave = () => go(`hosts/${q(host.instance_id)}/leave`);
  return <Computer name={host.name} say={hostText(host)} notes={[...host.tasks.map((t) => T(`正在做「${t.title}」（${t.project}）`, `Working on “${t.title}” (${t.project})`)), versionText(host)]}>
    <button className="s" disabled={busy} onClick={async () => { if (host.state === "removed" || await sure(leaveQuestion(host))) leave(); }}>
      {host.state === "removed" ? T("知道了", "Got it") : host.state === "leaving" ? host.tasks.length ? T("不等了，现在离开", "Do not wait, leave now") : T("现在离开", "Leave now") : T("离开", "Leave")}</button></Computer>;
}

const MANY = 2;
function Peers({ doc, coming, busy, go }: { doc: Tailnet; coming: string | null; busy: boolean; go: Go }) {
  const { ready: found, without, off } = peerGroups(doc);
  const ready = found.filter((p) => p.name !== coming); // it is said above; "Join" would be the other direction
  const away = off.map((p) => <Computer key={p.id} name={p.name} notes={[T("离线", "Offline")]} />);
  const join = async (p: TailnetPeer) => { if (await sure(joinQuestion(p.name))) go("join", { peer_id: p.id }); };
  return <><h4 className="sub">{T("你的其他电脑", "Your other computers")}</h4>
    <p className="h">{peersHint(doc)}</p>
    {ready.map((p) => <Computer key={p.id} name={p.name} notes={[p.relation === "helper" && T("它已经在帮这台", "It already works for this one")]}><button className="s" disabled={busy} onClick={() => void join(p)}>{T("加入", "Join")}</button></Computer>)}
    {without.map((p) => <Computer key={p.id} name={p.name} notes={[T("没有打开 BrainSwat，或者没有在里面启用 Tailscale", "BrainSwat does not run there, or Tailscale is not switched on in it")]} />)}
    {off.length > MANY ? <details><summary>{T(`${off.length} 台不在线`, `${off.length} offline`)}</summary>{away}</details> : away}</>;
}

/** On, signed in and connected. */
function Together({ doc, nodes, onMachines, coming, busy, go, onAnswer }: {
  doc: Tailnet; nodes?: MachineNode[]; onMachines?: () => void; coming: string | null; busy: boolean; go: Go; onAnswer: (one: TailnetRequest, what: "approve" | "deny") => void;
}) {
  const { asking, requests, hosts, helpers } = doc;
  const entrance = entranceText(doc);
  return <>
    {entrance && <Told say={entrance}>{entrance.allow && <div className="acts"><button disabled={busy} onClick={() => go("allow")}>{T("允许别的电脑加入", "Let other computers join")}</button></div>}</Told>}
    {requests.map((one, i) => <Request key={one.id} one={one} first={!i} busy={busy} onAnswer={(what) => onAnswer(one, what)} />)}
    {coming && <div className="st run" role="status"><i /><span>{T(`已同意，正在等 ${coming} 连上…`, `Approved. Waiting for ${coming} to connect…`)}</span></div>}
    {helpers.length > 0 && <><h4 className="sub">{T("来帮这台电脑的", "They work for this computer")}</h4>
      {helpers.map((h) => <Computer key={h.node_id} name={h.name} say={helperText(nodes?.find((n) => n.node_id === h.node_id))}>{onMachines && <button className="s" onClick={onMachines}>{T("看电脑", "See computers")}</button>}</Computer>)}</>}
    {hosts.length > 0 && <><h4 className="sub">{T("这台电脑去帮的", "This computer works for them")}</h4>{hosts.map((h) => <Host key={h.instance_id} host={h} busy={busy} go={go} />)}</>}
    {asking ? <Asking key={asking.peer_id} asking={asking} busy={busy} go={go} /> : <Peers doc={doc} coming={coming} busy={busy} go={go} />}
  </>;
}

/** `nodes` and `onMachines`: where the page has them, how the computers that work for this one are, and the way to them. */
export function TailscaleCard({ net, nodes, onMachines, head }: { net: Net; nodes?: MachineNode[]; onMachines?: () => void; head?: Ref<HTMLHeadingElement> }) {
  const { doc, error, send, read, asked, setAsked, coming, setComing } = net;
  const { busy, act } = useAct();
  const say = useSay();
  const [wanted, setWanted] = useState(false); // one click downloads and switches on
  const go: Go = (path, body) => void act(async () => { try { await send(path, body); } catch (err) { void read(); throw err; } });
  const answer = (one: TailnetRequest, what: "approve" | "deny") => void act(async () => {
    try { await send(`requests/${q(one.id)}/${what}`); if (what === "approve") setComing(one.name); } catch (err) { void read(); throw err; }
  });
  const [pressed, setPressed] = useState(false); // looking by itself is not worth a word
  useEffect(() => { if (pressed && doc && !doc.looking && !busy) setPressed(false); }, [pressed, doc, busy]);
  const there = doc !== null && !doc.install.running && doc.tailscale.state !== "not_installed";
  useEffect(() => { if (!wanted || !there || busy) return; setWanted(false); if (!doc.enabled) go("enable", { enabled: true }); }, [wanted, there, busy]);
  useEffect(() => {
    if (asked === null) return;
    const timer = setTimeout(() => { setAsked(null); say(T("没有拿到登录地址，再试一次", "No sign-in address came. Try again"), true); }, 30_000);
    return () => clearTimeout(timer);
  }, [asked]);
  // While somebody looks at the list it is kept up to date: a computer on which BrainSwat was just opened appears by itself.
  const list = doc !== null && stageOf(doc) === "ready" && !doc.asking;
  useQuery({ queryKey: ["tailnet-look"], enabled: list, staleTime: 0, gcTime: 0, retry: false, refetchInterval: 30_000, refetchOnWindowFocus: "always", queryFn: () => send("look").then(() => null) });
  const card = { mark: <Dots />, name: "Tailscale", head };
  if (!doc) return <LinkCard {...card} on={false}>{error ? <p className="err">{error}</p> : <p className="h">{T("正在读取…", "Loading…")}</p>}</LinkCard>;

  const { tailscale, install } = doc;
  const stage = stageOf(doc, asked !== null);
  const detail = detailText(tailscale.detail);
  const pairs = pausedText(doc);
  const paused = pairs && <p className="h">{pairs}</p>;
  const enable = () => send("enable", { enabled: true });
  const signIn = () => void act(async () => { if (!doc.enabled) await enable(); setAsked(""); try { setAsked((await send("login")).tailscale.detail); } catch (err) { setAsked(null); throw err; } });
  const off = async () => { if (await sure(offQuestion(doc))) go("enable", { enabled: false }); };
  const job = jobText(install), doing = stage === "installing" ? job.text : stage === "signing" ? T("等你登录", "Waiting for you to sign in") : false;
  const looking = doc.looking && pressed;
  return <LinkCard {...card} on={stage === "ready"} busy={doing} more={[
    stage === "ready" && !doc.asking && { id: "look", label: looking ? T("正在找…", "Looking…") : T("重新查找", "Look again"), icon: <Icon name="renew" />, off: busy || looking, onPick: () => { setPressed(true); go("look"); } },
    doc.enabled && { id: "off", label: T("停用", "Switch off"), icon: <Icon name="close" />, danger: true, off: busy, onPick: () => void off() }]}>
    {stage !== "installing" && <Mesh doc={doc} />}
    {(stage === "install" || stage === "off") && <><p className="h">{T("你自己的几台电脑互相帮忙：一台上的任务，可以交给另一台的 Agent 做。", "Your own computers help each other: a task on one can be done by the agents of another.")}</p>{paused}</>}
    {stage === "installing" && <><Told say={job} />{install.step === "download" && <Progress bare label={job.text} percent={install.percent} />}
      {install.step !== "install" && <button type="button" className="wide" disabled={busy} onClick={() => { setWanted(false); go("install/cancel"); }}>{T("取消", "Cancel")}</button>}</>}
    {stage === "install" && <Install doc={doc} busy={busy} onInstall={() => void act(async () => {
      // A server that switches on only with Tailscale there refuses this one; the page does it once Tailscale has been installed.
      setWanted(true);
      if (!doc.enabled) await enable().catch((err: unknown) => { if (!(err instanceof ApiError) || err.status !== 409) throw err; });
      await send("install");
    })} />}
    {stage === "off" && <button type="button" className="pri wide" disabled={busy} onClick={() => (tailscale.state === "needs_login" && !tailscale.command ? signIn() : go("enable", { enabled: true }))}>
      {tailscale.state === "needs_login" && !tailscale.command ? T("登录并启用", "Sign in and switch on") : T("启用", "Switch on")}</button>}
    {stage === "signin" && detail && <div className="st wait" role="status"><i /><span>{detail}</span></div>}
    {stage === "signin" && (tailscale.command ? <><p className="h">{T("还要登录 Tailscale。在这台电脑的终端里运行，登录后这里会自动继续：", "Tailscale needs you to sign in. Run this in a terminal on this computer; it goes on here once you have:")}</p><Command text={tailscale.command} /></>
      : <><p className="h">{T("还要登录 Tailscale。每台电脑都用同一个账号。", "Tailscale needs you to sign in. Use the same account on every computer.")}</p><button type="button" className="pri wide" disabled={busy} onClick={signIn}>{T("登录", "Sign in")}</button></>)}
    {stage === "signing" && <><p className="h" role="status">{tailscale.login_url ? T("等你在网页上登录。每台电脑都用同一个账号", "Waiting for you to sign in on the page. Use the same account on every computer") : T("正在打开 Tailscale 的登录", "Getting the sign-in page")}</p>
      <div className="acts">{web(tailscale.login_url) && <a className="btn pri" href={web(tailscale.login_url)} target="_blank" rel="noreferrer">{T("打开登录页", "Open the sign-in page")}</a>}
        <button type="button" className="ghost" disabled={busy} onClick={() => { setAsked(null); go("login/cancel"); }}>{T("取消", "Cancel")}</button></div></>}
    {stage === "halted" && <Told say={haltText(doc)}>{paused}</Told>}
    {stage === "ready" && <Together doc={doc} nodes={nodes} onMachines={onMachines} coming={coming} busy={busy} go={go} onAnswer={answer} />}
    {stage === "ready" && tailscale.account && <p className="h account">{tailscale.account}</p>}
  </LinkCard>;
}

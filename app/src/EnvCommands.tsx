// What runs on an environment, on its card and in the card's details. The server tells of every begin, wait and end (`env_use`),
// and the page reads the list then. Commands that agents run past the environment tool are not in it.
import { queryOptions, useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useReducer, useState } from "react";
import { agentName, type Desk } from "./Actions";
import { AgentMark } from "./Agent";
import { api, q } from "./api";
import { FRESH, byOurClock, commandName, endedOtherwise, envState, lately, onCard, waitsFor } from "./env";
import { PHONE } from "./frame";
import { T, clock } from "./i18n";
import { Since } from "./Marks";
import { get, readNow } from "./query";
import { State, type Stand } from "./State";
import { took } from "./TaskWork";
import { plainTitle } from "./taskTalk";
import type { Entity, EnvCommand } from "./types";
import { Icon, useSay } from "./ui";

const KEY = ["env-commands"];
const query = queryOptions({ queryKey: KEY, queryFn: (at) => get<{ now: number; commands: EnvCommand<number>[] }>("/api/live/env-commands")(at).then(byOurClock) });
const NONE: EnvCommand[] = [];
/** Of every environment, the newest first. */
const useEnvCommands = (): EnvCommand[] => useQuery(query).data ?? NONE;

/** For the canvas: the same, and drawn again when a success has stood long enough. */
export function useCanvasCommands(): EnvCommand[] {
  const commands = useEnvCommands();
  const [, again] = useReducer((n: number) => n + 1, 0);
  const until = Math.min(...commands.map((c) => (c.state === "ok" ? Date.parse(c.ended_at!) + FRESH : 0)).filter((at) => at > Date.now()));
  useEffect(() => {
    if (!Number.isFinite(until)) return;
    const timer = setTimeout(again, until - Date.now() + 10);
    return () => clearTimeout(timer);
  }, [until]);
  return commands;
}

const STANDS: Record<EnvCommand["state"], Stand> = { waiting: "wait", running: "run", ok: "ok", failed: "bad", nothing: "gone", not_run: "gone", lost: "gone" };
const nameIn = (desk: Desk) => (c: EnvCommand) => commandName(c, agentName(desk, c.agent_id));

function CardRow({ command: c, desk }: { command: EnvCommand; desk: Desk }) {
  const say = useSay();
  const name = nameIn(desk)(c);
  const seen = useMutation({ mutationFn: () => api(`/api/live/env-commands/${q(c.id)}/dismiss`, "POST", {}), onSuccess: () => readNow(KEY), onError: (err) => say(err.message, true) });
  return <p className={c.stands ? "bad" : c.state === "waiting" ? "waits" : ""} title={[name, agentName(desk, c.agent_id), c.task_title && plainTitle(c.task_title)].filter(Boolean).join("\n")}>
    <State is={STANDS[c.state]} at={3} size={14} /><b>{name}</b>
    {c.state === "running" ? <Since at={c.began_at} label={name} /> : <small>{c.stands ? T("失败", "Failed") : c.state === "waiting" ? T("排队中", "Queued") : took(c.began_at, c.ended_at)}</small>}
    {c.stands && !PHONE && <button type="button" className="ghost only" disabled={seen.isPending} aria-label={T(`知道「${name}」失败了`, `Dismiss: “${name}” failed`)} title={T("知道了", "Got it")} onClick={() => seen.mutate()}><Icon name="close" size={12} /></button>}</p>;
}

/** On the card. What runs stands in the place of "Reachable", never in that of a problem. */
export function EnvBody({ env, commands, desk }: { env: Entity; commands: EnvCommand[]; desk: Desk }) {
  const now = envState(env.status);
  const { rows, more } = onCard(commands.filter((c) => c.env_id === env.id));
  return <>
    {(!rows.length || now.tone === "wait") && <div className={`st ${now.tone}`} title={[now.text, now.why].filter(Boolean).join("\n")}><i /><span>{now.text}</span></div>}
    {rows.length > 0 && <div className="cmds">{rows.map((c) => <CardRow key={c.id} command={c} desk={desk} />)}{more > 0 && <small>{T(`还有 ${more} 条`, `${more} more`)}</small>}</div>}
  </>;
}

/** Read now from the computer that ran it, and gone from here when it is closed again. */
function CommandText({ command: c }: { command: EnvCommand }) {
  const { data, error } = useQuery({ queryKey: ["env-command-text", c.id], queryFn: get<{ text: string | null; error: string; why: string }>(`/api/live/env-commands/${q(c.id)}/text`), staleTime: Infinity, gcTime: 0, retry: false });
  const code = c.exit_code !== null && T(`退出码 ${c.exit_code}`, `Exit code ${c.exit_code}`);
  if (!data) return <small role="status">{error ? error.message : T("正在从执行它的电脑读取…", "Reading it from the computer that ran it…")}</small>;
  return <>{data.text !== null && <code>{data.text}</code>}{data.error && <code className="bad">{data.error}</code>}
    <small role="status">{[code, data.text === null ? data.why : T("从执行它的电脑读取，密码已遮住", "Read from the computer that ran it, passwords hidden")].filter(Boolean).join(" · ")}</small></>;
}

function ListRow({ command: c, note, desk }: { command: EnvCommand; note: string; desk: Desk }) {
  const [open, setOpen] = useState(false);
  const agent = desk.entities.find((e) => e.kind === "agent" && (e.agent_id ?? e.id) === c.agent_id);
  const worker = desk.ws.snap.workers.find((w) => w.agent_id === c.agent_id);
  const name = nameIn(desk)(c), title = c.task_title ? plainTitle(c.task_title) : c.task_id;
  const canOpen = !PHONE && c.op !== null && c.state !== "waiting" && c.state !== "not_run";
  const toTask = (text: string) => <button type="button" className="link" onClick={() => desk.openTask(c.task_id)}>{text}</button>;
  const here = desk.ws.snap.snapshot?.runs.some((r) => r.tasks.some((t) => t.task_id === c.task_id)); // not a task of another project
  const face = <><AgentMark entity={agent} worker={worker} tile />
    <span><b>{name}</b><small>{c.op !== null && `${agentName(desk, c.agent_id)} · `}{canOpen || !here ? title : toTask(title)}{note && ` · ${note}`}</small></span>
    {c.ended_at ? <time title={c.state === "nothing" ? T("没有找到，或者条件不成立。这不算失败。", "Nothing was found, or a condition did not hold. This is no failure.") : undefined}>{endedOtherwise(c.state) ?? took(c.began_at, c.ended_at)}</time> : <Since at={c.began_at ?? c.asked_at} label={name} />}
    <State is={STANDS[c.state]} at={3} word={c.state === "ok" ? T("成功", "Succeeded") : c.state === "failed" ? T("失败", "Failed") : undefined} /></>;
  if (!canOpen) return <div className={`ran ${c.state === "waiting" ? "waits" : ""}`}>{face}</div>;
  return <><button type="button" className="ran" aria-expanded={open} onClick={() => setOpen(!open)}>{face}</button>
    {open && <div className="ranraw"><CommandText command={c} />{here && toTask(T("看这个任务", "Open the task"))}</div>}</>;
}

const FEW = 6;
/** In the card's details: what runs and waits, and what ran lately. */
export function EnvCommandList({ env, desk }: { env: Entity; desk: Desk }) {
  const [whole, setWhole] = useState(false);
  const commands = useEnvCommands().filter((c) => c.env_id === env.id);
  const old = [...commands].reverse();
  const running = old.filter((c) => c.state === "running"), waiting = old.filter((c) => c.state === "waiting"), past = lately(commands);
  return <><h4>{running.length + waiting.length ? T("正在跑", "Running now") : T("没有命令在跑", "No command is running")}</h4>
    {running.map((c) => <ListRow key={c.id} command={c} note={c.alone ? T("独占", "alone") : ""} desk={desk} />)}
    {waiting.map((c) => <ListRow key={c.id} command={c} note={waitsFor(c, running, nameIn(desk))} desk={desk} />)}
    {past.length > 0 && <><h4>{T("最近", "Lately")}</h4>
      {(whole ? past : past.slice(0, FEW)).map((c) => <ListRow key={c.id} command={c} note={clock(c.began_at ?? c.ended_at)} desk={desk} />)}
      {past.length > FEW && !whole && <button type="button" className="ghost ranmore" onClick={() => setWhole(true)}>{T(`再看 ${past.length - FEW} 条`, `${past.length - FEW} more`)}</button>}</>}</>;
}

// The page "Projects": every project there is, those on their way, and those put away. Without an open one it is what the window shows.
import { queryOptions, useQuery } from "@tanstack/react-query";
import { PackageOpen } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { AgentMark } from "./Agent";
import { SeeExample } from "./Example";
import { ActivityLine } from "./Moving";
import { BLOCKED } from "./Project";
import { ProjectCode, called } from "./ProjectCode";
import { waitsFor } from "./Side";
import { State } from "./State";
import { TakeOver } from "./TakeOver";
import { forgetOpening, useActivities, type Activity } from "./activity";
import { api, q } from "./api";
import { Menu, Tip, sure } from "./controls";
import { PHONE } from "./frame";
import { T, ago, clock } from "./i18n";
import { onTheComputer } from "./phoneText";
import { list } from "./placeText";
import { get, readNow } from "./query";
import type { Entity, ListedProject } from "./types";
import { Icon, Page, useAct, useSay } from "./ui";
import { useWays } from "./ways";

const projectsQuery = queryOptions({
  queryKey: ["projects"], queryFn: get<{ projects: ListedProject[] }>("/api/live/projects"),
  refetchInterval: 30_000, // the window hears only of its own project
});

const sites = (p: ListedProject): string => p.places.length === 1 ? [called(p.places[0]!), p.places[0]!.branch].filter(Boolean).join(" · ") : p.places.map(called).join(" + ");

/** Its name, while it is changed. */
function Naming({ project: p, onDone }: { project: ListedProject; onDone: () => void }) {
  const [name, setName] = useState(p.name), { act } = useAct(), sent = useRef(false);
  const save = () => {
    if (sent.current) return;
    sent.current = true;
    if (!name.trim() || name.trim() === p.name) return onDone();
    void act(async () => { await api(`/api/live/projects/${q(p.project_id)}`, "PATCH", { name: name.trim() }); await readNow(); }).then(onDone);
  };
  return <form className="what" onSubmit={(e) => { e.preventDefault(); save(); }}><input type="text" autoFocus value={name} maxLength={120} aria-label={T("项目名", "Project name")} onFocus={(e) => e.target.select()} onChange={(e) => setName(e.target.value)} onBlur={save}
    onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); sent.current = true; onDone(); } }} /></form>;
}

/** What waits for the user, what is at work, what is not delivered yet. */
function Marks({ p }: { p: ListedProject }) {
  const works = p.running ? T(`${p.running} 个任务在跑`, `${p.running} ${p.running === 1 ? "task is" : "tasks are"} running`) : p.planning ? T("规划者在回复", "The orchestrator is replying") : "";
  const left = p.undelivered ? T(`${p.undelivered} 个文件的改动还没交付`, `Changes to ${p.undelivered} ${p.undelivered === 1 ? "file" : "files"} are not delivered yet`) : "";
  return <span className="marks">{p.waiting > 0 && <Tip text={waitsFor(p.waiting)}><span tabIndex={0}><State is="you" word={waitsFor(p.waiting)} /></span></Tip>}{works && <Tip text={works}><span tabIndex={0}><State is="run" at={3} word={works} /></span></Tip>}
    {left && <Tip text={left}><span className="cnt" tabIndex={0} aria-label={left}><Icon name="diff" size={12} />{p.undelivered}</span></Tip>}</span>;
}

/** Projects whose code is on its way, begun in whatever window, and those that did not arrive. */
function OnTheirWay({ all }: { all: Activity[] }) {
  const { busy, act } = useAct(), running = all.filter((a) => a.state === "running").length, before = useRef(running);
  useEffect(() => { if (running < before.current) void readNow(); before.current = running; }, [running]); // one is there now
  return all.map((a) => <li key={a.key} className="coming"><header><b>{a.subject}</b>{a.state === "failed" && <button type="button" className="ghost only" disabled={busy} aria-label={T(`去掉 ${a.subject}`, `Remove ${a.subject}`)} title={T("去掉", "Remove")} onClick={() => void act(() => forgetOpening(a.id))}><Icon name="close" size={14} /></button>}</header><ActivityLine activity={a} /></li>);
}

export function Projects() {
  const ways = useWays(), say = useSay(), { busy, act } = useAct();
  const { data, error } = useQuery(projectsQuery);
  const openings = useActivities({ kind: "import" }).filter((a) => !PHONE && a.id.startsWith("sources:"));
  /** Those on their way, and those that failed and were not opened since. */
  const coming = openings.filter((a) => a.state === "running" || (a.state === "failed" && ![...openings, ...(data?.projects ?? []).map((p) => ({ subject: p.name, started_at: p.created_at }))].some((later) => later.subject === a.subject && later.started_at > a.started_at)));
  const [open, setOpen] = useState<string | null>(null), [naming, setNaming] = useState<string | null>(null), [ticked, setTicked] = useState<string[]>([]), [shelf, setShelf] = useState(false);
  if (!data) return error ? <Page title={T("项目", "Projects")}><p className="err">{error.message}</p></Page> : null;
  const live = data.projects.filter((p) => !p.archived), gone = data.projects.filter((p) => p.archived);
  const chosen = live.filter((p) => ticked.includes(p.project_id));

  const put = async (projects: ListedProject[], archived: boolean): Promise<ListedProject[]> => {
    const { results } = await api<{ results: { project_id: string; ok: boolean; message: string | null }[] }>("/api/live/projects/archive", "POST", { project_ids: projects.map((p) => p.project_id), archived });
    await readNow();
    const kept = results.filter((r) => !r.ok);
    if (kept.length) throw new Error(kept.map((r) => { const p = projects.find((one) => one.project_id === r.project_id)!; return `${p.name}：${p.open_runs ? T(...BLOCKED.unfinished_runs!) : r.message}`; }).join("\n"));
    return projects;
  };
  const away = (projects: ListedProject[]) => act(async () => {
    setTicked([]);
    // One that has work under way would be refused; the others go all the same.
    const [stay, go] = [projects.filter((p) => p.open_runs), projects.filter((p) => !p.open_runs)];
    if (go.length) await put(go, true);
    if (stay.length) say(T(`${list(stay.map((p) => p.name))} 还有没做完的任务，先停掉再归档`, `${list(stay.map((p) => p.name))}: there is unfinished work. Stop it first, then archive`), true);
    else say(go.length > 1 ? T(`${go.length} 个项目已归档，在这一页的最下面`, `${go.length} projects are archived, at the bottom of this page`) : T(`${go[0]!.name} 已归档，在这一页的最下面`, `${go[0]!.name} is archived, at the bottom of this page`), () => void act(() => put(go, false)));
  });
  const remove = (p: ListedProject) => act(async () => {
    const { counts, blockers } = await api<{ counts: Record<string, number>; blockers: { code: string; message: string }[] }>(`/api/live/projects/${q(p.project_id)}/deletion`);
    if (blockers.length) throw new Error(`${p.name}：${blockers.map((b) => (BLOCKED[b.code] ? T(...BLOCKED[b.code]!) : b.message)).join(T("；", "; "))}`);
    const { tasks, conversations: talks } = counts;
    const goes = list([T("BrainSwat 的这份代码", "BrainSwat's copy of its code"), tasks ? T(`${tasks} 个任务`, `${tasks} ${tasks === 1 ? "task" : "tasks"}`) : "", talks ? T(`${talks} 个对话`, `${talks} ${talks === 1 ? "conversation" : "conversations"}`) : "", p.undelivered === 0 ? "" : T("没交付的改动", "changes that are not delivered")].filter(Boolean));
    if (!await sure({ title: T(`删除 ${p.name}？`, `Delete ${p.name}?`), act: T("永久删除", "Delete for good"), danger: true, text: T(`会永久删除：${goes}。你自己的文件和仓库不动。`, `Deleted for good: ${goes}. Your own files and repositories stay.`) })) return;
    const { results: [done] } = await api<{ results: { ok: boolean; message: string | null; leftovers: string[] }[] }>("/api/live/projects/delete", "POST", { project_ids: [p.project_id] });
    await readNow();
    if (!done!.ok) throw new Error(done!.message ?? "");
    say(T(`${p.name} 已删除`, `${p.name} is deleted`));
  });

  const row = (p: ListedProject) => {
    const id = p.project_id, way = ways.projects.find((one) => one.id === id), wide = open === id;
    return <li key={id} className={ticked.includes(id) ? "tick1" : ""}><div className="prow">
      {!PHONE && <input type="checkbox" aria-label={T(`选中 ${p.name}`, `Select ${p.name}`)} checked={ticked.includes(id)} onChange={(e) => setTicked(e.target.checked ? [...ticked, id] : ticked.filter((x) => x !== id))} />}
      {naming === id ? <Naming project={p} onDone={() => setNaming(null)} /> : <button type="button" className="what" onClick={() => ways.choose(id)}><b><span>{p.name}</span>{id === ways.here ? <em>{T("现在打开的", "Open now")}</em> : way?.open && <em>{T("开在另一个窗口", "In another window")}</em>}</b><small>{p.has_code ? sites(p) : T("代码还没到", "Its code is not here yet")}</small></button>}
      <Marks p={p} /><span className="faces">{p.team.map((a) => <AgentMark key={a.agent_id} tile entity={{ id: a.agent_id, name: a.name, agent_id: a.agent_id, provider: { type: a.type } } as Entity} />)}</span>
      <time title={clock(p.last_activity)}>{ago(p.last_activity)}</time>
      {!PHONE && <><button type="button" className="ghost only" aria-label={T(`${p.name} 的代码`, `The code of ${p.name}`)} aria-expanded={wide} onClick={() => setOpen(wide ? null : id)}><Icon name={wide ? "down" : "into"} /></button>
        <Menu align="end" trigger={<button type="button" className="ghost only" aria-label={T(`${p.name} 的更多操作`, `More for ${p.name}`)}><Icon name="more" /></button>} entries={[
          ways.apart && id !== ways.here && !way?.open ? { id: "window", label: T("在新窗口打开", "Open in a new window"), icon: <Icon name="window" />, onPick: () => ways.apart!(id) } : false,
          { id: "name", label: T("改名", "Rename"), icon: <Icon name="edit" />, onPick: () => setNaming(id) },
          { id: "settings", label: T("项目设置", "Project settings"), hint: p.team.length ? undefined : T("先组建团队", "Set up its team first"), off: !p.team.length, icon: <Icon name="gear" />, onPick: () => ways.settingsOf(id) }, { id: "away", label: T("归档", "Archive"), icon: <Icon name="archive" />, onPick: () => void away([p]) }]} /></>}</div>
      {wide && <div className="sites"><ProjectCode projectId={id} /></div>}</li>;
  };
  const start = <button type="button" className={ways.here ? "" : "pri"} onClick={ways.openProject}>{live.length || coming.length ? <><Icon name="plus" size={14} />{T("打开项目", "Open a project")}</> : T("打开第一个", "Open the first one")}</button>;
  return <Page title={T("项目", "Projects")} end={PHONE ? null : chosen.length ? <><small>{T(`选了 ${chosen.length} 个`, `${chosen.length} selected`)}</small><button type="button" disabled={busy} onClick={() => void away(chosen)}><Icon name="archive" size={14} />{T("归档", "Archive")}</button><button type="button" className="ghost" onClick={() => setTicked([])}>{T("取消", "Cancel")}</button></> : (live.length > 0 || coming.length > 0) && start}>
    <ul className="projs"><OnTheirWay all={coming} />{live.map(row)}</ul>
    {!live.length && !coming.length && <div className="none1"><PackageOpen size={32} strokeWidth={1.3} aria-hidden /><b>{T("还没有项目", "No projects yet")}</b><p>{T("几个 Agent 一起改它的代码，每一步都看得见，你点头才交付。", "Several agents work on its code together. You see every step, and nothing is delivered without you.")}</p>
      {PHONE ? <p>{onTheComputer()}</p> : <>{start}<TakeOver start /><SeeExample /><button type="button" className="link" onClick={() => ways.connections("tailscale")}>{T("只让这台电脑帮别的电脑干活", "Only have this computer work for another one")}</button></>}</div>}
    {gone.length > 0 && !PHONE && <section className="grp"><button type="button" className="ghost shelf1" aria-expanded={shelf} onClick={() => setShelf(!shelf)}><Icon name={shelf ? "down" : "into"} size={14} />{T(`已归档 ${gone.length}`, `Archived ${gone.length}`)}</button>
      {shelf && <ul className="projs">{gone.map((p) => <li key={p.project_id}><div className="prow"><span className="what"><b><span>{p.name}</span></b><small>{sites(p)}</small></span><time title={clock(p.archived_at)}>{ago(p.archived_at)}</time>
        <button type="button" disabled={busy} onClick={() => void act(async () => { await put([p], false); say(T(`${p.name} 放回来了`, `${p.name} is back`)); })}>{T("放回来", "Put back")}</button>
        <button type="button" className="ghost only" disabled={busy} aria-label={T(`删除 ${p.name}`, `Delete ${p.name}`)} title={T("删除", "Delete")} onClick={() => void remove(p)}><Icon name="trash" size={14} /></button></div></li>)}</ul>}</section>}
  </Page>;
}

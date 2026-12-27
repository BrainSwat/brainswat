// The places the code of an open project comes from: another branch, another folder or address, one more, one less.
import { queryOptions, useMutation, useQuery } from "@tanstack/react-query";
import { FolderGit2, FolderOpen, GitBranch, Link2 } from "lucide-react";
import { useState } from "react";
import { Folders } from "./Folders";
import { ActivityLine } from "./Moving";
import { ChooseFolder } from "./OpenFolder";
import { Branch, Hint, NONE, Picking, newRow, placeQuery, some, useChosen, type Picked } from "./Places";
import { State } from "./State";
import { useActivities } from "./activity";
import { ApiError, api, q } from "./api";
import { Menu } from "./controls";
import { T, ago } from "./i18n";
import { nameProblem, repoName } from "./placeText";
import { client, get, readNow, snapshotQuery, useSnapshot } from "./query";
import type { CheckedPlace, CodePlace, CodePlaces, ListedPlace, PlacesChange, SuggestedCheck } from "./types";
import { Icon, useSay } from "./ui";
import { useWays } from "./ways";

const urlOf = (projectId: string) => `/api/live/projects/${q(projectId)}`;
export const codeQuery = (projectId: string) => queryOptions({ queryKey: ["code", projectId], queryFn: get<CodePlaces>(`${urlOf(projectId)}/places`) });
type Changed = CodePlaces & { change: PlacesChange; suggested_check?: SuggestedCheck | null };

/** What a place is called: its folder in the project, the repository, or the folder on the disk. */
export const called = (p: ListedPlace): string => p.folder ?? (p.url && repoName(p.url)) ?? (p.url?.replace(/\.git\/?$/, "") ?? p.path)?.split(/[\\/]/).filter(Boolean).pop() ?? T("没有记录代码来自哪里", "Where the code came from is not recorded");

/** What has to be decided before a place changes: its work that is not delivered, or changes nobody committed on the branch it goes to.
    Without `branch` the place goes. */
interface Ask { at: string; branch?: string; files?: number | null; loose?: NonNullable<CheckedPlace["uncommitted"]>; discard?: boolean }
interface Step { /** The place whose row shows how it goes. */ at: string; call: () => Promise<Changed>; done: string; /** What it was sent for, should it be asked first after all. */ ask?: Ask; /** Where it should move to. */ place?: string }

const WAS: Record<Exclude<PlacesChange["change"], "undo">, [string, string]> = {
  add: ["加了一处代码", "a place was added"], remove: ["去掉了一处代码", "a place was removed"], branch: ["换了分支", "another branch"], move: ["换了位置", "another folder or address"],
};

/** Where the code of a place is now, when the folder was moved or the repository has another address. */
function Elsewhere({ place: p, busy, onPick, onClose }: { place: CodePlace; busy: boolean; onPick: (place: string) => void; onClose: () => void }) {
  const dialog = useSnapshot()?.folder_dialog === true, was = p.url ?? p.path ?? "";
  const [text, setText] = useState(was), [browsing, setBrowsing] = useState(false);
  const typed = text.trim().replace(/^"(.*)"$/, "$1");
  return <div className="elsewhere" hidden={busy}>
    <form className="find1" onSubmit={(e) => { e.preventDefault(); if (typed && typed !== was) onPick(typed); }}><input type="text" autoFocus value={text} spellCheck={false} onChange={(e) => setText(e.target.value)} aria-label={p.url ? T("新的 Git 地址", "New Git address") : T("新的文件夹", "New folder")} />
      <button disabled={!typed || typed === was}>{T("换过去", "Change")}</button><button type="button" className="ghost only" aria-label={T("不换了", "Keep it")} onClick={onClose}><Icon name="close" size={14} /></button></form>
    {!p.url && (browsing ? <Folders start={p.path ?? ""} label={T("用这个文件夹", "Use this folder")} onClose={() => setBrowsing(false)} onPick={onPick} /> : <ChooseFolder dialog={dialog} main={false} start={p.path ?? ""} onBrowse={() => setBrowsing(true)} onPick={onPick} />)}
  </div>;
}

/** One place, and what can be done with it. */
function Site({ place: p, projectId, off, busy, moving, last, onBranch, onMove, onRemove }: {
  place: CodePlace; projectId: string; off: boolean; busy: boolean; moving: boolean; last: boolean; onBranch: (branch: string) => void; onMove: () => void; onRemove: () => void;
}) {
  const name = called(p), at = p.url ?? p.path ?? "", git = p.kind === "git_dir" || p.kind === "git_url";
  const { data, error, isPending } = useQuery({ ...placeQuery({ place: at, branch: p.branch ?? undefined, within: projectId }), enabled: git && !off && !p.missing });
  const cannot = error?.message ?? data?.error;
  return <div className="pk">{p.url && !repoName(p.url) ? <Link2 size={16} aria-hidden /> : p.kind === "folder" ? <FolderOpen size={16} aria-hidden /> : <FolderGit2 size={16} aria-hidden />}
    <span className="what"><b>{name}</b><small title={at}>{(p.url && repoName(p.url)) ?? at}{p.node_id && T(` · 在 ${p.node_id} 上`, ` · on ${p.node_id}`)}</small></span>
    {moving ? <span className="stands"><State is="run" at={3} /><small role="status">{T("正在换…", "Changing…")}</small></span>
      : git && !off && !p.missing && !cannot ? <Branch row={{ place: at, branch: p.branch ?? undefined, within: projectId }} found={data ?? { place: at, kind: p.kind as CheckedPlace["kind"], folder: name, branch: p.branch, warnings: [], error: null }} reading={isPending} disabled={busy || isPending} label={T(`${name} 用哪个分支`, `Branch of ${name}`)} onPick={onBranch} />
        : p.branch && <span className="stands" title={cannot ?? undefined}><GitBranch size={14} aria-hidden /><small>{p.branch}</small></span>}
    {!off && <Menu align="end" trigger={<button type="button" className="ghost only" disabled={busy} aria-label={T(`${name} 的更多操作`, `More for ${name}`)}><Icon name="more" size={14} /></button>} entries={[
      { id: "move", label: p.url ? T("换仓库地址", "Change the address") : T("换文件夹", "Change the folder"), icon: <Icon name="swap" />, onPick: onMove },
      { id: "off", label: T("从项目去掉", "Remove from the project"), hint: last ? T("项目至少要有一处代码", "A project needs one place at least") : undefined, icon: <Icon name="close" />, off: last, onPick: onRemove }]} />}</div>;
}

/** Places to add. The files of a project with one place lie at its top; with the second they get a folder. */
function Adding({ projectId, places, start, busy, onAdd, onClose }: {
  projectId: string; places: CodePlace[]; start: Picked; busy: boolean; onAdd: (bodies: object[], added: (n: number) => void) => void; onClose: () => void;
}) {
  const only = places.length === 1 && places[0]!.folder === null ? places[0]! : null;
  const [picked, setPicked] = useState(start);
  const [first, setFirst] = useState(() => (only ? called(only).split("/").pop()!.slice(0, 24) : ""));
  const chosen = useChosen(picked.rows, { id: projectId, folders: only ? [first.trim()] : places.map((p) => p.folder!) });
  const wrong = only && nameProblem(first, []), many = picked.rows.length;
  return <div className="adding"><Picking picked={picked} change={setPicked} chosen={chosen} busy={busy} has={(place) => places.some((p) => p.url === place)} />
    {only && many > 0 && <label className="nm">{T("现在的代码会放进一个文件夹，叫", "The code that is there now goes into a folder called")}<input type="text" value={first} disabled={busy} spellCheck={false} onChange={(e) => setFirst(e.target.value)} />{wrong && <span className="err">{wrong}</span>}</label>}
    {!busy && <footer>{many > 0 && <button type="button" disabled={!chosen.ok || Boolean(wrong)} onClick={() => onAdd(chosen.sources.map((source, i) => ({ ...source, open_again: Boolean(chosen.found[i]?.open_in?.length), ...(only && i === 0 ? { first_folder: first.trim() } : {}) })),
      (n) => setPicked((now) => ({ ...now, rows: now.rows.slice(n) })))}>{many > 1 ? T(`把 ${many} 处加进项目`, `Add ${many} places`) : T("加进项目", "Add it")}</button>}
      <button type="button" className="ghost" onClick={onClose}>{T("取消", "Cancel")}</button></footer>}
  </div>;
}

/** `adding`: begins with the choice of one more place. */
export function ProjectCode({ projectId, adding = false }: { projectId: string; adding?: boolean }) {
  const ways = useWays(), say = useSay();
  const { data, error, refetch } = useQuery(codeQuery(projectId));
  const [asks, setAsks] = useState<Ask | null>(null);
  const [away, setAway] = useState<string | null>(null); // the place that gets another folder or address
  const [more, setMore] = useState<Picked | null>(adding ? NONE : null);
  const [checks, setChecks] = useState<SuggestedCheck[]>([]);
  const activity = useActivities({ id: `places:${projectId}`, state: "running" })[0];
  const url = urlOf(projectId);

  const undo = () => step.mutate({ at: "", call: () => api<Changed>(`${url}/places/undo`, "POST"), done: T("撤销了", "Taken back") });
  const step = useMutation({
    mutationFn: (one: Step) => { setAsks(null); return one.call(); },
    onSuccess: (now, { done }) => {
      client.setQueryData(codeQuery(projectId).queryKey, now);
      setAway(null); setMore(null);
      if (now.suggested_check) setChecks((all) => [...all, now.suggested_check!]);
      void readNow();
      say([done, now.change.said].filter(Boolean).join(T("。", ". ")), now.last_change?.can_undo ? undo : undefined);
    },
    onError: (err, { ask }) => {
      void readNow(["code"]);
      const { code, places } = ((err as ApiError).detail ?? {}) as { code?: string; places?: { source_id: string; files: number | null }[] };
      if (code === "undelivered" && ask) setAsks({ ...ask, files: places?.find((p) => p.source_id === ask.at)?.files ?? null }); // since it was read
    },
  });
  const useCheck = useMutation({
    mutationFn: async (check: SuggestedCheck) => {
      const { projects } = await client.fetchQuery({ ...snapshotQuery(ways.here), staleTime: 0 });
      await api(`${url}/default-verification`, "PUT", { commands: [...projects.find((p) => p.project_id === projectId)?.config.default_verification_commands ?? [], check.command] });
      setChecks((all) => all.filter((one) => one !== check));
      await readNow(["snapshot"]);
    },
    onError: (err) => say(err.message, true),
  });
  if (!data) return error ? <p className="err">{error.message} <button type="button" className="link" onClick={() => void refetch()}>{T("再试一次", "Try again")}</button></p> : null;

  const { places, blocked, last_change: before } = data;
  const failed = step.error && !asks ? step.variables : null, going = failed ? undefined : activity; // that it is over is told a moment later
  const busy = step.isPending || going !== undefined;
  const code = ((step.error as ApiError | null)?.detail as { code?: string } | undefined)?.code ?? "";
  const go = async (ask: Ask) => {
    const p = places.find((one) => one.source_id === ask.at)!, { branch, discard } = ask;
    if (p.undelivered !== 0 && !discard) return setAsks({ ...ask, files: p.undelivered });
    if (branch === undefined) return step.mutate({ at: ask.at, ask, call: () => api<Changed>(`${url}/places/${q(ask.at)}${discard ? "?discard=true" : ""}`, "DELETE"), done: T(`${called(p)} 不在项目里了`, `${called(p)} is no longer in the project`) });
    if (p.kind === "git_dir" && !ask.loose) {
      const loose = await client.fetchQuery({ ...placeQuery({ place: p.path!, branch, within: projectId }), staleTime: 0 }).then((found) => found.uncommitted, () => null);
      if (loose?.available) return setAsks({ ...ask, loose });
    }
    step.mutate({ at: ask.at, ask, call: () => api<Changed>(`${url}/places/${q(ask.at)}`, "PUT", { branch, discard, uncommitted: Boolean(ask.loose) }), done: T(`换到 ${branch} 了`, `Now on ${branch}`) });
  };
  const add = (bodies: object[], added: (n: number) => void) => step.mutate({ at: "more", done: bodies.length > 1 ? T(`${bodies.length} 处代码加进来了`, `${bodies.length} places were added`) : T("加进来了", "It was added"), call: async () => {
    let last: Changed | undefined;
    for (const [i, body] of bodies.entries()) {
      if (last?.suggested_check) { const { suggested_check: check } = last; setChecks((all) => [...all, check]); }
      try { last = await api<Changed>(`${url}/places`, "POST", body); } catch (err) { added(i); throw err; } // those before it are in the project
    }
    return last!;
  } });

  return <div className="codes">
    {blocked && <Hint quiet={blocked.code === "not_here"}>{blocked.message}</Hint>}
    {places.map((p) => { const id = p.source_id, mine = asks?.at === id ? asks : null; return <div key={id}>
      <Site place={p} projectId={projectId} off={blocked !== null && blocked.code !== "busy"} busy={busy || blocked !== null} moving={step.isPending && step.variables.at === id} last={places.length === 1} onBranch={(branch) => void go({ at: id, branch })} onMove={() => { step.reset(); setAway(id); }} onRemove={() => void go({ at: id })} />
      {p.missing && <p className="err">{T("这个文件夹现在不在那里了。", "This folder is not there now.")}{!blocked && away !== id && <> <button type="button" className="link" onClick={() => { step.reset(); setAway(id); }}>{T("换文件夹", "Change the folder")}</button></>}</p>}
      {mine && mine.files !== undefined && !mine.discard && <Hint act={<><button type="button" onClick={() => { ways.choose(projectId); say(T("在画布上点「交付」", "Click Deliver on the canvas")); }}>{T("先去交付", "Deliver first")}</button>
        <button type="button" onClick={() => void go({ ...mine, discard: true })}>{mine.branch === undefined ? T("放弃改动并去掉", "Give them up and remove it") : T("放弃改动并换", "Give them up and change")}</button><button type="button" className="ghost only" aria-label={T("不换了", "Keep it")} onClick={() => setAsks(null)}><Icon name="close" size={14} /></button></>}>
        {mine.files === null ? T("这里可能还有没交付的改动", "There may be changes here that are not delivered") : T(`还有 ${mine.files} 个文件的改动没交付`, `Changes to ${mine.files} ${mine.files === 1 ? "file" : "files"} are not delivered`)}</Hint>}
      {mine?.loose && <Hint act={<><button type="button" onClick={() => void go(mine)}>{T("带上", "Bring them")}</button><button type="button" onClick={() => step.mutate({ at: id, ask: mine, call: () => api<Changed>(`${url}/places/${q(id)}`, "PUT", { branch: mine.branch, discard: mine.discard }), done: T(`换到 ${mine.branch} 了`, `Now on ${mine.branch}`) })}>{T("不带", "Leave them")}</button>
        <button type="button" className="ghost only" aria-label={T("不换了", "Keep it")} onClick={() => setAsks(null)}><Icon name="close" size={14} /></button></>}>{T(`${mine.branch} 上有 ${mine.loose.count} 处没提交的改动：`, `${mine.loose.count === 1 ? "1 change" : `${mine.loose.count} changes`} on ${mine.branch} ${mine.loose.count === 1 ? "is" : "are"} not committed: `)}{some(mine.loose.names, mine.loose.count)}</Hint>}
      {away === id && <Elsewhere place={p} busy={busy} onClose={() => { step.reset(); setAway(null); }} onPick={(place) => step.mutate({ at: id, place, call: () => api<Changed>(`${url}/places/${q(id)}`, "PUT", { place }), done: T("换好了，对话和记忆都留着", "Changed. Conversations and memory stay") })} />}
      {failed?.at === id && <p className="err" role="alert">{step.error!.message}{failed.place && code.startsWith("other_") && <> <button type="button" className="link" onClick={() => { setAway(null); setMore({ ...NONE, rows: [newRow(failed.place!)] }); step.reset(); }}>{T("加成新的一处", "Add it as another place")}</button></>}</p>}
    </div>; })}
    {going && <ActivityLine activity={going} />}
    {checks.map((check) => <Hint key={check.folder} quiet act={<><button type="button" disabled={useCheck.isPending} onClick={() => useCheck.mutate(check)}>{T("用上", "Use it")}</button><button type="button" className="ghost only" aria-label={T("不用", "Leave it")} onClick={() => setChecks((all) => all.filter((one) => one !== check))}><Icon name="close" size={14} /></button></>}>
      {T("用 ", "Check the work in ")}{T("", check.folder)}<code>{T("", " with ")}{check.command.cmd}</code>{T(` 验收 ${check.folder} 里的活？`, "?")}</Hint>)}
    {more && !blocked && <Adding projectId={projectId} places={places} start={more} busy={busy} onAdd={add} onClose={() => { step.reset(); setMore(null); }} />}
    {failed && !places.some((p) => p.source_id === failed.at) && <p className="err" role="alert">{step.error!.message}</p>}
    {!more && !blocked && <div className="foot1"><button type="button" className="ghost" disabled={busy} onClick={() => { step.reset(); setAsks(null); setMore(NONE); }}><Icon name="plus" size={14} />{T("加一处代码", "Add more code")}</button>
      {before && before.change !== "undo" && !busy && <small title={before.kept_ref}>{T("上次改动：", "Last change: ")}{T(...WAS[before.change])}{T("，", ", ")}{ago(before.at)}{before.can_undo && <> <button type="button" className="link" onClick={undo}>{T("撤销", "Undo")}</button></>}</small>}</div>}
  </div>;
}

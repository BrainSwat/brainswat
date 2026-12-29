// The places code comes from, while a project is opened or changed: finding one, and what each of them is. Nothing is done by choosing.
import { Combobox } from "@base-ui/react/combobox";
import { keepPreviousData, queryOptions, useQueries, useQuery } from "@tanstack/react-query";
import { Check, ChevronsUpDown, FolderGit2, FolderOpen, GitBranch, Link2, Lock, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { GitAccounts, GitHub, useGitHub } from "./Connect";
import { OpenedOnGitHub } from "./github";
import { githubReposQuery, watchRepoChoice, webUrl } from "./githubRepos";
import { Folders } from "./Folders";
import { ChooseFolder } from "./OpenFolder";
import { State } from "./State";
import { api, operation, q } from "./api";
import { Segments, Select } from "./controls";
import { SHELL } from "./frame";
import { T, clock, shortClock } from "./i18n";
import { canOpen, foldersOf, innerLeft, isAddress, list, openingLine, previewed, repoName, rowProblem, sourceOf, type Found, type Preview, type Row } from "./placeText";
import { readNow, useSnapshot } from "./query";
import { size } from "./sizes";
import type { CheckedPlace, ImportJob, MachineNode } from "./types";
import { Icon } from "./ui";

/* ---------------- what a place is ---------------- */

type Asked = Pick<Row, "place" | "branch" | "recorded" | "node"> & { /** Part of a branch's name. */ find?: string; /** Changed in this project, which has it already. */ within?: string };
const ask = async ({ place, branch, recorded, find, within }: Asked, signal: AbortSignal): Promise<CheckedPlace> =>
  (await api<{ places: CheckedPlace[] }>("/api/live/source-imports/check", "POST", { places: [{ place, branch, recorded, find }], project_id: within }, signal)).places[0]!;
const askNode = async (node: string, path: string): Promise<CheckedPlace> => {
  const { diag_id } = await api<{ diag_id: string }>(`/api/live/nodes/${q(node)}/import-preview`, "POST", { path });
  return previewed(path, node, (await operation(diag_id)).preview as Preview);
};
/** A folder here may change while it is looked at, so it is read again; a host or another computer is asked once, unless it said no. */
export const placeQuery = (row: Asked) => queryOptions({
  queryKey: ["place", row.place, row.branch, row.recorded, row.node, row.find, row.within],
  queryFn: ({ signal }) => (row.node ? askNode(row.node, row.place) : ask(row, signal)),
  staleTime: ({ state }) => ((row.node || isAddress(row.place)) && !state.data?.error ? 600_000 : 2000), retry: false,
});
const unread = (row: Row, err: Error): CheckedPlace => ({ place: row.place, kind: null, folder: "", branch: null, warnings: [], error: err.message });

let made = 0;
export const newRow = (place: string, more: Partial<Row> = {}): Row => ({ key: ++made, place, bring: true, ...more });

/** What was chosen and what the server says of it. `ok`: it can be opened as it is. `within`: the project it is added to, and
    the folders that has. */
export function useChosen(rows: Row[], within?: { id: string; folders: string[] }) {
  const before = useRef(new Map<number, CheckedPlace>()); // shown until the answer for the other branch is there
  const asked = useQueries({ queries: rows.map((row) => placeQuery({ ...row, within: within?.id })) });
  const found: Found[] = rows.map((row, i) => {
    const now = asked[i]!.data ?? (asked[i]!.error ? unread(row, asked[i]!.error) : undefined);
    if (now) before.current.set(row.key, now);
    return now ?? before.current.get(row.key);
  });
  const reading = asked.map((one) => one.isPending);
  const beside = within?.folders ?? null, folders = foldersOf(rows, found, beside);
  return { found, reading, folders, beside, again: (at: number) => void asked[at]?.refetch(), ok: !reading.includes(true) && canOpen(rows, found, folders, beside), sources: rows.flatMap((row, i) => (found[i] ? [sourceOf(row, found[i], folders[i]!)] : [])) };
}
export type Chosen = ReturnType<typeof useChosen>;

/** The value once it has stayed the same for a moment. */
function useSettled(value: string, ms: number): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => { const timer = setTimeout(() => setSettled(value), ms); return () => clearTimeout(timer); }, [value, ms]);
  return settled;
}

type OneBranch = { name: string; date: string | null };
/** A branch of a place, found by a part of its name. Of very many the server sends some and is asked for the rest. */
export function Branch({ row, found, reading, disabled, label, onPick }: { row: Asked; found: CheckedPlace; reading: boolean; disabled: boolean; label: string; onPick: (branch: string) => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const sent = found.branches ?? [], count = found.branch_count ?? sent.length, more = count > sent.length;
  const find = useSettled(text.trim(), 300);
  const asked = useQuery({ ...placeQuery({ ...row, find }), enabled: open && more && find !== "", placeholderData: keepPreviousData });
  const items = useMemo(() => [...new Map<string, OneBranch>([...sent, ...(find ? asked.data?.branches ?? [] : [])].map((b) => [b.name, b])).values()], [sent, find, asked.data]);
  const now = row.branch ?? found.branch ?? "";
  const looks = more && text.trim() !== "" && (find !== text.trim() || asked.isFetching);
  return <Combobox.Root items={items} value={items.find((b) => b.name === now) ?? null} itemToStringLabel={(b: OneBranch) => b.name} isItemEqualToValue={(a: OneBranch, b: OneBranch) => a.name === b.name} autoHighlight disabled={disabled}
    onValueChange={(b: OneBranch | null) => { if (b && b.name !== now) onPick(b.name); }} open={open} onOpenChange={setOpen} inputValue={text} onInputValueChange={(value, { reason }) => setText(reason === "input-change" ? value : "")}>
    <Combobox.Trigger className="select onbranch" aria-label={label} title={now}><GitBranch size={14} aria-hidden /><span className="now">{now || T("选分支", "Choose a branch")}</span>{reading ? <State is="run" at={3} size={14} word={T("正在看这个分支", "Looking at this branch")} /> : <ChevronsUpDown className="chev" size={14} />}</Combobox.Trigger>
    <Combobox.Portal><Combobox.Positioner className="pos" sideOffset={6} align="end" collisionPadding={8}><Combobox.Popup className="pop branches" aria-label={label}>
      <label className="find1"><Search size={14} aria-hidden /><Combobox.Input placeholder={T(`在 ${count} 个分支里找`, `Find in ${count} branches`)} aria-label={T("找分支", "Find a branch")} /></label>
      <Combobox.Empty className="none">{looks ? "" : T("没有这样的分支", "No branch like that")}</Combobox.Empty>
      <Combobox.List className="list">{(b: OneBranch) => <Combobox.Item key={b.name} value={b} className="item"><span className="grow">{b.name}</span>
        {b.name === found.checked_out ? <small>{T("现在检出的", "Checked out")}</small> : b.name === found.default_branch && <small>{T("默认", "Default")}</small>}{b.date && <time title={clock(b.date)}>{shortClock(b.date)}</time>}<Combobox.ItemIndicator className="tickmark"><Check size={14} /></Combobox.ItemIndicator></Combobox.Item>}</Combobox.List>
      <Combobox.Status className="none">{looks ? T("正在找…", "Looking…") : more && !text.trim() ? T(`先列出 ${sent.length} 个，写名字的一部分能找到其他的`, `${sent.length} are listed; type a part of a name to find the others`) : ""}</Combobox.Status>
    </Combobox.Popup></Combobox.Positioner></Combobox.Portal></Combobox.Root>;
}

const Pic = ({ found, place }: { found: Found; place: string }) => (repoName(found?.url ?? place) || found?.kind === "git_dir" ? <FolderGit2 size={16} aria-hidden /> : isAddress(place) ? <Link2 size={16} aria-hidden /> : <FolderOpen size={16} aria-hidden />);
export const Hint = ({ children, act, quiet }: { children: ReactNode; act?: ReactNode; quiet?: boolean }) => <div className={`hint1 ${quiet ? "quiet" : ""}`}><Icon name={quiet ? "file" : "warn"} size={14} /><span>{children}</span>{act}</div>;
/** The first three, and how many there are. */
export const some = (all: string[], n = all.length) => list(all.slice(0, 3)) + (n > 3 ? T(` 等 ${n} 个`, ` and ${n - 3} more`) : "");

/** The changes nobody has committed: whether they come along, and what never does. */
function Loose({ is: { count, names, available, reason, left_out: out }, bring, disabled, onBring }: { is: NonNullable<CheckedPlace["uncommitted"]>; bring: boolean; disabled: boolean; onBring: (bring: boolean) => void }) {
  return <>
    {available ? <label className="o loose1"><input type="checkbox" checked={bring} disabled={disabled} onChange={(e) => onBring(e.target.checked)} /><span>{T(`带上 ${count} 处没提交的改动`, `Bring the ${count} uncommitted ${count === 1 ? "change" : "changes"}`)}<small>{some(names, count)}</small></span></label>
      : <Hint>{T(`${count} 处没提交的改动不会带进来。`, `Uncommitted changes will not come along (${count}). `)}{reason}</Hint>}
    {out.key_count > 0 && <Hint quiet>{T("像密钥的文件留在原处：", "What looks like a key stays where it is: ")}{some(out.keys, out.key_count)}</Hint>}
    {out.filtered_count > 0 && <Hint quiet>{T("由 Git LFS 之类处理的文件留在原处：", "Files that go through Git LFS or the like stay where they are: ")}{some(out.filtered, out.filtered_count)}</Hint>}</>;
}

type Inner = NonNullable<CheckedPlace["repositories"]>;
/** Repositories inside. In a repository they are only named, so they can be opened beside it; a folder is read with all that is in
    it, so they take its place. */
function Inside({ found, inner, onInner }: { found: CheckedPlace; inner: Inner; onInner: (inner: Inner, instead: boolean) => void }) {
  const names = <b>{some(inner.map((one) => one.name))}</b>;
  if (found.kind === "folder") return <Hint act={<button type="button" onClick={() => onInner(inner, true)}>{T("各自保留历史", "Keep their history")}</button>}>{T("里面有 Git 仓库：", "It holds Git repositories: ")}{names}{T("。当成一个文件夹打开，它们的提交历史不会带过来", ". Opened as one folder, their history does not come along")}</Hint>;
  if (inner.length > 3) return <Hint act={<button type="button" onClick={() => onInner(inner, false)}>{T("都一起打开", "Open them all too")}</button>}>{T("里面的 ", "Repositories of their own inside will not come along: ")}{names}{T(" 是另外的仓库，不会跟着进来", "")}</Hint>;
  return inner.map((one) => <Hint key={one.path} act={<button type="button" onClick={() => onInner([one], false)}>{T("一起打开", "Open it too")}{one.branch && <small>{one.branch}</small>}</button>}>{T("里面的 ", "")}<b>{one.name}</b>{T(" 是另一个仓库，不会跟着进来", " inside is a repository of its own and will not come along")}</Hint>);
}

/** `alone`: the only place, so its files lie at the top and need no folder's name. `onGoTo`: where a project that has it already can be gone to instead. */
function PlaceRow({ row, at, chosen, alone, problem, line, disabled, onChange, onRemove, onFix, onLogin, onInner, onGoTo }: {
  row: Row; at: number; chosen: Chosen; alone: boolean; problem: string | null; line: ReturnType<typeof openingLine>; disabled: boolean; onChange: (next: Partial<Row>) => void; onRemove: () => void;
  onFix: () => void; onLogin: () => void; onInner: (inner: Inner, instead: boolean) => void; onGoTo?: (project: NonNullable<CheckedPlace["open_in"]>[number]) => void;
}) {
  const found = chosen.found[at], reading = chosen.reading[at]!, folder = chosen.folders[at]!;
  const place = found?.url ?? found?.path ?? row.place;
  const name = (alone ? found?.folder : folder) || place.split(/[\\/]/).filter(Boolean).pop()!;
  const inner = found && !disabled ? innerLeft(found, chosen.found) : [];
  const known = onGoTo && found?.open_in?.[0];
  const { seen } = (found ?? {}) as { seen?: Preview };
  return <li className={problem ? "bad" : ""}>
    <div className="pk"><span className="mark place"><Pic found={found} place={row.place} /></span>
      <span className="what">{alone || disabled || !found || found.error ? <b>{name}</b> : <input type="text" value={folder} spellCheck={false} onChange={(e) => onChange({ folder: e.target.value })} title={T("在项目里的文件夹名", "Folder name in the project")} aria-label={T(`${place} 在项目里的文件夹名`, `Folder name in the project for ${place}`)} />}
        <small title={place}>{repoName(place) ?? place}{row.node && T(` · 在 ${row.node} 上`, ` · on ${row.node}`)}{seen && ` · ${size(seen.total_bytes)}`}</small></span>
      {line ? <span className="stands"><State is={line.is} />{line.is !== "bad" && <small>{line.text}</small>}</span>
        : !found ? <span className="stands"><State is="run" at={3} /><small role="status">{T("正在看…", "Looking…")}</small></span>
          : !found.error && found.kind !== "folder" && (row.node ? <span className="stands"><GitBranch size={14} aria-hidden /><small>{found.branch}</small></span>
            : <Branch row={row} found={found} reading={reading} disabled={disabled} label={T(`${name} 用哪个分支`, `Branch of ${name}`)} onPick={(branch) => onChange({ branch })} />)}
      {!disabled && <button type="button" className="ghost only" onClick={onRemove} aria-label={T(`去掉 ${name}`, `Remove ${name}`)} title={T("去掉", "Remove")}><Icon name="close" size={14} /></button>}</div>
    {(problem || line?.is === "bad") && <p className="err" role="alert">{problem ?? line!.text}</p>}
    {found?.error && !disabled && <div className="acts"><button type="button" onClick={onFix}>{T("改一下", "Correct it")}</button><button type="button" disabled={reading} onClick={() => chosen.again(at)}>{T("再看一次", "Look again")}</button>
      {isAddress(row.place) && <button type="button" onClick={onLogin}>{T("连接账号", "Connect an account")}</button>}</div>}
    {found && !found.error && !disabled && <>
      {known && <Hint act={<button type="button" onClick={() => onGoTo!(known)}>{known.archived ? T(`放回 ${known.name}`, `Put ${known.name} back`) : T(`回到 ${known.name}`, `Go to ${known.name}`)}</button>}>
        {known.archived ? T("已经在归档的 ", "Open already, in the archived project ") : T("已经在 ", "Open already, in ")}<b>{known.name}</b>{T(" 里打开过", "")}</Hint>}
      {found.uncommitted && <Loose is={found.uncommitted} bring={row.bring} disabled={disabled} onBring={(bring) => onChange({ bring })} />}
      {found.warnings.map((text) => <Hint key={text}>{text}</Hint>)}
      {inner.length > 0 && <Inside found={found} inner={inner} onInner={onInner} />}</>}
  </li>;
}

/* ---------------- finding one ---------------- */

/** `node`: on another computer. */
interface Finding { from: "folder" | "github" | "url"; text: string; node: string }
/** What was chosen, and what is typed, so that a place that was wrong can be corrected. */
export interface Picked { rows: Row[]; finding: Finding }
export const NONE: Picked = { rows: [], finding: { from: "folder", text: "", node: "" } };

/** The repositories the login reaches, to tick. */
export function Mine({ installUrl, has, onAdd, onRemove }: { installUrl: string | null; has: (place: string) => boolean; onAdd: (place: string) => void; onRemove: (place: string) => void }) {
  const [find, setFind] = useState("");
  const [openedEmpty, setOpenedEmpty] = useState(false);
  const [openedMore, setOpenedMore] = useState(false);
  const { data, error, refetch } = useQuery(githubReposQuery);
  const url = webUrl(installUrl);
  if (error) return <div><p className="err">{error.message}</p><div className="acts"><button type="button" onClick={() => void refetch()}>{T("再试一次", "Try again")}</button></div></div>;
  if (!data) return <p className="h">{T("正在读取仓库…", "Reading your repositories…")}</p>;
  const all = data.installations.flatMap((i) => i.repositories), word = find.trim().toLowerCase();
  if (!all.length) {
    return <div className="ghnone">
      <p className="h">{T("登录成功了，但还没有在 GitHub 上选 BrainSwat 能看到的仓库。", "Signed in, but you have not chosen on GitHub which repositories BrainSwat may reach yet.")}</p>
      {url && <div className="acts"><a className="btn pri" href={url} target="_blank" rel="noreferrer" onClick={() => { watchRepoChoice(); setOpenedEmpty(true); }}>{T("选仓库", "Choose repositories")}</a></div>}
      {url && openedEmpty && <OpenedOnGitHub url={url} />}
    </div>;
  }
  const shown = all.filter((r) => r.full_name.toLowerCase().includes(word));
  const cut = data.truncated || data.installations.some((i) => i.truncated);
  return <><label className="find1"><Search size={14} aria-hidden /><input type="text" value={find} autoFocus onChange={(e) => setFind(e.target.value)} placeholder={T("找仓库", "Find a repository")} aria-label={T("找仓库", "Find a repository")} /></label>
    {shown.length > 0 && <div className="repos1">{shown.map((r) => { const on = has(r.clone_url); return <button type="button" key={r.full_name} aria-pressed={on} onClick={() => (on ? onRemove : onAdd)(r.clone_url)}><FolderGit2 size={16} aria-hidden /><b>{r.full_name}</b>
      {r.private && <Lock size={12} role="img" aria-label={T("私有", "Private")} />}<small>{!r.can_push && T("只读", "Read only")}</small><i className="tick">{on && <Icon name="check" size={12} />}</i></button>; })}</div>}
    {(cut || !shown.length || url) && <div className="ghmore">
      <p className="h">{cut ? T("仓库太多，没有全部列出；没列出的用 Git 地址打开。", "Not all are listed; open the others by their Git address. ") : !shown.length ? T("没有这样的仓库。", "No repository like that. ") : T("没看到想要的仓库？", "Don't see the one you want? ")}
        {url && <a href={url} target="_blank" rel="noreferrer" onClick={() => { watchRepoChoice(); setOpenedMore(true); }}>{T("去 GitHub 选仓库", "Choose repositories on GitHub")}</a>}</p>
      {url && openedMore && <OpenedOnGitHub url={url} />}
    </div>}</>;
}

/** Where the code is. `others`: computers that could hand over a folder of theirs. */
function FindPlace({ finding, set, dialog, github, others, has, onAdd, onRemove }: {
  finding: Finding; set: (next: Partial<Finding>) => void; dialog: boolean; github: ReturnType<typeof useGitHub>; others: MachineNode[]; has: (place: string) => boolean; onAdd: (place: string, node?: string) => void; onRemove: (place: string) => void;
}) {
  const [browsing, setBrowsing] = useState(false);
  const { from, text } = finding, node = others.find((n) => n.node_id === finding.node);
  const typed = text.trim().replace(/^"(.*)"$/, "$1"), start = isAddress(typed) ? "" : typed;
  const system = node?.host_os ?? navigator.userAgent, example = /win/i.test(system) ? "D:\\code\\shop" : /mac/i.test(system) ? "/Users/me/code/shop" : "/home/me/code/shop";
  const add = (place: string) => { if (!place) return; onAdd(place, isAddress(place) ? undefined : node?.node_id); set({ text: "" }); setBrowsing(false); };
  const field = (icon: ReactNode, hint: string, label: string) => <form className="find1" onSubmit={(e) => { e.preventDefault(); add(typed); }}>{icon}<input key={from + (node?.node_id ?? "")} type="text" autoFocus={from === "url" || node !== undefined} value={text} spellCheck={false} onChange={(e) => set({ text: e.target.value })} placeholder={hint} aria-label={label} />{typed && <button>{T("加上", "Add")}</button>}</form>;
  return <><Segments label={T("从哪里", "From where")} value={from} onPick={(next) => { set({ from: next, text: "" }); setBrowsing(false); }} options={[{ value: "folder", name: T("文件夹", "Folder") }, { value: "github", name: "GitHub" }, { value: "url", name: T("Git 地址", "Git address") }]} />
    {from === "github" && (github.status?.enabled && github.status.state === "connected" ? <Mine installUrl={github.status.install_url} has={has} onAdd={onAdd} onRemove={onRemove} /> : <div><GitHub {...github} /></div>)}
    {from === "folder" && <>
      {others.length > 0 && <label className="onwhich">{T("在哪台电脑上", "On which computer")}<Select value={node?.node_id ?? ""} onChange={(e) => { set({ node: e.target.value }); setBrowsing(false); }}><option value="">{T("这台电脑", "This computer")}</option>{others.map((n) => <option key={n.node_id}>{n.node_id}</option>)}</Select></label>}
      {!node && (browsing ? <Folders start={start} label={T("加上这个文件夹", "Add this folder")} onClose={() => setBrowsing(false)} onPick={add} /> : <ChooseFolder dialog={dialog} main={false} start={start} onBrowse={() => setBrowsing(true)} onPick={add}
        big={<><FolderOpen size={24} strokeWidth={1.5} aria-hidden /><b>{T("选文件夹", "Choose a folder")}</b>{SHELL && <small>{T("也可以拖进来", "or drop it here")}</small>}</>} />)}
      {!browsing && field(<FolderOpen size={14} aria-hidden />, example, node ? T(`${node.node_id} 上的完整路径`, `Full path on ${node.node_id}`) : T("或者写完整路径", "Or its full path"))}</>}
    {from === "url" && field(<Link2 size={14} aria-hidden />, "https://gitlab.example.com/team/app.git", T("Git 地址", "Git address"))}</>;
}

/** Finding places, and the list of those that were found. `others`: as in `FindPlace`. `busy`: they are being opened, `job` tells how
    far each is. `onInstead`: the repositories inside take the place of the folder around them. `has`: it is in the project already. */
export function Picking({ picked, change, chosen, others = [], busy = false, job, note, has = () => false, onInstead, onGoTo }: {
  picked: Picked; change: (next: (now: Picked) => Picked) => void; chosen: Chosen; others?: MachineNode[]; busy?: boolean; job?: ImportJob; note?: ReactNode; has?: (place: string) => boolean;
  onInstead?: () => void; onGoTo?: (project: NonNullable<CheckedPlace["open_in"]>[number]) => void;
}) {
  const github = useGitHub(), dialog = useSnapshot()?.folder_dialog === true;
  const [login, setLogin] = useState(false);
  const { rows, finding } = picked;
  const set = (next: Partial<Finding>) => change((now) => ({ ...now, finding: { ...now.finding, ...next } }));
  const drop = (gone: (r: Row) => boolean) => change((now) => ({ ...now, rows: now.rows.filter((r) => !gone(r)) }));
  const add = (place: string, node?: string) => { if (!rows.some((r) => r.place === place && r.node === node)) change((now) => ({ ...now, rows: [...now.rows, newRow(place, { node })] })); };
  return <>
    {!busy && <FindPlace finding={finding} set={set} dialog={dialog} github={github} others={others} has={(place) => has(place) || rows.some((r) => r.place === place)} onAdd={add} onRemove={(place) => drop((r) => r.place === place)} />}
    {note}
    {rows.length > 0 && <ul className="picked">{rows.map((r, i) => <PlaceRow key={r.key} row={r} at={i} chosen={chosen} alone={rows.length === 1 && !chosen.beside} disabled={busy} problem={busy ? null : rowProblem(i, rows, chosen.found, chosen.folders, chosen.beside)} line={job ? openingLine(job, chosen.folders[i]!) : null}
      onChange={(next) => change((now) => ({ ...now, rows: now.rows.map((x) => (x.key === r.key ? { ...x, ...next } : x)) }))} onRemove={() => drop((x) => x.key === r.key)} onLogin={() => setLogin(true)} onGoTo={onGoTo}
      onFix={() => { drop((x) => x.key === r.key); set({ from: isAddress(r.place) ? "url" : "folder", text: r.place, node: r.node ?? "" }); }}
      onInner={(inner, instead) => { if (instead) onInstead?.(); change((now) => { const more = inner.map((one) => newRow(one.path, { branch: one.branch ?? undefined, recorded: one.recorded ?? undefined })); return { ...now, rows: now.rows.flatMap((x) => (x.key !== r.key ? [x] : instead ? more : [x, ...more])) }; }); }} />)}</ul>}
    {login && <GitAccounts onClose={() => { setLogin(false); void github.read(); void readNow(["github"]); void readNow(["place"]); }} />}</>;
}

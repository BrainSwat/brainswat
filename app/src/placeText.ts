// Several places in one project: the names of their folders, and what is said about each of them. No React here.
import type { ApiError } from "./api";
import { T } from "./i18n";
import type { CheckedPlace, DeliveredPlace, ImportJob, JointDelivery, PlaceDelivery, PlannedPlace, Source, SyncedPlace } from "./types";

export const newKey = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
export const isAddress = (place: string) => /^(https?:\/\/|git@|ssh:\/\/)/.test(place);
export const list = (names: string[]) => names.join(T("、", ", "));

/* ---------------- opening ---------------- */

export const projectIdFrom = (name: string, taken: string[]): string => {
  const base = name.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").slice(0, 28).replace(/^-+|-+$/g, "") || "project"; // the Broker takes 2 to 32
  let id = base.length < 2 ? `${base}-1` : base;
  for (let n = 2; taken.includes(id); n += 1) id = `${base}-${n}`;
  return id;
};

/** Why a computer refused to hand over a folder, for the refusals an operator can act on; others come as the Worker put them. */
export const REFUSED: Record<string, [string, string]> = {
  not_absolute: ["请填写那台电脑上的完整路径。", "Enter the full path on that computer."],
  no_commits: ["这个 Git 仓库还没有提交，先提交一次。", "This Git repository has no commits yet. Commit once first."],
  // what a Git address was refused for
  invalid_address: ["请填写 https:// 开头的 Git 地址，或这台电脑上文件夹的完整路径。不支持 SSH 地址。", "Enter a Git address that starts with https://, or a folder's full path on this computer. SSH addresses are not supported."],
  unreachable: ["连不上这个地址。检查地址和网络，再试一次。", "This address cannot be reached. Check it and the network, then try again."],
  not_found: ["没有找到。检查地址或路径。", "Nothing was found there. Check the address or path."],
  timeout: ["太久没有回应，已停止。再试一次。", "It took too long to answer and was stopped. Try again."],
  empty_repository: ["这个仓库还没有任何提交。", "This repository has no commits yet."],
  changed: ["文件夹刚刚变了，请再看一次。", "The folder changed just now. Look at it again."],
  too_wide: ["这是那台电脑的主目录或者整个磁盘，不能当成一个项目。填里面放代码的那个文件夹。", "This is a home folder or a whole drive on that computer, not one project. Enter the folder inside it that holds the code."],
  over_limit: ["文件太多或太大。把依赖和构建产物加进 .gitignore 再试。", "Too many or too large files. Add dependencies and build output to .gitignore and try again."],
};
/** What went wrong with a folder on another computer, in our own words where there are some. */
export const plain = (err: unknown): string => {
  const detail = (err as ApiError).detail as { code?: string; refusal?: { code?: string } } | undefined;
  const code = detail?.refusal?.code ?? detail?.code ?? "";
  return REFUSED[code] ? T(...REFUSED[code]) : (err as Error).message;
};

const MAX_NAME = 24;
const RESERVED = /^(con|prn|aux|nul|conin\$|conout\$|(com|lpt)[0-9¹²³])$/i;
/** The name as a file system that ignores case compares it. */
const nameKey = (name: string) => name.normalize("NFC").toLowerCase().normalize("NFC");

/** What the server will refuse in a folder's name, said while it is typed; null when it is fine. */
export function nameProblem(typed: string, others: string[]): string | null {
  const name = typed.normalize("NFC");
  const bad = [...name].find((ch) => '<>:"/\\|?*[]'.includes(ch) || (ch !== " " && /[\p{C}\p{Z}]/u.test(ch)));
  if (!name.trim()) return T("请填写文件夹名", "Enter a folder name");
  if ([...name].length > MAX_NAME) return T(`文件夹名最多 ${MAX_NAME} 个字符`, `A folder name can have at most ${MAX_NAME} characters`);
  if (bad) return T(`文件夹名里不能有“${bad}”`, `A folder name cannot contain “${bad}”`);
  if (/^[ -]|[ .]$/.test(name)) return T("文件夹名不能以空格或“-”开头，也不能以空格或“.”结尾", "A folder name cannot start with a space or “-”, or end with a space or “.”");
  if (RESERVED.test(name.split(".")[0]!.trimEnd()) || /^\.git|^git~\d+$/i.test(name)) return T("这个名字是系统或 Git 保留的，请换一个", "The system or Git reserves this name. Choose another");
  if (others.some((other) => nameKey(other) === nameKey(name))) return T("别的地方已经用了这个名字", "Another place has this name already");
  return null;
}

/** The proposed name, or the next free one like it: every place of a project needs its own. */
export function freeName(proposed: string, others: string[]): string {
  const used = new Set(others.map(nameKey));
  let name = proposed;
  for (let n = 2; used.has(nameKey(name)); n += 1) name = `${[...proposed].slice(0, MAX_NAME - `-${n}`.length).join("").replace(/[ .-]+$/, "")}-${n}`;
  return name;
}

/** One place that was chosen. `folder`: the name the user gave it; `bring`: what is not committed there comes along; `recorded`:
    the commit the repository around it names; `node`: it is on that computer. */
export interface Row { key: number; place: string; branch?: string; folder?: string; bring: boolean; recorded?: string; node?: string }
/** What the server found there; undefined while it looks. */
export type Found = CheckedPlace | undefined;
const where = (found: Found) => found && (found.url ?? found.path ?? found.place);

/** What each place is called in the project: as the user says, or as proposed; every place needs a name of its own.
    `beside`, here and below: the folders of the project they are added to, null when it is opened with them. */
export function foldersOf(rows: Row[], found: Found[], beside: string[] | null = null): string[] {
  const used = [...(beside ?? []), ...rows.flatMap((row) => row.folder ?? [])];
  return rows.map((row, i) => {
    if (row.folder !== undefined || !found[i]) return row.folder ?? "";
    const name = freeName(found[i].folder, used);
    used.push(name);
    return name;
  });
}

/** Why the project cannot be opened with this place as it is; null when it can, or while it is being looked at. */
export function rowProblem(at: number, rows: Row[], found: Found[], folders: string[], beside: string[] | null = null): string | null {
  const now = found[at];
  if (!now) return null;
  if (now.error) return now.error;
  if (rows.length === 1 && !beside) return null; // its files lie at the top of the project
  if (rows[at]!.node) return T("别的电脑上的文件夹只能单独打开，把其他几处去掉。", "A folder on another computer can only be opened on its own. Remove the other places.");
  if (found.slice(0, at).some((other) => where(other) === where(now))) return T("这个地方已经在上面了", "This place is listed above already");
  return nameProblem(folders[at]!, [...(beside ?? []), ...folders.slice(0, at)]);
}
export const canOpen = (rows: Row[], found: Found[], folders: string[], beside: string[] | null = null): boolean => rows.length > 0 && rows.every((_, i) => found[i] && !rowProblem(i, rows, found, folders, beside));

/** A place as the server is asked to open it. */
export const sourceOf = (row: Pick<Row, "place" | "bring">, found: CheckedPlace, folder: string) => ({
  place: row.place, folder, ...(found.branch ? { branch: found.branch } : {}), ...(row.bring && found.uncommitted?.available ? { uncommitted: true } : {}),
});

/** The repositories inside that are not on the list yet. In a repository they are only named, so they lie beside it; a folder is
    read with everything in it, so they take its place, each with its history. */
export const innerLeft = (found: CheckedPlace, all: Found[]) => (found.repositories ?? []).filter((one) => !all.some((other) => other?.path === one.path));

/** `owner/name` for a repository on GitHub. */
export const repoName = (url: string): string | null => url.match(/^https:\/\/github\.com\/([^/]+\/[^/]+?)(?:\.git)?\/?$/i)?.[1] ?? null;

/** Its branch, where that has a name the server takes. */
export const branchFor = (name: string | null): string => (name && /^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$/.test(name) && !/\.\.|\.lock$|\/$/.test(name) ? name : "main");
/** What a folder on another computer is, in the same words as one here. */
export interface Preview { commit: string; head_branch: string | null; file_count: number; total_bytes: number; source: string; uncommitted?: number; nested_repos?: string[]; nested_repo_count?: number; key_files?: string[] }
export function previewed(path: string, node: string, seen: Preview): CheckedPlace & { seen: Preview } {
  const inner = seen.nested_repos ?? [], keys = seen.key_files ?? [];
  return {
    seen, place: path, path, kind: seen.source === "git" ? "git_dir" : "folder", folder: path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || "project", branch: seen.head_branch, error: null,
    warnings: [
      ...(seen.uncommitted ? [T(`${seen.uncommitted} 处没提交的改动带不过来，先在 ${node} 上提交。`, `Changes that are not committed (${seen.uncommitted}) cannot come along. Commit them on ${node} first.`)] : []),
      ...(inner.length ? [T(`里面的 ${list(inner)} 是另外的仓库，不会跟着进来。`, `Repositories of their own inside will not come along: ${list(inner)}.`)] : []),
      ...(keys.length ? [T(`密钥和 .env 文件留在原处：${list(keys)}。`, `Key and .env files stay where they are: ${list(keys)}.`)] : []),
    ],
  };
}

/** How far the opening is with one place. */
export function openingLine(job: ImportJob, folder: string): { is: "wait" | "run" | "ok" | "bad"; text: string } | null {
  const at = job.sources.length === 1 ? job.sources[0] : job.sources.find((source) => nameKey(source.folder) === nameKey(folder));
  if (at?.state === "FAILED") return { is: "bad", text: at.message || T("代码没取到", "Its code did not arrive") };
  if (!at || job.status === "FAILED") return null;
  return at.state === "READY" ? { is: "ok", text: T("好了", "Ready") } : at.state === "FETCHING" ? { is: "run", text: T("正在取代码", "Getting its code") } : { is: "wait", text: T("排队中", "Queued") };
}

/* ---------------- what a place is, and what delivery does there ---------------- */

export const placeOf = (source: Source): string =>
  (source.url ?? source.path ?? "") + (source.node_id ? T(`（在 ${source.node_id} 上）`, ` (on ${source.node_id})`) : "");

/** What delivery does at a place, in a few words. */
export function goesTo(d: PlaceDelivery, node?: string | null): string {
  switch (d.kind) {
    case "pull_request": return d.repository ? T(`开一个合到 ${d.repository} ${d.base ?? ""} 的 PR`, `Pull request into ${d.base ?? "the main branch"} of ${d.repository}`) : T("开一个 PR", "Pull request");
    case "branch": return d.branch ? T(`写到新分支 ${d.branch}`, `New branch ${d.branch}`) : T("写到一个新分支", "New branch");
    case "write_back": return T("把改动写回文件", "Changes are written back to the files");
    case "land": return T(`检查通过后合入 ${d.base ?? "主分支"}`, `Merged into ${d.base ?? "the main branch"} once the checks pass`);
    case "node_export": return T(`送回 ${node ?? "那台电脑"}`, `Taken back to ${node ?? "its computer"}`);
    case "unknown": return T("PR 或新分支，交付时确定", "Pull request or new branch, decided at delivery");
    case "unchanged": return T("没有改动", "Nothing changed");
    default: return T("没有可以交付的地方", "Nowhere to deliver to");
  }
}

// These say how far the work is, not what is wrong with the place.
const LATER = ["no_run", "run_not_finished", "nothing_merged", "busy", "no_code"];
const SAID: Record<string, [string, string]> = {
  pr_off: ["这里关掉了 PR", "Pull requests are switched off here"], no_credential: ["还没有这个网站的登录", "There is no login for its host yet"],
};
/** Why delivery does that here, or why it cannot; "" when there is nothing to add. */
export function whyThere(d: PlaceDelivery): string {
  const code = d.reason_code ?? "";
  if (d.available !== false ? d.kind !== "branch" && d.kind !== "unknown" : LATER.includes(code)) return "";
  return d.available === false && SAID[code] ? T(...SAID[code]) : d.reason ?? "";
}
export const blockedThere = (d: PlaceDelivery) => d.available === false && !LATER.includes(d.reason_code ?? "");

export const changedPlaces = <P extends { kind: PlaceDelivery["kind"] }>(items: P[]): P[] => items.filter((item) => item.kind !== "unchanged");

/** How much goes to a place: "2 commits, 4 files". */
export function amount(item: PlannedPlace): string {
  const parts = [
    item.commits && item.kind !== "write_back" ? T(`${item.commits} 个提交`, `${item.commits} ${item.commits === 1 ? "commit" : "commits"}`) : "",
    item.files ? T(`${item.files} 个文件`, `${item.files} ${item.files === 1 ? "file" : "files"}`) : "",
  ];
  return parts.filter(Boolean).join(T("，", ", "));
}

/* ---------------- a delivery on its way ---------------- */

export const moving = (d: JointDelivery | null): boolean => d !== null && ["PREPARING", "CHECKING", "PUBLISHING"].includes(d.status);

export const stepOf = (status: JointDelivery["status"]): string => ({
  PREPARING: T("正在看每个地方有没有变化…", "Looking at every place first…"), CHECKING: T("正在跑检查…", "Running the checks…"),
  PUBLISHING: T("检查通过，正在交付…", "The checks passed. Delivering…"), PARTIAL: T("只交付了一部分", "Only a part is delivered"),
  DELIVERED: T("全部交付好了", "Everything is delivered"), FAILED: T("没有交付", "Not delivered"), CANCELLED: T("已取消", "Cancelled"),
})[status];

/** Where one place stands in a delivery. */
export function deliveredLine(item: DeliveredPlace, status: JointDelivery["status"]): { tone: string; text: string } {
  const going = ["PREPARING", "CHECKING", "PUBLISHING"].includes(status);
  switch (item.state) {
    case "UNCHANGED": return { tone: "idle", text: T("没有改动", "Nothing changed") };
    case "FAILED": return { tone: "bad", text: item.error || T("没有交付", "Not delivered") };
    case "PUSHED": return { tone: going ? "run" : "wait", text: T(`分支 ${item.head_branch ?? ""} 已推送，PR 还没开`, `Branch ${item.head_branch ?? ""} is there; its pull request is not open yet`) };
    case "DONE": return { tone: "ok", text: item.kind === "write_back" ? T("改动已写回文件", "Changes are written back to the files")
      : item.pr_number ? T("PR 已开出", "Pull request opened") : T(`已写到分支 ${item.head_branch ?? ""}`, `On branch ${item.head_branch ?? ""}`) };
    default: return status === "PUBLISHING" ? { tone: "run", text: T("等着交付", "Waiting") } : { tone: "idle", text: going ? T("等检查通过", "Waits for the checks") : T("没有交付", "Not delivered") };
  }
}

/** What stays where it is, whatever happens to the rest. */
export const outAlready = (d: JointDelivery): string[] => d.items.filter((item) => item.state === "DONE" || item.state === "PUSHED").map((item) => item.folder);

/* ---------------- newest code ---------------- */

/** What is new at a place, and what the server adds to that. A plain folder has files, not commits. */
export function syncLine(place: SyncedPlace, plain = false): string {
  if (place.message && place.new_commits == null && place.changed == null) return place.message;
  return [newThere(place, plain), place.message].filter(Boolean).join(" · ");
}
function newThere(place: SyncedPlace, plain: boolean): string {
  if (place.new_commits && !plain) return T(`${place.new_commits} 个新提交`, `${place.new_commits} new ${place.new_commits === 1 ? "commit" : "commits"}`);
  if (place.changed || place.new_commits) return T("文件有变化", "Files changed");
  return place.new_commits === 0 || place.changed === false ? T("已是最新", "Up to date") : T("拿的时候才知道", "Known once it is fetched");
}
export const broughtIn = (places: SyncedPlace[]) => places.filter((place) => place.new_commits || place.changed).map((place) => place.folder);

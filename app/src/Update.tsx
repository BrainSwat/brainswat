// A newer BrainSwat (F102): the line in the sidebar, what is new in it, and how this installation gets it.
import { queryOptions, useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { api } from "./api";
import { Switch } from "./controls";
import { PHONE } from "./frame";
import { T, clock } from "./i18n";
import { get, readNow, useRead } from "./query";
import { Command, Dialog, useAct, useSay } from "./ui";

const PATH = "/api/live/updates";
interface Known {
  now: string | null; /** False for a demo and a build without a version. */ looks: boolean; /** False: the administrator of the computer switched it off. */ allowed: boolean;
  on: boolean; asked_at: string | null; /** The last look found no answer. */ failed: boolean;
}
export interface Newer {
  version: string; hidden: boolean; /** From the network: only ever shown as text. */ notes: string; page: string; kind: "windows" | "mac" | "command";
  steps: { system: "windows" | "wsl" | "unix"; service: boolean; command: string; restart: string | null } | null;
}
type View = Known & (Newer | { version: null });
const updatesQuery = queryOptions({ queryKey: ["updates"], queryFn: get<View>(PATH), enabled: !PHONE, refetchInterval: 600_000 });

/** `quiet`: not in the sidebar; the page "Settings" still says it. */
export interface Update { version: string; quiet: boolean; open: () => void; hide: () => void }

export function useUpdate(): { update?: Update; dialog: ReactNode } {
  const { data } = useQuery(updatesQuery);
  const [open, setOpen] = useState(false);
  const { act } = useAct();
  const say = useSay();
  if (!data?.version) return { dialog: null };
  const { version } = data;
  const put = (hidden: string) => act(async () => { await api(PATH, "PUT", { hidden }); await readNow(updatesQuery.queryKey); return true; });
  const hide = () => void put(version).then((done) => { if (done) { setOpen(false); say(T("这个版本不再提醒；「设置」里还能找到", "Not shown again for this version; it is still under \"Settings\""), () => void put("")); } });
  return {
    update: { version, quiet: data.hidden || !data.on, open: () => setOpen(true), hide },
    dialog: open && <UpdateDialog now={data.now} newer={data} hide={data.hidden || !data.on ? undefined : hide} onClose={() => setOpen(false)} />,
  };
}

/** What to do by hand. The Windows script stops and starts the service itself, and refuses while another server runs. */
export function byHand({ system, service, command, restart }: NonNullable<Newer["steps"]>): { text: string; command?: string }[] {
  const again = T("用原来的命令重新启动 BrainSwat。", "Start BrainSwat again with the command you used before.");
  const where = { windows: T("在运行 BrainSwat 的电脑上打开 PowerShell，执行：", "On the computer BrainSwat runs on, open PowerShell and run:"), wsl: T("打开 WSL 的终端，执行：", "Open a WSL terminal and run:"),
    unix: T("在运行 BrainSwat 的电脑上打开终端，执行：", "On the computer BrainSwat runs on, open a terminal and run:") }[system];
  if (system === "windows" && service) return [{ text: where, command }, { text: T("等它做完就行：后台的 BrainSwat 会自己停下，再自己启动。", "That is all: BrainSwat in the background stops and starts again by itself.") }];
  if (system === "windows") return [{ text: T("先停掉 BrainSwat：在它的窗口里按 Ctrl+C。", "Stop BrainSwat first: press Ctrl+C in its window.") }, { text: where, command }, { text: again }];
  return [{ text: where, command }, restart ? { text: T("再重新启动 BrainSwat：", "Then restart BrainSwat:"), command: restart }
    : { text: T("在运行 BrainSwat 的终端里按 Ctrl+C，再", "Press Ctrl+C in the terminal BrainSwat runs in. ") + again }];
}

export function UpdateDialog({ now, newer, hide, onClose }: { now: string | null; newer: Newer; hide?: () => void; onClose: () => void }) {
  const { version, notes, page, kind, steps } = newer;
  const { busy, act } = useAct();
  const [asked, setAsked] = useState(false);
  const { data: work } = useRead<{ busy: boolean }>(steps && "/api/live/app"); // the window program says it in its own question
  return <Dialog title={T(`有新版本 ${version}`, `Version ${version} is out`)} onClose={onClose}>
    <p className="h">{T(`现在是 ${now}。更新时数据会先备份，项目和设置都还在。`, `This is ${now}. Your data is backed up first, and your projects and settings stay.`)}</p>
    {notes && <><h3>{T("有什么变化", "What is new")}</h3><p className="notes">{notes}</p></>}
    <p><a href={page} target="_blank" rel="noreferrer">{T("在 GitHub 上看全部说明", "Read all of it on GitHub")}</a></p>
    {kind === "windows" && (asked ? <p role="status">{T("请在弹出的窗口里确认。下载可能要几分钟，装好后 BrainSwat 会自己重新打开。", "Please confirm in the window that opened. The download can take a few minutes; BrainSwat then opens again by itself.")}</p>
      : <div className="acts"><button type="button" className="pri" disabled={busy} onClick={() => void act(async () => { await api(`${PATH}/start`, "POST"); setAsked(true); })}>{T("更新并重开", "Update and restart")}</button></div>)}
    {kind === "mac" && <div className="acts"><a className="btn pri" href={page} target="_blank" rel="noreferrer">{T("去下载", "Download it")}</a></div>}
    {steps && <><h3>{T("怎么更新", "How to update")}</h3>
      {work?.busy && <p className="warn">{T("现在有任务在跑。重新启动会让它们断掉，之后重跑，并算作用掉一次重试。最好等做完再更新。", "Work is going on. A restart cuts it off; it runs again afterwards and uses up one retry. Better wait until it is done.")}</p>}
      <ol className="byhand">{byHand(steps).map((step) => <li key={step.text}>{step.text}{step.command && <Command text={step.command} />}</li>)}</ol></>}
    {hide && !asked && <div className="acts foot"><button type="button" className="ghost" onClick={hide}>{T("这个版本不再提醒", "Do not show this version again")}</button></div>}
  </Dialog>;
}

/** In the settings: the daily look, and one at once. */
export function UpdateSwitch() {
  const { data } = useQuery(updatesQuery);
  const { busy, act } = useAct();
  if (!data?.looks) return null;
  const { allowed, on, asked_at, failed } = data;
  const last = asked_at && (failed ? T(`${clock(asked_at)} 没有查到。`, ` Could not find out at ${clock(asked_at)}.`) : T(`上次：${clock(asked_at)}。`, ` Last time: ${clock(asked_at)}.`));
  return <Switch label={T("每天检查新版本", "Look for a new version every day")} on={on && allowed} disabled={!allowed} busy={busy}
    hint={allowed ? <>{T("只问 GitHub 有没有新版本，不会自己安装，也不带你的任何内容。", "Only asks GitHub whether there is one. It installs nothing by itself and sends nothing of yours.")}{last}</> : T("这台电脑的管理员关掉了它。", "The administrator of this computer switched it off.")}
    onPick={(next) => void act(async () => { try { await api(PATH, "PUT", { on: next }); } finally { await readNow(updatesQuery.queryKey); } })} />;
}
export function LookNow({ update }: { update?: Update }) {
  const { data } = useQuery(updatesQuery);
  const { busy, act } = useAct();
  const say = useSay();
  if (update) return <> · <button type="button" className="link" onClick={update.open}>{T(`更新到 ${update.version}`, `Update to ${update.version}`)}</button></>;
  if (!data?.looks || !data.allowed) return null;
  return <> · <button type="button" className="link" disabled={busy} onClick={() => void act(async () => {
    const found = await api<View>(`${PATH}/look`, "POST");
    await readNow(updatesQuery.queryKey);
    if (!found.version) say(found.failed ? T("现在查不到，请稍后再试", "Could not find out now. Try again later") : T("已经是最新版本", "This is the newest version"), found.failed);
  })}>{busy ? T("正在检查…", "Checking…") : T("检查新版本", "Check for a new version")}</button></>;
}

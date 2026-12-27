// The data of a BrainSwat used from the command line on this computer before (B201): offered to the application, which
// has a place of its own for its data. At the first start and, for whoever said no there, in the settings.
import { queryOptions, useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api } from "./api";
import { Progress } from "./controls";
import { PHONE } from "./frame";
import { T, clock } from "./i18n";
import { client, get, readNow } from "./query";
import { useAct } from "./ui";

/** `projects` is null while it runs. `newer`: the version that wrote it, when this one is older. */
interface Old { folder: string; service: string | null; running: boolean; projects: number | null; newer: string | null }
interface View {
  found: Old[]; empty: boolean; declined: boolean; taken: { from: string; at: string } | null;
  state: "idle" | "copying" | "restarting"; bytes: number; total: number; error: string | null;
}
const takeoverQuery = queryOptions({
  queryKey: ["takeover"], queryFn: get<View>("/api/live/takeover"), enabled: !PHONE, staleTime: Infinity, retry: false,
  refetchInterval: ({ state: { data } }) => (!data ? false : data.state !== "idle" ? 700 : data.found.some((old) => old.running) ? 3000 : false),
});

function One({ old, empty, start }: { old: Old; empty: boolean; start?: boolean }) {
  const { busy, act } = useAct();
  const stop = old.running && old.service !== null;
  const take = () => void act(async () => {
    try { await api("/api/live/takeover", "POST", { folder: old.folder, stop }); } finally { await readNow(takeoverQuery.queryKey); }
  });
  const decline = () => void act(async () => { await api("/api/live/takeover/decline", "POST"); await readNow(takeoverQuery.queryKey); });
  return <>
    <p>{old.projects === null ? T("这台电脑上有命令行版 BrainSwat 的数据，它正在运行。", "This computer has the data of a BrainSwat from the command line, and it is running.")
      : T(`这台电脑上有命令行版 BrainSwat 的数据：${old.projects} 个项目。`, `This computer has the data of a BrainSwat from the command line: ${old.projects} ${old.projects === 1 ? "project" : "projects"}.`)}</p>
    <p className="h">{old.newer ? T(`它是更新的版本 ${old.newer} 写的。先更新这个程序，再接管。`, `The newer version ${old.newer} wrote it. Update this program first, then take it over.`)
      : !empty ? T("接管会换掉这里的全部数据，所以只在还没有项目、也没连别的电脑时能用。", "Taking it over replaces all data here, so it works only while there is no project and no other computer yet.")
      : stop ? T("会先停掉它，以后它也不再自己启动。然后复制一份到这里，原来的文件夹不动。", "It is stopped first and no longer starts by itself. Then a copy comes here, and the old folder stays as it is.")
      : old.running ? T("先在它的终端窗口里按 Ctrl+C 停掉它。", "Stop it first: press Ctrl+C in its terminal window.")
      : T("项目、对话和登录会复制一份到这里，原来的文件夹不动。", "Projects, conversations and logins are copied here, and the old folder stays as it is.")} <code>{old.folder}</code></p>
    {!old.newer && empty && <div className="acts">
      <button type="button" disabled={busy || (old.running && !stop)} onClick={take}>{stop ? T("停掉它并接管", "Stop it and take over") : T("接管过来", "Take it over")}</button>
      {start && <button type="button" className="ghost" disabled={busy} onClick={decline}>{T("不用", "No, thanks")}</button>}
    </div>}
  </>;
}

/** `start`: on the first page; there it is gone once it was declined, and what was taken over is not told. */
export function TakeOver({ start }: { start?: boolean }) {
  const { data } = useQuery(takeoverQuery);
  const was = useRef(data?.state);
  useEffect(() => {
    if (was.current === "restarting" && data?.state === "idle") { client.clear(); location.assign("/app/"); } // another server's data now
    was.current = data?.state;
  }, [data?.state]);
  if (!data) return null;
  const { found, state, taken, error } = data;
  const inside = state === "copying" ? <><p>{T("正在复制命令行版的数据…", "Copying the data of the command line version…")}</p>
      <Progress label={T("复制", "Copying")} percent={data.total ? (100 * data.bytes) / data.total : null} bytes={data.bytes} total={data.total || null} /></>
    : state === "restarting" ? <p>{T("复制好了，正在用它重新启动…", "Copied. Starting again with it…")}</p>
    : start && (data.declined || !data.empty) ? null
    : found.length || error ? <>{error && <p className="err">{error}</p>}{found.map((old) => <One key={old.folder} old={old} empty={data.empty} start={start} />)}</>
    : taken && !start ? <p className="h">{T(`${clock(taken.at)} 接管了命令行版的数据，原来的还在 `, `The data of the command line version was taken over on ${clock(taken.at)}. The original is still in `)}<code>{taken.from}</code></p> : null;
  return inside && <div className="offer" role={state === "idle" ? undefined : "status"}>{inside}</div>;
}

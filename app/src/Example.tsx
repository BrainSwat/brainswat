// The example project (B201): the way in for somebody who has no agent signed in yet, and what is said over it while it is open.
import { queryOptions, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { PHONE } from "./frame";
import { T } from "./i18n";
import { get, readNow } from "./query";
import { useAct } from "./ui";
import { useWays } from "./ways";

interface Shown { project_id: string | null; conversation_id: string | null; /** It is being taken away. */ removing: boolean }
const exampleQuery = queryOptions({
  queryKey: ["example"], queryFn: get<Shown>("/api/live/example"), enabled: !PHONE, staleTime: Infinity,
  refetchInterval: ({ state }) => (state.data?.removing ? 500 : false),
});

/** Makes the example, or goes to the one that is there. */
export function SeeExample() {
  const { made } = useWays();
  const { data } = useQuery(exampleQuery);
  const { busy, act } = useAct();
  return <div className="offer another"><button type="button" className="link" disabled={busy || data?.removing} onClick={() => void act(async () => {
    const { project_id, conversation_id } = await api<Shown>("/api/live/example", "POST");
    await readNow(exampleQuery.queryKey);
    await made(project_id!, conversation_id!);
  })}>{busy ? T("正在准备示例…", "Getting the example ready…") : T("先看一个示例", "See an example first")}</button>
    <p className="h">{T("不用登录，也不花钱：两个示例 Agent 当场做完一小批任务。看完点一下就能整个移除。", "No sign-in and no cost: two example agents do a small batch of tasks while you watch. One click removes all of it.")}</p></div>;
}

/** The example's project, and what stands over it while it is open: what is real about it, and the way out. */
export function useExample(projectId: string | null) {
  const { data } = useQuery(exampleQuery);
  const { busy, act } = useAct();
  return { id: data?.project_id, banner: data?.project_id && data.project_id === projectId ? <div className="banner"><span>{data.removing ? T("正在移除示例…", "Removing the example…") : T("示例，内容是事先写好的", "Example with prepared answers")}</span>
    {!data.removing && <button type="button" className="link" disabled={busy} onClick={() => void act(async () => { await api("/api/live/example/remove", "POST"); await readNow(exampleQuery.queryKey); })}>{T("移除示例", "Remove the example")}</button>}</div> : null };
}

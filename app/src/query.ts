// What the page reads from the server: one store for all its parts (TanStack Query). A part says what it needs with `useQuery`,
// and whoever changed something says what is to be read again.
import { QueryClient, focusManager, hashKey, queryOptions, useQuery, type QueryFunctionContext, type QueryKey } from "@tanstack/react-query";
import { useCallback } from "react";
import { ApiError, api, q } from "./api";
import { watchLang } from "./i18n";
import { paced } from "./paced";
import { keep } from "./same";
import type { MachineNode, ProjectPullRequest, Snapshot } from "./types";
import { useWays } from "./ways";

/** The server said no and will say it again. */
const refused = (err: unknown): boolean => err instanceof ApiError && err.status >= 400 && err.status < 500;

export const client = new QueryClient({
  defaultOptions: {
    // `always`: the server is on this computer or in this network, whatever the browser thinks of the internet. Like every
    // reading it stops while the page is out of sight, and what is old by then is read when it comes back.
    queries: { networkMode: "always", staleTime: 5000, structuralSharing: keep, retry: (times, err) => times < 1 && !refused(err), retryDelay: 1000 },
    mutations: { networkMode: "always" },
  },
});
watchLang(() => void client.invalidateQueries()); // the server writes its texts in the language it is asked in

/** For `queryFn`: reads this path, and stops when nobody wants the answer any more. */
export const get = <R,>(path: string) => ({ signal }: QueryFunctionContext): Promise<R> => api<R>(path, "GET", undefined, signal);

/** After something was done here: reads these again and waits until they are there. Without a key: everything on screen. */
export const readNow = (queryKey?: QueryKey): Promise<void> => client.invalidateQueries(queryKey && { queryKey });

const asked = new Map<string, () => void>();
/** Because the server told of something: reads these again soon. However often it is asked for, there is one reading at a time and
    at most one a second, and what is told while one is under way is read after it. Out of sight nothing is read, only noted as old. */
export function readSoon(queryKey: QueryKey): void {
  const name = hashKey(queryKey);
  if (!asked.has(name)) asked.set(name, paced(() => client.invalidateQueries({ queryKey, refetchType: focusManager.isFocused() ? "active" : "none" })).ask);
  asked.get(name)!();
}

/** What one part reads when it is shown, and with `read` after each action; nothing without a path. `every`: it is read again by
    itself after so many ms, for as long as that says so. */
export function useRead<R>(path: string | null, every: (now?: R) => number | false = () => false) {
  const pace = ({ state }: { state: { data?: unknown } }) => every(state.data as R | undefined);
  const { data, error } = useQuery({ queryKey: ["read", path], queryFn: get<R>(path ?? ""), enabled: path !== null, staleTime: 0, refetchInterval: pace, refetchOnWindowFocus: (one) => pace(one) !== false });
  const read = useCallback(() => readNow(["read", path]), [path]);
  return { data: data ?? null, error: error?.message ?? "", read };
}

/* ---------------- what several parts of the page read ---------------- */

/** Most of the answers is lists that no part of this page uses: neither held nor compared. */
const without = (part: object | null, unused: string) => part && Reflect.deleteProperty(part, unused);

/** The computers. */
export const nodesQuery = queryOptions({
  queryKey: ["nodes"],
  queryFn: (at) => get<{ nodes: MachineNode[] }>("/api/live/nodes")(at).then(({ nodes }) => { nodes.forEach((node) => without(node, "recent_diagnostics")); return nodes; }),
});
export const useNodes = (): MachineNode[] => useQuery(nodesQuery).data ?? [];

/** The last event each reading of a project knew of: kept beside it, for an answer in which only this is new counts as the same. */
export const lastEvent = new Map<string | null, number>();
/** All projects, and the runs of one. `project_id` is null in the answer when there is no such project any more. */
export const snapshotQuery = (projectId: string | null) => queryOptions({
  queryKey: ["snapshot", projectId],
  queryFn: async (at) => {
    const snap = await get<Snapshot>(`/api/live/snapshot${projectId ? `?project_id=${q(projectId)}` : ""}`)(at);
    if (!snap.projects.some((p) => p.project_id === projectId)) snap.project_id = null;
    if (snap.snapshot) lastEvent.set(projectId, snap.snapshot.last_event_seq); else lastEvent.delete(projectId);
    without(snap, "worker_nodes"); without(snap.snapshot, "recent_events");
    return snap;
  },
});
/** That of the window; undefined before it was read. */
export const useSnapshot = (): Snapshot | undefined => useQuery(snapshotQuery(useWays().here)).data;

/** What runs here. */
export const aboutQuery = queryOptions({ queryKey: ["about"], queryFn: get<{ version: string; build: string | null; system: string; new_issue_url: string; docs_url: string }>("/api/live/about"), staleTime: Infinity });

/** The latest opened pull request of each repository in a project, newest first. */
export const pullRequestsQuery = (projectId: string | null) => queryOptions({
  queryKey: ["pull-requests", projectId],
  queryFn: async (at) => (projectId === null ? [] : (await get<{ items: ProjectPullRequest[] }>(`/api/live/projects/${q(projectId)}/pull-requests`)(at)
    .catch((err) => { if (err instanceof ApiError && err.status === 404) return { items: [] }; throw err; })).items),
  enabled: projectId !== null,
});
export const usePullRequests = (projectId: string | null): ProjectPullRequest[] => useQuery(pullRequestsQuery(projectId)).data ?? [];

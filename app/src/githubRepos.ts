// The repositories reachable through the GitHub login: one shared query, and refresh when coming back from GitHub.
import { queryOptions } from "@tanstack/react-query";
import { client, get } from "./query";

export interface Repo { full_name: string; private: boolean; can_push: boolean; clone_url: string; default_branch: string }
/** The repositories the login reaches. */
export interface Repos { installations: { account: string; repositories: Repo[]; truncated: boolean; total_count: number }[]; truncated: boolean }

export const webUrl = (url: string | null | undefined): string | undefined => (url && /^https?:\/\//.test(url) ? url : undefined);

/** Shared by the Connections card and the GitHub tab in Open a project. */
export const githubReposQuery = queryOptions({
  queryKey: ["github", "repositories"],
  queryFn: get<Repos>("/api/live/github/repositories"),
  staleTime: 60_000,
});

const WATCH_MS = 10 * 60_000;
let stopWaiting: (() => void) | null = null;

export function stopRepoChoiceWatch(): void {
  stopWaiting?.();
}

/** After the user follows the link to GitHub (or copies its address) to choose repositories, read the list again each time the
    window comes back (focused or visible), ignoring the 60 s staleTime, until the list differs from before or 10 minutes pass. */
export function watchRepoChoice(): () => void {
  stopWaiting?.();
  const win = globalThis.window;
  const doc = globalThis.document;
  if (!win?.addEventListener) return () => undefined;

  const before = client.getQueryData<Repos>(githubReposQuery.queryKey);
  let reading = false;
  const refresh = () => {
    if (reading) return;
    reading = true;
    void client.invalidateQueries({ queryKey: githubReposQuery.queryKey }, { cancelRefetch: false }).finally(() => {
      reading = false;
      if (stopWaiting !== stop) return;
      const state = client.getQueryState<Repos>(githubReposQuery.queryKey);
      if (state?.status === "success" && state.data !== undefined && !Object.is(state.data, before)) stop();
    });
  };
  const onFocus = () => refresh();
  const onVisible = () => {
    if (doc?.visibilityState !== "hidden") refresh();
  };
  const timer = setTimeout(() => stop(), WATCH_MS);
  const stop = () => {
    clearTimeout(timer);
    win.removeEventListener("focus", onFocus);
    doc?.removeEventListener?.("visibilitychange", onVisible);
    if (stopWaiting === stop) stopWaiting = null;
  };

  stopWaiting = stop;
  win.addEventListener("focus", onFocus);
  doc?.addEventListener?.("visibilitychange", onVisible);
  return stop;
}

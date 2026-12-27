// Anything that takes long, wherever it was begun: code on its way, an agent being installed, a download. The server keeps the
// records and tells every change of one; the page never makes one up, so what was closed is found again as it is.
import { queryOptions, useQuery } from "@tanstack/react-query";
import { ApiError, api, q } from "./api";
import { client, readSoon } from "./query";
import type { Sent } from "./stream";

export interface Activity {
  /** The same while it runs and afterwards. */ id: string;
  /** What may run only once at a time. */ key: string;
  kind: "import" | "sync" | "planner_code" | "task_code" | "branch" | "install" | "update" | "download";
  project_id: string | null; /** Where it runs; null: the server's computer. */ node_id: string | null; /** Who waits for it. */ agent_id: string | null;
  /** The project's name, the id of the command line ("codex"), "libreoffice". */ subject: string;
  /** A transfer only: "github", "git", "folder", "server" or a computer. */ from: string | null; to: string | null;
  state: "running" | "done" | "failed" | "cancelled";
  step: string | null;
  /** Null: not known, and never guessed. `rate` in bytes a second. */ percent: number | null; bytes: number | null; total: number | null; rate: number | null;
  started_at: string; updated_at: string; ended_at: string | null;
  error: { code: string; message: string } | null;
  can_cancel: boolean; can_retry: boolean;
}

const KEY = ["activities"];
const at = (iso: string) => Date.parse(iso) || 0;

/** The list with this record in it. An older one changes nothing: of the two ways it comes, the one asked first may arrive last.
    What was begun again takes the place of the time before. */
export function put(all: Activity[], next: Activity): Activity[] {
  const old = all.find((a) => a.id === next.id);
  if (old ? at(old.updated_at) > at(next.updated_at) : all.some((a) => a.key === next.key && at(a.started_at) > at(next.started_at))) return all;
  const rest = all.filter((a) => a.id === next.id || a.key !== next.key);
  return old ? rest.map((a) => (a === old ? next : a)) : [...rest, next];
}

let heard: Activity[] = []; // told since the reading under way was asked for: it may know less
export const activitiesQuery = queryOptions({
  queryKey: KEY,
  queryFn: async ({ signal }) => {
    heard = [];
    const { activities } = await api<{ activities: Activity[] }>("/api/live/activities", "GET", undefined, signal)
      .catch((err: unknown) => { if (err instanceof ApiError && [403, 404].includes(err.status)) return { activities: [] }; throw err; }); // an older server, or a phone, which is not told
    return heard.reduce(put, activities);
  },
  // Every change is told. Reading again is for the one word that was lost, and lets go of what was done a minute ago.
  refetchInterval: ({ state: { data = [] } }) => (data.some((a) => a.state === "running") ? 10_000 : data.some((a) => a.state === "done") ? 60_000 : false),
});

/** What the server tells of long work, or only of the commands on an environment: it goes where it belongs, and nothing else is
    read because of it. True when it was one of these. Without `sent` something may have been missed. One stream serves the windows
    of every language, so why something failed is not taken from it: the list has that in the reader's. */
export function heed(sent?: Sent): boolean {
  if (sent && sent.event !== "activity" && sent.event !== "env_use") return false;
  const { activity } = JSON.parse(sent?.data ?? "{}") as { activity?: Activity };
  if (activity && !activity.error) { heard.push(activity); client.setQueryData<Activity[]>(KEY, (all) => all && put(all, activity)); }
  else if (sent?.event !== "env_use") readSoon(KEY);
  if (sent?.event !== "activity") readSoon(["env-commands"]);
  return sent !== undefined;
}

/** The long work that fits: `useActivities({ kind: "install", node_id })`. Drawn again only when one of these changes. */
export function useActivities(filter: Partial<Pick<Activity, "id" | "key" | "kind" | "project_id" | "node_id" | "agent_id" | "subject" | "state">> = {}): Activity[] {
  const wanted = Object.entries(filter) as [keyof Activity, unknown][];
  return useQuery({ ...activitiesQuery, select: (all) => all.filter((a) => wanted.every(([name, value]) => a[name] === value)) }).data ?? [];
}

/** Both give back what it is now; begun again it may have another id. They throw what the server said when it is over already. */
const ask = (what: "cancel" | "retry") => async (id: string): Promise<Activity> => {
  try {
    const { activity } = await api<{ activity: Activity }>(`/api/live/activities/${q(id)}/${what}`, "POST");
    client.setQueryData<Activity[]>(KEY, (all) => put(all ?? [], activity));
    return activity;
  } catch (err) { readSoon(KEY); throw err; }
};
export const cancelActivity = ask("cancel");
export const retryActivity = ask("retry");
/** Takes an opening that failed off the list. */
export async function forgetOpening(id: string): Promise<void> {
  await api(`/api/live/source-imports/${q(id.replace(/^sources:/, ""))}`, "DELETE");
  client.setQueryData<Activity[]>(KEY, (all) => all?.filter((a) => a.id !== id));
}

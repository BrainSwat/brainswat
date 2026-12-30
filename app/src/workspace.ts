import { queryOptions, useQueries, type UseQueryResult } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState } from "react";
import { heed } from "./activity";
import { ApiError, api, followEvents, q } from "./api";
import { paced } from "./paced";
import { get, lastEvent, nodesQuery, readNow, readSoon, snapshotQuery } from "./query";
import { report, stepOf } from "./steps";
import { FROM_NOW } from "./stream";
import type { Brain, Conversation, InboxItem, MachineNode, Snapshot, StudioState } from "./types";

export interface Workspace {
  snap: Snapshot; inbox: InboxItem[]; brains: Brain[]; nodes: MachineNode[]; state: StudioState;
}

/** The conversation open in each project; null is an empty one. Coming back finds it as it was left. */
export type Opened = Record<string, string | null>;

/** An empty conversation is no place to come back to: `openOn` looks again at what is going on there. Unless something is typed in it. */
export function comeBack(opened: Opened, projectId: string, typed: boolean): Opened {
  if (opened[projectId] !== null || typed) return opened;
  const { [projectId]: _, ...others } = opened;
  return others;
}

/** Without a place kept, a project opens on what is going on there, or else on an empty conversation: that one also when the
 *  operator began to type in it before the conversations were read. */
export function openOn(opened: Opened, projectId: string, conversations: Conversation[], typed: boolean): Opened {
  if (projectId in opened) return opened;
  const going = typed ? undefined : conversations.find((c) => c.project_id === projectId && !c.read_only && (c.state === "active" || c.unread > 0));
  return { ...opened, [projectId]: going?.conversation_id ?? null };
}

/** The project that was shown last may be gone. */
const noProject = (err: unknown): { items: InboxItem[] } => { if (!(err instanceof ApiError) || err.status !== 404) throw err; return { items: [] }; };
const inboxQuery = (projectId: string | null) => queryOptions({
  queryKey: ["inbox", projectId],
  queryFn: async (at) => (projectId === null ? [] : (await get<{ items: InboxItem[] }>(`/api/live/inbox?project_id=${q(projectId)}`)(at).catch(noProject)).items),
});
const brainsQuery = queryOptions({ queryKey: ["brains"], queryFn: (at) => get<{ brains: Brain[] }>("/api/live/brains")(at).then((now) => now.brains) });
export const stateQuery = queryOptions({ queryKey: ["state"], queryFn: get<StudioState>("/api/state") });

/** The event stream is what makes the page live; the rounds cover what sends no event (quota, health). Coming back into sight
 *  reads everything, for out of sight nothing is read whatever is told. */
const LIVE = { staleTime: 0, refetchInterval: 10_000, refetchOnWindowFocus: "always" } as const;
export const workspaceQueries = (of: string | null) => [
  { ...snapshotQuery(of), ...LIVE }, { ...inboxQuery(of), ...LIVE }, { ...brainsQuery, ...LIVE }, { ...stateQuery, ...LIVE }, { ...nodesQuery, ...LIVE },
] as const;
/** A step of an agent or a planner comes every second while work goes on. It changes neither the canvases nor the computers, which
 *  are half of what there is to read: those are read after every other event, in every round and after the operator's own clicks. */
const STEPS = ["task.progress", "brain.steps"];
/** Reads it all again, or what a step can have changed, and waits until it is there. */
export const readWorkspace = (of: string | null, step = false): Promise<void> =>
  Promise.all(workspaceQueries(of).slice(0, step ? 3 : 5).map((one) => readNow(one.queryKey))).then(() => undefined);

type Answers = [UseQueryResult<Snapshot>, UseQueryResult<InboxItem[]>, UseQueryResult<Brain[]>, UseQueryResult<StudioState>, UseQueryResult<MachineNode[]>];
interface Shown { ws: Workspace | null; failed: string | null; /** Grows with every reading: the chat reads its feed again. */ tick: number }
/** The five answers as one, for a window that came to its project just now. What is there stays until all that is being read has
 *  come: a card is never drawn without the agent that the next answer brings, and why something failed does not come and go. */
export function together(since = Date.now()): (answers: Answers) => Shown {
  let shown: Shown = { ws: null, failed: null, tick: 0 };
  return (answers) => {
    if ((shown.ws || shown.failed) && answers.some((one) => one.isFetching)) return shown;
    const [snap, inbox, brains, state, nodes] = answers;
    const failed = answers.find((one) => one.error)?.error?.message ?? null, tick = Math.max(snap.dataUpdatedAt, inbox.dataUpdatedAt, brains.dataUpdatedAt);
    // What was read before the window came here may have changed unheard.
    if (!snap.data || !inbox.data || !brains.data || !state.data || !nodes.data || answers.some((one) => one.dataUpdatedAt < since)) return (shown = { ws: null, failed, tick });
    const tasks = new Map((snap.data.snapshot?.runs ?? []).flatMap((r) => r.tasks).map((t) => [t.task_id, t]));
    const items = inbox.data.map((i) => ({ ...i, permission: i.permission ?? tasks.get(i.task_id ?? "")?.permission }));
    return (shown = { ws: { snap: snap.data, inbox: items, brains: brains.data, state: state.data, nodes: nodes.data }, failed, tick });
  };
}

/** `of`: the project of the window, or before that is known the one it will probably be; null for none. */
export function useWorkspace(of: string | null) {
  const combine = useMemo(() => together(), [of]);
  const { ws, failed, tick } = useQueries({ queries: workspaceQueries(of), combine });
  const [linked, setLinked] = useState(true);
  const refresh = useCallback(() => readWorkspace(of), [of]);
  useEffect(() => { void refresh(); }, [refresh]);

  const ready = ws !== null && ws.snap.project_id === of;
  useEffect(() => {
    if (!ready) return;
    let step = true; // whether only steps were told since the last reading
    const soon = paced(() => { const only = step; step = true; return readWorkspace(of, only); });
    const stop = followEvents(of, lastEvent.get(of) ?? FROM_NOW, (sent, late) => {
      if (heed(sent)) return;
      if (!of && STEPS.includes(sent?.event ?? "")) return; // the list of projects shows no steps
      const said = stepOf(sent?.data);
      if (said) report(said, late);
      if (!STEPS.includes(sent?.event ?? "")) { step = false; readSoon(["tailnet"]); readSoon(["projects"]); if (of) readSoon(["pull-requests", of]); }
      if (sent?.event === "project.changed") void readNow(); // its name or its places: that shows in many parts of the page
      if (!document.hidden) soon.ask();
    }, setLinked);
    return () => { stop(); soon.stop(); };
  }, [of, ready]);

  return { ws, error: failed, linked, refresh, tick };
}

export { canvasOf, entityOf, onCanvas } from "./links";

/** Change the saved canvases. The state is read fresh, so an edit made elsewhere meanwhile is kept; one retry on a race. */
export async function editState(change: (state: StudioState) => void): Promise<void> {
  for (let attempt = 0; ; attempt += 1) {
    const { _computed, ...body } = await api<StudioState>("/api/state");
    change(body as StudioState);
    try {
      await api("/api/state", "PUT", { ...body, base_revision: _computed.revision });
      return;
    } catch (err) {
      if ((err as { status?: number }).status !== 409 || attempt) throw err;
    }
  }
}

export const saveCards = (canvasId: string, moved: Record<string, { x: number; y: number }>): Promise<void> => editState((state) => {
  for (const card of state.canvases.find((c) => c.id === canvasId)?.cards ?? []) Object.assign(card, moved[card.entity_id]);
});

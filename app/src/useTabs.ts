import { useCallback, useEffect, useMemo, useState } from "react";
import { CANVAS, EMPTY, HOME, PROJECTS, restore, show, type Layout } from "./tabs";

// Kept per window and project (sessionStorage), never for all windows: two windows may show the same project differently.
const keyOf = (projectId: string) => (projectId ? `bswat-tabs:${projectId}` : "bswat-tabs");
const kept = (projectId: string) => restore(sessionStorage.getItem(keyOf(projectId)), projectId ? EMPTY : HOME);

/** The tabs of the middle: each project has its own, as has the window without one, and a reload of the window finds them again.
    `enter`: before the window goes to a project, or to none; the list one came from does not lie over it then. */
export function useTabs(projectId: string | null): [layout: Layout, set: (how: (now: Layout) => Layout) => void, enter: (projectId: string | null) => void] {
  const [all, setAll] = useState<Record<string, Layout>>({});
  const id = projectId ?? "";
  const found = useMemo(() => kept(id), [id]);
  const layout = all[id] ?? found;
  const change = useCallback((id: string, how: (now: Layout) => Layout, found?: Layout) =>
    setAll((now) => { const before = now[id] ?? found ?? kept(id), next = how(before); return next === before ? now : { ...now, [id]: next }; }), []);
  const set = useCallback((how: (now: Layout) => Layout) => change(id, how, found), [id, found]);
  const enter = useCallback((to: string | null) => change(to ?? "", (l) => (!to ? show(l, PROJECTS.id) : l.on.includes(PROJECTS.id) ? show(l, CANVAS.id) : l)), []);
  useEffect(() => sessionStorage.setItem(keyOf(id), JSON.stringify(layout)), [id, layout]);
  return [layout, set, enter];
}

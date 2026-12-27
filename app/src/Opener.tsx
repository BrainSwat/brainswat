// Opening a project: the places are chosen first, all of them, and opened afterwards. What was begun goes on when the dialog is closed.
import { queryOptions, useMutation, useQueries } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ActivityLine } from "./Moving";
import { useArrived } from "./OpenFolder";
import { NONE, Picking, newRow, useChosen, type Picked } from "./Places";
import { useActivities } from "./activity";
import { ApiError, api, operation, q } from "./api";
import { fileNote, type Arrived } from "./arrived";
import { T } from "./i18n";
import { branchFor, newKey, plain, projectIdFrom, type Preview } from "./placeText";
import { readNow, useNodes, useSnapshot } from "./query";
import type { CheckedPlace, ImportJob, Snapshot } from "./types";
import { Dialog, useSay } from "./ui";
import { useWays } from "./ways";

/** What was chosen. `name`: as typed; until then the project is called like its first place. */
interface Draft extends Picked { name: string | null }
const NOTHING: Draft = { ...NONE, name: null };

/** One that was begun here. `project`: there already while its code comes from another computer. */
interface Begun { id: string; name: string; project?: string }
interface Stand { is: ImportJob["status"]; project?: string | null; message?: string | null; job?: ImportJob }
const standQuery = ({ id, project }: Begun) => queryOptions({
  queryKey: ["opening", id],
  queryFn: async ({ signal }): Promise<Stand> => {
    if (project) return operation(id).then(() => ({ is: "DONE", project }), (err: unknown) => ({ is: "FAILED", message: plain(err) }));
    const { job } = await api<{ job: ImportJob }>(`/api/live/source-imports/${q(id)}`, "GET", undefined, signal);
    return { is: job.status, project: job.project_id, message: job.message, job };
  },
  refetchInterval: ({ state: { data } }) => (!data || data.is === "RUNNING" ? 1000 : false),
});

const archive = (id: string, archived: boolean) => api("/api/live/projects/archive", "POST", { project_ids: [id], archived });
const known = (found: (CheckedPlace | undefined)[]) => found.some((one) => one?.open_in?.length);

/** Always in the page, so that whoever closes the dialog is still taken along or told. */
export function Opener({ open, onClose }: { open: boolean; onClose: () => void }) {
  const ways = useWays(), say = useSay(), snap = useSnapshot();
  const [draft, setDraft] = useState(NOTHING);
  const [begun, setBegun] = useState<Begun[]>([]);
  const [shown, setShown] = useState<string | null>(null); // the one that has the dialog
  const [failed, setFailed] = useState<{ id: string; stand: Stand } | null>(null);
  const stands = useQueries({ queries: begun.map(standQuery) });
  const over = useRef(new Set<string>());

  const settle = async (one: Begun, stand: Stand) => {
    const mine = shown === one.id;
    if (mine) setShown(null);
    if (stand.is === "FAILED") {
      if (one.project) await archive(one.project, true).catch(() => undefined); // nothing half made stays in the list
      if (mine) setFailed({ id: one.id, stand });
      if (!mine || !open) say(T(`${one.name}：${stand.message ?? "没有打开"}`, `${one.name}: ${stand.message ?? "it was not opened"}`), true);
    } else {
      if (mine) setDraft(NOTHING);
      if ((mine && open) || !ways.here) return ways.made(stand.project!);
      await readNow();
      say(T(`${one.name} 打开好了，在「项目」里`, `${one.name} is open; find it under Projects`));
    }
  };
  useEffect(() => stands.forEach(({ data: stand }, i) => {
    const one = begun[i]!;
    if (!stand || stand.is === "RUNNING" || over.current.has(one.id)) return;
    over.current.add(one.id);
    setBegun((all) => all.filter((other) => other !== one));
    void settle(one, stand);
  }));

  return open && snap ? <Dialog title={T("打开项目", "Open a project")} onClose={onClose}>
    <Form draft={draft} change={(next) => { setFailed(null); setDraft(next); }} snap={snap} going={shown === null ? null : { id: shown, job: stands[begun.findIndex((one) => one.id === shown)]?.data?.job }} failed={failed} onClose={onClose}
      onBegun={(one) => { setFailed(null); setBegun((all) => [...all, one]); setShown(one.id); }} onAnother={() => { setShown(null); setDraft(NOTHING); }} />
  </Dialog> : null;
}

function Form({ draft, change, snap, going, failed, onBegun, onAnother, onClose }: {
  draft: Draft; change: (next: (now: Draft) => Draft) => void; snap: Snapshot; going: { id: string; job?: ImportJob } | null; failed: { id: string; stand: Stand } | null; onBegun: (one: Begun) => void; onAnother: () => void; onClose: () => void;
}) {
  const ways = useWays(), others = useNodes().filter((n) => !n.is_embedded && n.node_status === "ONLINE");
  const chosen = useChosen(draft.rows), moving = useActivities({ kind: "import" });
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const sending = useRef({ what: "", key: "" }); // a click whose answer was lost asks for the same opening again

  useArrived((paths) => { // dropped on the window, or opened from the file manager
    if (going) onAnother();
    void api<Arrived>("/api/live/folders/arrived", "POST", { paths }).then(({ folders, file }) => {
      change((now) => ({ ...now, finding: NOTHING.finding, rows: [...now.rows, ...folders.filter((f) => going || !draft.rows.some((r) => r.place === f && !r.node)).map((f) => newRow(f))] }));
      setNote(file ? fileNote(file) : "");
    }, (err: Error) => setError(err.message));
  });

  const again = known(chosen.found), title = draft.name ?? chosen.found[0]?.folder ?? "";
  const begin = useMutation({
    mutationFn: async (): Promise<Begun> => {
      const name = title.trim(), [first] = draft.rows;
      setError("");
      if (first!.node) {
        const { seen } = chosen.found[0] as { seen?: Preview };
        const { project: { project_id: project }, import_error, import_operation } = await api<{ project: { project_id: string }; import_error?: string; import_operation?: { diag_id: string } }>("/api/live/projects", "POST",
          { project_id: projectIdFrom(name, snap.project_index.map((p) => p.project_id)), name, source: "node", node_id: first!.node, path: first!.place, commit: seen!.commit, branch: branchFor(seen!.head_branch) });
        if (import_operation) return { id: import_operation.diag_id, name, project };
        await archive(project, true).catch(() => undefined);
        throw new Error(import_error);
      }
      const body = { name, sources: chosen.sources }, what = JSON.stringify([body, failed?.id]);
      if (sending.current.what !== what) sending.current = { what, key: newKey() };
      const { job } = await api<{ job: ImportJob }>("/api/live/source-imports", "POST", { ...body, open_again: again, idempotency_key: sending.current.key });
      return { id: job.job_id, name };
    },
    onSuccess: onBegun,
    onError: (err) => { setError(plain(err)); if (err instanceof ApiError && err.status === 409) void readNow(["place"]); }, // open already since it was looked at
  });

  const busy = going !== null || begin.isPending;
  const activity = moving.find((a) => a.id === `sources:${going?.id}` || a.id === `diag:${going?.id}`);
  const stopped = failed && moving.some((a) => a.id === `sources:${failed.id}` && a.state === "cancelled"); // by the user, who knows
  const ended = stopped ? undefined : failed?.stand, job = going?.job ?? ended?.job;
  const told = chosen.found.some((one) => one?.error) || ended?.job?.sources.some((one) => one.state === "FAILED"); // at the place itself
  const why = error || (told ? "" : ended?.message);
  const goTo = async ({ project_id, archived }: { project_id: string; archived: boolean }) => {
    if (archived) { await archive(project_id, false); await readNow(); }
    onClose();
    ways.choose(project_id);
  };
  return <div className="opener">
    <Picking picked={draft} change={(next) => { setNote(""); change((now) => ({ ...now, ...next(now) })); }} chosen={chosen} others={others} busy={busy} job={job} note={note && <p className="h">{note}</p>}
      onInstead={() => change((now) => ({ ...now, name: now.name ?? title }))} onGoTo={(to) => void goTo(to).catch((err: Error) => setError(err.message))} />
    {busy ? <>{activity ? <ActivityLine activity={activity} /> : <p className="h" role="status">{T("正在打开…", "Opening…")}</p>}
      {going && <footer><span className="grow">{T("关掉这个窗口也会继续。", "It goes on when you close this.")}</span><button type="button" onClick={onAnother}>{T("再打开一个", "Open another")}</button></footer>}</>
      : <form onSubmit={(e) => { e.preventDefault(); if (chosen.ok && title.trim()) begin.mutate(); }}>
        {why && <p className="err" role="alert">{why}</p>}
        <footer>{draft.rows.length > 0 && <label className="nm">{T("项目名", "Project name")}<input type="text" value={title} maxLength={80} onChange={(e) => change((now) => ({ ...now, name: e.target.value }))} /></label>}
          <button className="pri" disabled={!chosen.ok || !title.trim()}>{error || ended ? T("再试一次", "Try again") : again ? T("另建一个项目", "Open it once more") : draft.rows.length > 1 ? T(`把 ${draft.rows.length} 处打开成一个项目`, `Open ${draft.rows.length} places as one project`) : T("打开项目", "Open the project")}</button></footer></form>}
  </div>;
}

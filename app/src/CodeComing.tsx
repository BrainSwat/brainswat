// Code on its way, where somebody waits for it: on the cards of the canvas and in the conversation. One record for all of them.
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { activitiesQuery, cancelActivity, retryActivity, useActivities, type Activity } from "./activity";
import { atNode, movesOf, waitTitle, type Move } from "./codeText";
import { Progress } from "./controls";
import { PHONE } from "./frame";
import { T } from "./i18n";
import { ActivityLine, Far, Numbers, Route } from "./Moving";
import { activityTitle } from "./activityText";
import { useSnapshot } from "./query";
import { State } from "./State";
import type { CodeWait } from "./types";
import { useAct } from "./ui";

const NONE: Move[] = [];
/** The code of this project that is on its way, and what did not arrive. Only that something begins or ends draws the caller again. */
export const useMoves = (projectId: string | null): Move[] => useQuery({ ...activitiesQuery, select: (all) => movesOf(all, projectId) }).data ?? NONE;

export const Again = ({ id, lead, after, inline }: { id: string; lead?: boolean; after?: () => Promise<unknown>; inline?: boolean }) => {
  const { busy, act } = useAct();
  return <button type="button" className={inline ? "link" : lead ? "pri" : ""} disabled={busy} onClick={(e) => { e.stopPropagation(); void act(async () => { await retryActivity(id); await after?.(); }); }}>{T("重新下载", "Download again")}</button>;
};

/** Below the state of a task whose code is still coming. */
export function CodeBar({ move }: { move: Move }) {
  const a = useActivities({ id: move.id })[0], title = T("在取代码", "Getting the code");
  return a ? <><Progress bare label={title} percent={a.percent} /><p className="ln far"><Far activity={a} label={title} /><Numbers activity={a} /></p></> : null;
}

/** On a card, in the rows every card has. `children`: what else the card says. */
export function CodeOnCard({ move, title, children }: { move: Move; title: string; children?: ReactNode }) {
  const a = useActivities({ id: move.id })[0];
  if (move.state === "running") return <><div className="tt"><b>{title}</b>{a && <Far activity={a} label={title} />}</div>
    <div className="stage"><Progress bare label={title} percent={a?.percent ?? null} /></div>
    <div className="foot">{a && <p className="ln far"><Numbers activity={a} /></p>}{children}</div></>;
  const why = a?.error?.message;
  return <><div className={`tt calm ${why ? "wait" : ""}`}>{why && <State is="bad" />}<b>{why ? T("代码没取到", "The code did not arrive") : T("取代码停下了", "Getting the code was stopped")}</b></div>
    <div className="foot">{why && <p className="ln why" title={why}><span>{why}</span></p>}{children}{!PHONE && <div className="settle"><div className="acts"><Again id={move.id} /></div></div>}</div></>;
}

/** In the conversation, where an answer would be thought about. `stop` ends the answer that waits; `again` reads the conversation anew. `compact` keeps it on one line so cards below do not shift. */
export function CodeWaits({ code, stop, again, lead, compact }: { code: CodeWait; stop: (() => void) | null; again: () => Promise<unknown>; lead: boolean; compact?: boolean }) {
  const { busy, act } = useAct();
  const a: Activity | undefined = useActivities({ id: code.activity ?? "" })[0];
  const title = waitTitle(code), going = code.state !== "failed";
  const halt = stop ?? (code.state === "coming" && a?.can_cancel ? () => void act(async () => { await cancelActivity(a.id); await again(); }) : null);
  if (compact) {
    const why = code.error?.message ?? (PHONE ? T("到电脑上点「重新下载」。", "Press “Download again” on the computer.") : "");
    return <div className={`moving compact ${going ? "" : code.error ? "failed" : "stopped"}`} role="group" aria-label={title}>
      <b role="status" title={title}>{title}</b>
      {going ? <>{a && <Far activity={a} label={title} />}{halt && <button type="button" className="link" disabled={busy} onClick={halt}>{T("停止", "Stop")}</button>}</>
        : <>{why && <span className="why" title={why}>{why}</span>}{code.activity && !PHONE && <Again id={code.activity} lead={lead} after={again} inline />}</>}
    </div>;
  }
  return <div className={`moving ${going ? "" : code.error ? "failed" : "stopped"}`} role="group" aria-label={title}>
    <header><b role="status">{title}</b>{going && a && <Far activity={a} label={title} />}</header>
    {a?.from && a.to && <Route from={a.from} to={a.to} />}
    {going ? <><Progress bare label={title} percent={a?.percent ?? null} />{(a || halt) && <footer>{a && <Numbers activity={a} />}{halt && <button type="button" className="link" disabled={busy} onClick={halt}>{T("停止", "Stop")}</button>}</footer>}</>
      : <><p>{code.error?.message}{code.error && T("", " ")}{T("你说的话留着，代码到了就回答，不用再发一次。", "What you wrote is kept and answered once the code is here. No need to send it again.")}</p>
        {code.activity && !PHONE ? <Again id={code.activity} lead={lead} after={again} /> : PHONE ? <p>{T("到电脑上点「重新下载」。", "Press “Download again” on the computer.")}</p> : null}</>}
  </div>;
}

/** Above the first team of a project whose code is still coming, or did not come: the team need not wait for it. */
export function CodeFirst({ projectId }: { projectId: string }) {
  const here = useSnapshot()?.projects.some((p) => p.project_id === projectId && p.integration_commit);
  const a = useActivities({ kind: "import", project_id: projectId }).find((one) => one.state !== "done");
  return a && !here ? <><ActivityLine activity={a} />{a.state === "running" && <p className="h">{T("团队可以现在就组建，代码到了自动开始。", "The team can be set up now; it starts once the code is here.")}</p>}</> : null;
}

/** On the page "Computers": code on its way to this one, or from it. */
export const CodeAtNode = ({ node }: { node: string }) => atNode(useActivities({ node_id: node, state: "running" })).map((a) => { const title = `${a.subject} · ${activityTitle(a)}`;
  return <div className="arrives" key={a.id} role="group" aria-label={title}><header><b>{title}</b><Far activity={a} label={title} /></header><Progress bare label={title} percent={a.percent} /><p><Numbers activity={a} /></p></div>; });

// An agent's place on the canvas of a project, and taking a card off it.
import { useState } from "react";
import type { Desk } from "./Actions";
import { sure } from "./controls";
import { EnvAccess, cutOffAt } from "./Envs";
import { T } from "./i18n";
import { drop } from "./links";
import { plansNow } from "./model";
import type { Entity } from "./types";
import { useAct, useSay } from "./ui";
import { canvasOf, editState } from "./workspace";

export function Place({ agent, desk, onGone }: { agent: Entity; desk: Desk; onGone: () => void }) {
  const { busy, act } = useAct();
  const say = useSay();
  const project = desk.entities.find((e) => e.kind === "project" && e.project_id === desk.projectId);
  const canvas = canvasOf(desk.ws.state, desk.projectId);
  const card = canvas?.cards.find((c) => c.entity_id === agent.id);
  const saved = card?.canvas_prompt_override ?? "";
  const [note, setNote] = useState(saved);
  if (!project || !card) return null;
  const plans = plansNow(agent, desk.ws.brains, canvas);
  const envs = desk.entities.filter((e) => e.kind === "env");
  const away = (env: Entity) => cutOffAt(agent, env, desk.ws.snap.workers, desk.ws.nodes);
  const far = envs.filter(away);
  return <>
    <h4>{T("在这个项目里", "In this project")}</h4>
    {far.length > 0 && <p className="h">{T(`它在 ${away(far[0]!)} 上，用不了这些环境：${far.map((e) => e.name).join("、")}。`, `It runs on ${away(far[0]!)} and cannot use these environments: ${far.map((e) => e.name).join(", ")}.`)}</p>}
    {envs.filter((env) => !far.includes(env)).map((env) => <EnvAccess key={env.id} agent={agent} env={env} desk={desk} label={env.name} />)}
    <form onSubmit={(e) => { e.preventDefault(); void act(async () => {
      await editState((s) => { const c = canvasOf(s, desk.projectId)?.cards.find((x) => x.entity_id === agent.id); if (c) c.canvas_prompt_override = note.trim(); });
      await desk.refresh(); say(T("已保存，从下一个任务开始生效", "Saved; it applies from the next task"));
    }); }}><label className="lbl">{T("给它的说明", "Instructions for it")}
      <textarea rows={3} maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} placeholder={T("例如：你负责前端，改动要兼容手机", "For example: you do the front end; keep it working on phones")} /></label>
      {note.trim() !== saved && <div className="acts"><button disabled={busy}>{T("保存", "Save")}</button></div>}</form>
    <div className="acts">{plans ? <p className="h">{T("它在规划。要把它从画布拿掉，先让它不再规划。", "It plans. To take it off the canvas, let it stop planning first.")}</p>
      : <button type="button" className="ghost out" disabled={busy} onClick={() => {
        void act(async () => { if (!(await takeOff(agent, desk))) return; onGone(); say(T("已拿掉，点画布上的「添加」可以加回来", "Taken off; “Add” on the canvas brings it back")); });
      }}>{T("从画布拿掉", "Take off the canvas")}</button>}</div>
  </>;
}

/** Take a card off the canvas, as the Delete key and the button do. Returns what puts it back, or null when it stays. */
export async function takeOff(entity: Entity, desk: Desk): Promise<(() => Promise<void>) | null> {
  if (entity.kind === "project") throw new Error(T("项目不能从自己的画布拿掉。要收起它，用项目设置里的归档。", "A project stays on its own canvas. To put it away, archive it in its settings."));
  if (entity.kind === "agent") {
    if (plansNow(entity, desk.ws.brains, canvasOf(desk.ws.state, desk.projectId))) throw new Error(T(`${entity.name} 在规划。先在它的设置里让它不再规划。`, `${entity.name} plans. Let it stop planning in its settings first.`));
    const open = (desk.ws.snap.snapshot?.runs ?? []).flatMap((r) => r.tasks).filter((t) => t.target_agent === (entity.agent_id ?? entity.id) && ["QUEUED", "LEASED", "RUNNING", "BLOCKED_DEPS", "AWAITING_APPROVAL"].includes(t.status)).length;
    if (open && !(await sure({ title: T(`把 ${entity.name} 从画布拿掉？`, `Take ${entity.name} off the canvas?`), text: T(`它还有 ${open} 个没做完的任务，拿掉后要改派给别人。`, `It has ${open} unfinished tasks, which need another agent then.`), act: T("拿掉", "Take off"), danger: true }))) return null;
  }
  const canvas = canvasOf(desk.ws.state, desk.projectId)!;
  const card = canvas.cards.find((c) => c.entity_id === entity.id);
  const edges = canvas.edges.filter((e) => e.source === entity.id || e.target === entity.id);
  await editState((s) => drop(s, desk.projectId, entity.id));
  await desk.refresh();
  return async () => {
    await editState((s) => {
      const now = canvasOf(s, desk.projectId);
      if (!now || !card || now.cards.some((c) => c.entity_id === entity.id)) return;
      now.cards.push(card);
      const there = new Set(now.cards.map((c) => c.entity_id));
      now.edges.push(...edges.filter((e) => there.has(e.source) && there.has(e.target)));
    });
    await desk.refresh();
  };
}

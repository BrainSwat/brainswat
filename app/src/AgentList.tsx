// Where the canvas is too narrow for two cards beside each other, the agents stand in a list. Every word, state and button is
// that of the cards (rows.ts); the order and the shape of a row are its own. Lines, and moving or connecting cards, stay on the canvas.
import { useLayoutEffect, useRef, useState, type ComponentProps, type CSSProperties, type ReactNode } from "react";
import { ItemActions } from "./Actions";
import { AgentMark, productOf } from "./Agent";
import { AgentSignIn } from "./AgentSignIn";
import { Canvas } from "./Canvas";
import { shownTask } from "./Cards";
import { Again, useMoves } from "./CodeComing";
import { forProject } from "./codeText";
import { envState, onCard } from "./env";
import { useCanvasCommands } from "./EnvCommands";
import { EnvMark } from "./Envs";
import { STEPS, asksBack, batch, type Mood } from "./flow";
import { PHONE } from "./frame";
import { T } from "./i18n";
import { Rail, Since } from "./Marks";
import { headline, itemsFor, plannerOf } from "./model";
import { agentSays, isUrgent, type Says } from "./rows";
import { Scan } from "./Scan";
import { signInNeed } from "./signIn";
import { State, type Stand } from "./State";
import type { Entity } from "./types";
import { Icon } from "./ui";

type Props = ComponentProps<typeof Canvas>;
/** Two cards of 264 px with the space between and beside them. It turns back later than it turns, or it would flicker while an edge is pulled. */
const LIST_BELOW = 600, CANVAS_FROM = 640;
export const isList = (width: number, now: boolean): boolean => width < (now ? CANVAS_FROM : LIST_BELOW);

export function CanvasOrList(p: Props) {
  const gauge = useRef<HTMLDivElement>(null);
  const [narrow, setNarrow] = useState(false), [asked, setAsked] = useState(false); // `asked`: for the canvas all the same
  useLayoutEffect(() => {
    const look = () => {
      const width = gauge.current?.clientWidth;
      if (!width) return; // out of sight
      setNarrow((now) => isList(width, now));
      if (width >= CANVAS_FROM) setAsked(false);
    };
    const seen = new ResizeObserver(look);
    seen.observe(gauge.current!); look();
    return () => seen.disconnect();
  }, []);
  return <><div className="awide" ref={gauge} />
    {narrow && !asked ? <AgentList {...p} toCanvas={() => setAsked(true)} /> : <Canvas {...p} />}
    {narrow && asked && <button type="button" className="ghost tolist" onClick={() => setAsked(false)}><Icon name="board" size={14} />{T("回到列表", "Back to the list")}</button>}</>;
}

const MARK: Record<Mood, Stand> = { you: "you", bad: "bad", run: "run", review: "review", hold: "wait", rest: "idle", ok: "ok" };

function AgentList({ board, desk, selected, onSelect, covered, hidden, several, delivery, deliver, events, toCanvas }: Props & { toCanvas: () => void }) {
  const { ws, projectId } = desk;
  const runs = ws.snap.snapshot?.runs ?? [], tasks = runs.flatMap((r) => r.tasks);
  const commands = useCanvasCommands(), moves = useMoves(projectId);
  const cards = board.cards.flatMap((c) => { const entity = desk.entities.find((e) => e.id === c.entity_id); return entity ? [{ entity, x: c.x, y: c.y }] : []; });

  const row = (e: Entity, s: Says, mark: ReactNode, more: { product: string; plans?: boolean; under?: ReactNode; end?: ReactNode; act?: ReactNode; after?: ReactNode }) => {
    const rest = s.mood === "rest" && !s.what && !more.under;
    const said = [s.word, s.what].filter(Boolean);
    return <div key={e.id} data-row={e.id} role="group" tabIndex={0} aria-label={[e.name, ...said].join(T("，", ", "))}
      className={`arow m-${s.mood} ${rest ? "aidle" : ""} ${selected === e.id ? "sel" : ""}`} style={{ "--a": `var(--p-${more.product})` } as CSSProperties}
      onClick={(x) => { if (!(x.target as HTMLElement).closest(".ado")) onSelect(e.id); }} onKeyDown={(x) => { if (x.key === "Enter" && x.target === x.currentTarget) onSelect(e.id); }}>
      {mark}
      <div className="asay"><h3><span>{e.name}</span>{more.plans && <small>{T("规划者", "Orchestrator")}</small>}</h3>
        {!rest && <p title={said.join(" · ")}><b>{s.word}</b>{s.what && <> <span>{s.what}</span></>}</p>}{more.under}</div>
      <div className="aend">{rest ? <span>{s.word}</span> : <>{Boolean(s.more) && <span className="plus" title={T(`另外还有 ${s.more} 个任务`, `${s.more} more ${s.more === 1 ? "task" : "tasks"}`)}>+{s.more}</span>}
        {more.end ?? (s.since ? <Since at={s.since.at} label={s.since.label} /> : s.rail ? <Rail key={s.rail.task.task_id} task={s.rail.task} now={s.rail.phase} small /> : <State is={MARK[s.mood]} size={16} />)}</>}</div>
      {(s.item || s.again || more.act) && <div className="ado">{more.act}{s.item && <ItemActions item={s.item} desk={desk} most={2} />}{s.again && !PHONE && <Again id={s.again} />}
        {(s.items ?? 0) > 1 && <button type="button" className="link" onClick={() => onSelect(e.id)}>{T(`还有 ${s.items! - 1} 件`, `${s.items! - 1} more`)}</button>}</div>}
      {more.after}
    </div>;
  };

  const agents = cards.filter((c) => c.entity.kind === "agent").map(({ entity, x, y }) => {
    const id = entity.agent_id ?? entity.id;
    const worker = ws.snap.workers.find((w) => w.agent_id === id), brain = plannerOf(entity, ws.brains, board, projectId);
    const items = itemsFor(entity, ws.inbox, tasks), ended = [...events.ended].reverse().find((c) => c.agent === id && c.kind !== "handover");
    const need = signInNeed(worker, ws.nodes, items);
    const says = agentSays({ entity, worker, brain, desk, items, ended, moves });
    return { x, y, plans: Boolean(brain), urgent: isUrgent(says), row: () => row(entity, says, <AgentMark entity={entity} worker={worker} />, {
      product: productOf(entity, worker), plans: Boolean(brain),
      act: need && <AgentSignIn onCard cli={need.cli} node={need.node} refused={need.refused} refresh={desk.refresh} onMore={() => onSelect(entity.id)} />,
      after: <Scan drawn={events.drawn} shown={shownTask(entity, worker, brain, desk, runs, items, ended, moves)} reading={runs} scope={projectId} hidden={hidden} /> }) };
  }).sort((a, b) => Number(b.plans) - Number(a.plans) || a.y - b.y || a.x - b.x); // as they stand on the canvas; only what needs you leaves its place

  const project = cards.find((c) => c.entity.kind === "project" && c.entity.project_id === projectId)?.entity;
  const own = ws.snap.projects.find((p) => p.project_id === projectId);
  const b = batch(runs, ws.inbox), items = project ? itemsFor(project, ws.inbox, tasks) : [], item = items[0];
  const branch = own?.config.git.protected_branches[0], getting = forProject(moves, Boolean(own?.integration_commit));
  const projectSays: Says = item ? { mood: "you", word: headline(item), item, items: items.length }
    : getting && (!own?.integration_commit || !b.runs.length) ? getting.state === "running" ? { mood: "run", word: T("正在取代码", "Getting the code") } : { mood: "bad", word: T("代码没取到", "The code did not arrive"), again: getting.id }
    : deliver && !b.runs.length ? { mood: "you", word: T("可以交付", "Ready to deliver") }
    : b.runs.length ? b.runs.some((r) => asksBack(r, ws.brains)) ? { mood: "hold", word: T("规划者在等你回话", "The orchestrator waits for your answer") }
      : { mood: "hold", word: T("这一批", "This batch"), what: b.runs.length === 1 ? b.runs[0]!.title : T(`${b.runs.length} 批任务`, `${b.runs.length} batches`) }
    : { mood: "rest", word: !own?.integration_commit ? T("还没有代码", "No code yet") : several || !branch ? "" : T(`交付到 ${branch}`, `Delivers to ${branch}`) };
  const said = T(`${b.tasks.length} 个任务做完了 ${b.done} 个`, `${b.done} of ${b.tasks.length} tasks done`);
  const projectRow = project && row(project, projectSays, <span className="mark place"><Icon name="folder" /></span>, {
    product: "place", act: deliver && !b.runs.length && delivery, end: b.tasks.length > 0 && b.runs.length > 0 ? <span title={said}>{b.done} / {b.tasks.length}</span> : undefined,
    under: b.runs.length > 0 && b.tasks.length > 0 && <div className="segs" role="img" aria-label={said}>{b.tasks.map(({ task, phase: p }) => <span key={task.task_id} className={`m-${p.mood}`}>
      <i style={{ width: `${p.mood === "ok" ? 100 : p.step < 0 ? 0 : ((p.step + 0.5) / STEPS.length) * 100}%` }} /></span>)}</div> });
  const envs = cards.filter((c) => c.entity.kind === "env").map(({ entity: e }) => {
    const { rows, more } = onCard(commands.filter((c) => c.env_id === e.id)), c = rows[0], is = envState(e.status);
    const says: Says = c?.state === "running" ? { mood: "run", word: T("正在运行", "Running"), what: c.description, since: { at: c.began_at, label: T("这条命令", "This command") } }
      : c?.stands ? { mood: "bad", word: T("失败", "Failed"), what: c.description } : { mood: is.tone === "wait" ? "bad" : "rest", word: is.text };
    return row(e, { ...says, more: c ? rows.length - 1 + more : 0 }, <EnvMark type={e.env_type} />, { product: "place" });
  });

  // A row that goes to another place glides there, so that what it is about is not lost.
  const box = useRef<HTMLDivElement>(null), were = useRef(new Map<string, number>());
  useLayoutEffect(() => {
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches, now = new Map<string, number>();
    const top = box.current!.getBoundingClientRect().top - box.current!.scrollTop;
    for (const el of box.current!.querySelectorAll<HTMLElement>("[data-row]")) {
      const at = el.getBoundingClientRect().top - top, was = were.current.get(el.dataset.row!);
      now.set(el.dataset.row!, at);
      if (!still && was !== undefined && Math.abs(was - at) > 1 && !el.getAnimations().length) el.animate([{ transform: `translateY(${was - at}px)` }, { transform: "none" }], { duration: 320, easing: "cubic-bezier(.2,.8,.2,1)" });
    }
    were.current = now;
  });

  const top = agents.filter((a) => a.urgent), others = agents.filter((a) => !a.urgent), projectUp = isUrgent(projectSays);
  return <div className="alist" ref={box} inert={hidden} style={{ paddingTop: covered.top ? covered.top + 12 : undefined, paddingBottom: covered.bottom ? covered.bottom + 40 : undefined }} onClick={(e) => { if (e.target === e.currentTarget) onSelect(null); }}>
    <div className="atop">{!PHONE && <button type="button" className="ghost" onClick={desk.add}><Icon name="plus" size={14} />{T("添加", "Add")}</button>}<span />
      <button type="button" className="ghost" onClick={toCanvas}><Icon name="canvas" size={14} />{T("看画布", "Canvas")}</button></div>
    {(top.length > 0 || projectUp) && <section className="abox foryou" aria-label={T("等你处理", "Needs you")}>{projectUp && projectRow}{top.map((a) => a.row())}</section>}
    {others.length > 0 && <section className="abox" aria-label="Agent">{others.map((a) => a.row())}</section>}
    {((project && !projectUp) || envs.length > 0) && <section className="abox" aria-label={T("项目和环境", "Project and Envs")}>{!projectUp && projectRow}{envs}</section>}
  </div>;
}

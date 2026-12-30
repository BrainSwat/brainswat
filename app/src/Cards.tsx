// What a card says while work goes on: the task in hand, how far it is, what it does right now and what else waits. Every
// state has the same rows, so a card keeps its size and the lines keep meeting it.
import type { ReactNode } from "react";
import { ItemActions, agentName, type Desk } from "./Actions";
import { AgentSignIn } from "./AgentSignIn";
import { CodeBar, CodeOnCard } from "./CodeComing";
import { forPlanner, forProject, forTask, type Move } from "./codeText";
import { CHECKS_FAILED, STEPS, agentNow, asksBack, batch, isReviewed, phase, planning, plannerTaken, type Change, type Phase, type Planning, type Told } from "./flow";
import { PHONE } from "./frame";
import { T, clock, shortClock } from "./i18n";
import { configOf } from "./Knobs";
import { Mark, Rail, Since } from "./Marks";
import { activity, availability, headline, noQuota, shortCount, turnTrouble, type Line } from "./model";
import { standing } from "./Order";
import { signInNeed } from "./signIn";
import { State, type Stand } from "./State";
import { EVENT_LOOK, PLANNING_SAYS, stateWords, type Glyph } from "./stages";
import type { Brain, Entity, InboxItem, Project, Run, Task, Worker } from "./types";

const list = (names: string[]) => names.slice(0, 3).join(T("、", ", "));
/** That its checks did not pass before: in the attempt before this one, or in this one, which it is putting right. */
export function Again({ task }: { task: Task }) {
  const before = task.previous_attempt;
  const fixes = task.progress?.fix_round ?? 0;
  const failed = CHECKS_FAILED.includes(before?.status ?? "") && task.status !== "ACCEPTED"; // it is in: no alarm any more
  if (task.attempt_no < 2 && !fixes) return null;
  const names = before?.failed_checks.length ? list(before.failed_checks) : "";
  const why = [failed ? T(`上一次没通过检查${names && `：${names}`}`, `The attempt before failed its checks${names && `: ${names}`}`) : task.attempt_no > 1 && T("这个任务又做了一次", "This task was started again"),
    fixes > 0 && T(`这一次有 ${fixes} 轮检查没通过，它在改`, `Its checks failed ${fixes === 1 ? "once" : `${fixes} times`} in this attempt and it puts that right`)].filter(Boolean).join(T("；", "; "));
  return <span className={`again-no ${failed || fixes ? "bad" : ""}`} title={why}><Mark glyph={failed || fixes ? "bad" : "back"} />{fixes ? T(`修复轮 ${fixes}`, `Fix round ${fixes}`) : T(`第 ${task.attempt_no} 次`, `Try ${task.attempt_no}`)}</span>;
}

const failedChecks = (task: Task): string[] => (task.verification?.results ?? []).filter((r) => !r.passed).map((r) => r.name);
/** What happens in this state right now, as far as anyone reported it. */
export function detail(task: Task, now: Phase, all: Task[], desk: Desk): string {
  const { progress } = task;
  switch (now.is) {
    case "taken": return T("正在准备代码", "Getting the code ready");
    case "work": case "quiet": return progress?.last_action ? activity(progress.last_action) : T("刚开始，还没有输出", "Just started, no output yet");
    case "env": return T(`等「${agentName(desk, progress!.env_wait!.env_id)}」空出来`, `Waits until “${agentName(desk, progress!.env_wait!.env_id)}” is free`);
    case "check": return progress?.verification?.name ? T(`正在运行「${progress.verification.name}」`, `Running “${progress.verification.name}”`) : T("正在运行检查", "Running the checks");
    case "handin": return T("正在交回改动", "Handing in the changes");
    case "review": return T("检查通过了，已交回", "Passed its checks and handed in");
    case "merge": return T("正在合入这一批的代码", "Merging into the batch's code");
    case "merged": case "kept": return T(`${clock(task.updated_at)} 完成`, `Finished at ${clock(task.updated_at)}`);
    case "asks": case "failed": { const names = failedChecks(task); return names.length ? T(`没通过：${list(names)}`, `Did not pass: ${list(names)}`) : task.verification?.summary ?? ""; }
    case "conflict": return T("和别的改动冲突", "Conflicts with other changes");
    case "deps": case "quota": case "balance": return standing(task, all, desk.ws.inbox).text;
    case "busy": { const worker = desk.ws.snap.workers.find((w) => w.agent_id === task.target_agent); const n = configOf(task.target_agent, worker, desk).config?.max_concurrency ?? worker?.max_concurrency /* what is set counts, as in the server */ ?? 1; return T(`它同时只做 ${n} 个任务，可以调多`, `It does ${n} at a time; you can allow more`); }
    default: return "";
  }
}

/** Accessible name for a button on a card that opens a task's conversation. */
const taskTalkLabel = (shown: string): string => T(`${shown}，打开任务对话`, `${shown}, open task conversation`);

/** One line of a card; what does not fit is in its title. */
const Row = ({ children, glyph, when, mood, onClick, label }: {
  children: string; glyph?: Glyph; when?: string | null; mood?: string; onClick?: () => void; label?: string;
}) => <p className={`ln ${mood ?? ""}`} title={children}>
  {glyph && <Mark glyph={glyph} />}{onClick ? <button type="button" className="go-task" data-card-act aria-label={label} onClick={onClick}>{children}</button> : <span>{children}</span>}{when && <time className="when" title={clock(when)}>{shortClock(when)}</time>}</p>;
/** What the operator is asked for, on the sign above a card. */
const asksFor = (item: InboxItem): string => (item.kind === "review" ? T("等你批准", "Needs your OK") : item.kind === "permission" ? T("等你允许", "Needs your permission") : T("等你", "Needs you"));
const Tag = ({ mood, glyph, text, fresh }: { mood: string; glyph: Glyph; text: string; fresh?: boolean }) => <span className={`flag m-${mood} ${fresh ? "fresh" : ""}`}><Mark glyph={glyph} />{text}</span>;

/** The buttons of the first thing the operator can settle here, and how many more there are. */
function Buttons({ item, desk, more, onMore }: { item: InboxItem; desk: Desk; more: number; onMore: () => void }) {
  return <div className="settle"><ItemActions item={item} desk={desk} primary={false} most={2} />
    {more > 0 && <button className="more" onClick={onMore}>{T(`还有 ${more} 件`, `${more} more`)}</button>}</div>;
}

/** Which task an agent card's `.stage` shows, or null when it rests or shows the planner's own turn. */
export function cardTask({ item, main, does, trouble, ended, codeRunning }: {
  item?: InboxItem; main: Told | null; does: Planning | null; trouble: unknown; ended?: Change; codeRunning?: boolean;
}): string | null {
  if (item) return main && (main.task.task_id === item.task_id || item.task_ids?.includes(main.task.task_id)) ? main.task.task_id : null;
  if (codeRunning || does) return null;
  if (main && !(trouble && main.phase.step < 0)) return main.task.task_id;
  if (!trouble && ended?.task && EVENT_LOOK[ended.kind].mood === "ok") return ended.task.task_id;
  return null;
}

/** The task currently shown on an agent card, using the same precedence as `AgentBody`. */
export function shownTask(entity: Entity, worker: Worker | undefined, brain: Brain | undefined, desk: Desk, runs: Run[], items: InboxItem[], ended: Change | undefined, moves: Move[]): string | null {
  const { ws, projectId } = desk;
  const id = entity.agent_id ?? entity.id;
  const item = items[0];
  const { main } = agentNow(id, runs, ws.inbox, item?.task_id ?? item?.task_ids?.[0]);
  return cardTask({
    item, main, does: planning(brain, projectId), trouble: availability(entity, worker, ws.nodes, Boolean(brain)),
    ended, codeRunning: Boolean(brain && forPlanner(moves, id)?.state === "running"),
  });
}

export function AgentBody({ entity, worker, brain, desk, runs, items, ended, onOpen, plain, moves }: {
  entity: Entity; worker?: Worker; brain?: Brain; desk: Desk; runs: Run[]; items: InboxItem[]; ended?: Change; onOpen: () => void; moves: Move[]; plain: boolean; // nothing was asked for yet: a card at rest says no more than who it is
}) {
  const { ws, projectId } = desk;
  const id = entity.agent_id ?? entity.id;
  const item = items[0];
  const { main, others } = agentNow(id, runs, ws.inbox, item?.task_id ?? item?.task_ids?.[0]);
  const all = runs.find((r) => r.run_id === main?.task.run_id)?.tasks ?? [];
  const does = planning(brain, projectId);
  const trouble = availability(entity, worker, ws.nodes, Boolean(brain));
  const need = signInNeed(worker, ws.nodes, items);
  const signIn = need && <AgentSignIn onCard cli={need.cli} node={need.node} refused={need.refused} refresh={desk.refresh} onMore={onOpen} />;
  const flag = item ? <Tag mood="you" glyph="you" text={asksFor(item)} />
    : ended ? <Tag key={ended.key} mood={EVENT_LOOK[ended.kind].mood} glyph={EVENT_LOOK[ended.kind].glyph} text={EVENT_LOOK[ended.kind].say()} fresh /> : null;
  const buttons = item && <>{signIn}<Buttons item={item} desk={desk} more={items.length - 1} onMore={onOpen} /></>;

  const rest = [others.stopped && T(`${others.stopped} 个停下了`, `${others.stopped} stopped`), others.going && T(`${others.going} 个在做`, `${others.going} under way`),
    others.reviewed && T(`${others.reviewed} 个等审查`, `${others.reviewed} to review`), others.waiting && T(`${others.waiting} 个在等`, `${others.waiting} waiting`)].filter(Boolean);
  const also = rest.length ? T(`另外 ${rest.join("，")}`, `Also ${rest.join(", ")}`) : "";

  const count = others.stopped + others.going + others.reviewed + others.waiting;

  const about = (task: Task, now: Phase, foot: ReactNode, word?: string) => <>
    {flag}
    <div className="tt"><button type="button" className="go-task" data-card-act title={task.title} aria-label={taskTalkLabel(task.title)} onClick={() => desk.openTaskTalk(task.task_id)}>{task.title}</button>{count > 0 && <button type="button" className="plus" data-card-act title={also} aria-label={T(`+${count}，${also}，打开 Agent 详情`, `+${count}, ${also}, open agent details`)} onClick={onOpen}>+{count}</button>}<Again task={task} />{now.step >= 0 && ["run", "hold"].includes(now.mood) && <Since at={task.progress?.started_at} label={T("这一次", "This attempt")} />}</div>
    <div className={`stage m-${now.mood}`}><Rail key={task.task_id} task={task} now={now} />
      <span className="word">{word ?? stateWords(now, { checked: task.progress?.verification, reviewed: isReviewed(task, brainOf(desk, runs, task), projectId) })}</span></div>
    <div className="foot">{foot}</div>
  </>;

  // What the operator can settle comes first, then the planner's own turn, then the task in hand.
  if (item && !(main && (main.task.task_id === item.task_id || item.task_ids?.includes(main.task.task_id)))) {
    return <>{flag}<div className="tt two" title={headline(item)}><b>{headline(item)}</b></div><div className="foot">{buttons}</div></>;
  }
  if (item && main) return about(main.task, main.phase, buttons);
  const code = brain && forPlanner(moves, id);
  const mainLine = main ? `${main.task.title} · ${stateWords(main.phase)}` : "";
  const ownRow = main && <Row label={taskTalkLabel(mainLine)} onClick={() => desk.openTaskTalk(main.task.task_id)}>{mainLine}</Row>;
  if (code?.state === "running") return <>{flag}<CodeOnCard move={code} title={T("在取代码", "Getting the code")}>{ownRow}</CodeOnCard></>;
  if (does) {
    const b = batch(plannedBy(brain, runs), ws.inbox);
    return <>{flag}<div className="tt"><b>{PLANNING_SAYS[does]()}</b><Since at={brain!.turn?.started_at} label={T("这一轮", "This turn")} /></div>
      <div className="stage m-run"><span className="busy-bar" aria-hidden="true" /></div>
      <div className="foot">{brain!.turn?.step && <Row>{activity(brain!.turn.step)}</Row>}{ownRow ?? (b.tasks.length > 0 && <Tally tasks={b.tasks.map((t) => t.phase)} />)}</div></>;
  }
  if (main && !(trouble && main.phase.step < 0)) {
    const own = forTask(moves, worker?.node_id, main.phase);
    if (own) return about(main.task, main.phase, <CodeBar move={own} />, T("在取代码", "Getting the code"));
    const what = detail(main.task, main.phase, all, desk);
    const before = main.task.previous_attempt;
    const last = !also && (main.phase.is === "again" || (main.phase.step >= 0 && main.phase.step < 3)) && CHECKS_FAILED.includes(before?.status ?? "") && before!.failed_checks.length > 0 ? T(`上一次没通过：${list(before!.failed_checks)}`, `Failed last time: ${list(before!.failed_checks)}`) : "";
    return about(main.task, main.phase, <>{what && <Row onClick={main.phase.is === "busy" && !PHONE ? onOpen : undefined}>{what}</Row>}{trouble ? <Row mood="wait">{trouble.text}</Row> : (also || last) && <Row>{also || last}</Row>}{signIn}</>);
  }
  if (!trouble && ended?.task && EVENT_LOOK[ended.kind].mood === "ok") {
    const task = runs.flatMap((r) => r.tasks).find((t) => t.task_id === ended.task!.task_id) ?? ended.task;
    const now = phase(task, ws.inbox);
    return about(task, now, <Row>{detail(task, now, [], desk)}</Row>);
  }
  if (code && !trouble) return <>{flag}<CodeOnCard move={code} title="" /></>;
  if (plain && !trouble && !signIn && !ended && !turnTrouble(brain) && !noQuota(worker, brain)) return null;
  return <>{flag}<Resting entity={entity} worker={worker} brain={brain} desk={desk} runs={runs} trouble={trouble} waiting={main?.task} also={also} signIn={signIn} /></>;
}

/** With several planners, each speaks of its own batches. */
const plannedBy = (brain: Brain | undefined, runs: Run[]): Run[] => runs.filter((r) => !r.owner_brain_id || r.owner_brain_id === brain?.brain_id);

/** The planner of the task's batch. */
export const brainOf = (desk: Desk, runs: Run[], task: Task): Brain | undefined => {
  const owner = runs.find((r) => r.run_id === task.run_id)?.owner_brain_id;
  return desk.ws.brains.find((b) => b.brain_id === owner && !b.revoked_at);
};

/** The tasks of the open batches by where they stand, as marks with a number. */
function Tally({ tasks }: { tasks: Phase[] }) {
  const n = (test: (p: Phase) => boolean) => tasks.filter(test).length;
  const all: [string, Stand, number, string][] = [
    ["you", "you", n((p) => p.mood === "you"), T("等你", "waiting for you")], ["bad", "bad", n((p) => p.mood === "bad"), T("没做成", "failed")],
    ["run", "run", n((p) => p.mood === "run"), T("在做", "under way")], ["review", "review", n((p) => p.mood === "review"), T("等审查", "to review")],
    ["hold", "wait", n((p) => p.mood === "hold" || p.mood === "rest"), T("还在等", "waiting")], ["ok", "ok", n((p) => p.mood === "ok"), T("做完", "done")]];
  const some = all.filter(([, , count]) => count);
  return <div className="tally" role="img" aria-label={some.map(([, , count, word]) => T(`${count} 个${word}`, `${count} ${word}`)).join(T("，", ", "))}>
    {some.map(([mood, is, count, word]) => <span key={mood} title={T(`${count} 个${word}`, `${count} ${word}`)}><State is={is} at={3} size={14} />{count}</span>)}</div>;
}

/** What the planner has before it between its turns. */
function waitsForPlanner(tasks: Phase[], taken: boolean): string {
  const back = tasks.filter((p) => p.mood === "review").length;
  const out = tasks.filter((p) => p.mood === "run" || p.is === "quiet" || p.is === "env").length;
  return back && taken ? T(`排队中：${back} 个结果等它审查`, `Queued: ${back} ${back === 1 ? "result waits" : "results wait"} for its review`)
    : back ? T(`${back} 个结果等它审查`, `${back} ${back === 1 ? "result waits" : "results wait"} for its review`)
    : out ? T(`派出的 ${out} 个任务在做`, `${out} ${out === 1 ? "task" : "tasks"} it gave out under way`) : "";
}

function Resting({ entity, worker, brain, desk, runs, trouble, waiting, also, signIn }: {
  entity: Entity; worker?: Worker; brain?: Brain; desk: Desk; runs: Run[]; trouble: Line | null; waiting?: Task; also: string; signIn: ReactNode;
}) {
  const id = entity.agent_id ?? entity.id;
  const mine = runs.flatMap((r) => r.tasks).filter((t) => t.target_agent === id && t.status === "ACCEPTED");
  const last = mine.reduce<Task | null>((a, b) => (a && a.updated_at >= b.updated_at ? a : b), null);
  const open = batch(plannedBy(brain, runs), desk.ws.inbox);
  const plans = brain && open.runs.length ? waitsForPlanner(open.tasks.map((t) => t.phase), plannerTaken(brain, desk.projectId)) : "";
  const now: Line = trouble ?? turnTrouble(brain) ?? noQuota(worker, brain) ?? (plans ? { tone: "idle", text: plans } : { tone: "ok", text: T("空闲", "Ready") });
  const facts = mine.length > 0 ? T(`做完 ${mine.length} 个任务`, `${mine.length} ${mine.length === 1 ? "task" : "tasks"} done`) : "";
  const waitText = waiting ? T(`等着做「${waiting.title}」`, `Next: “${waiting.title}”`) : "";
  return <><div className={`tt calm ${now.tone}`} title={now.text}>{now.tone === "ok" ? <State is="idle" /> : now.tone === "wait" ? <State is="bad" /> : null}<b>{now.text}</b></div>
    <div className="foot">{signIn ? signIn : brain?.waits_for_place && !trouble ? <Row>{brain.driver_detail ?? ""}</Row> : plans && !trouble && open.tasks.length > 0 ? <Tally tasks={open.tasks.map((t) => t.phase)} /> : waiting ? <><Row label={taskTalkLabel(waitText)} onClick={() => desk.openTaskTalk(waiting.task_id)}>{waitText}</Row>{also && <Row>{also}</Row>}</> : last && <>
      <Row glyph="ok" when={last.updated_at} label={taskTalkLabel(last.title)} onClick={() => desk.openTaskTalk(last.task_id)}>{last.title}</Row>{facts && <Row>{facts}</Row>}</>}{!waiting && !last && !plans && !(brain?.waits_for_place && !trouble) && <Row mood="faint">{brain ? T("说一个目标，它来拆任务", "Name a goal and it splits the work") : T("在这个项目里还没有做过任务", "No tasks in this project yet")}</Row>}</div></>;
}

/** The project: how far the open batches are, task by task, what is checked or merged now, and what was merged last. */
export function ProjectBody({ project, desk, runs, items, ended, onOpen, delivery, deliver, plain, moves }: {
  moves: Move[]; project?: Project; desk: Desk; runs: Run[]; items: InboxItem[]; ended?: Change; onOpen: () => void; delivery: ReactNode; deliver: boolean; plain: boolean;
}) {
  const b = batch(runs, desk.ws.inbox);
  const item = items[0];
  const flag = item ? <Tag mood="you" glyph="you" text={asksFor(item)} />
    : deliver && !b.runs.length ? <Tag mood="you" glyph="you" text={T("可以交付", "Ready to deliver")} />
    : ended && (b.paused || ended.kind !== "batchPaused") ? <Tag key={ended.key} mood={EVENT_LOOK[ended.kind].mood} glyph={EVENT_LOOK[ended.kind].glyph} text={EVENT_LOOK[ended.kind].say()} fresh /> : null;
  const last = b.last && <Row mood="last" glyph="ok" when={b.last.updated_at}>{T(`已合入 ${b.last.title}`, `Merged ${b.last.title}`)}</Row>;
  const buttons = item && <><Row mood="you">{headline(item)}</Row><Buttons item={item} desk={desk} more={items.length - 1} onMore={onOpen} /></>;
  const code = Boolean(project?.integration_commit), move = item ? undefined : forProject(moves, code);
  if (move && (!code || !b.runs.length)) return <>{flag}<CodeOnCard move={move} title={move.kind === "sync" ? T("正在取新的代码", "Getting the newest code") : T("正在取代码", "Getting the code")} /></>;
  if (!b.runs.length) {
    if (plain && code && !item && !deliver) return <p className="ln first">{T("改好的先汇到这里，你点头才交付", "Finished work comes together here; you say when it is delivered")}</p>;
    return <>{flag}<div className={code ? "tt calm two" : "tt calm"}><b>{code ? T("改好的先汇到这里", "Finished work comes together here") : T("还没有代码", "No code yet")}</b></div>
      <div className="foot">{buttons || <>{last}{delivery}</>}</div></>;
  }
  const title = b.runs.length === 1 ? b.runs[0]!.title : T(`${b.runs.length} 批任务`, `${b.runs.length} batches`);
  const total = b.tasks.length;
  const quiet = [b.working > 0 && T(`${b.working} 个 Agent 在工作`, `${b.working} ${b.working === 1 ? "agent" : "agents"} working`), b.tokens > 0 && `${shortCount(b.tokens)} token`].filter(Boolean).join(" · ");
  const now = b.closing ? <Row glyph="check">{T("全部做完，正在做最后的检查", "All done, running the closing check")}</Row>
    : b.merging.length ? <Row glyph="merge">{T(`正在合入 ${b.merging[0]!.title}`, `Merging ${b.merging[0]!.title}`)}</Row>
      : b.checking.length ? <Row glyph="check">{T(`正在检查 ${b.checking[0]!.title}`, `Checking ${b.checking[0]!.title}`)}</Row> : null;
  const said = T(`${total} 个任务做完了 ${b.done} 个`, `${b.done} of ${total} tasks done`);
  return <>{flag}
    <div className="tt"><b title={title}>{title}</b>{total > 0 && <span className="of" title={said}><b key={b.done}>{b.done}</b>/ {total}</span>}</div>
    {total > 0 ? <div className="segs" role="img" aria-label={said}>{b.tasks.map(({ task, phase: p }) => <span key={task.task_id} className={`m-${p.mood}`} title={`${task.title} · ${agentName(desk, task.target_agent)} · ${stateWords(p)}`}>
      <i style={{ width: `${p.mood === "ok" ? 100 : p.step < 0 ? 0 : ((p.step + 0.5) / STEPS.length) * 100}%` }} /></span>)}</div>
      : <div className={`stage ${b.runs.some((run) => asksBack(run, desk.ws.brains)) ? "m-you" : "m-hold"}`}><span className="word">{b.runs.some((run) => asksBack(run, desk.ws.brains)) ? T("规划者在等你回话", "The orchestrator waits for your answer") : b.runs.some((run) => planning(desk.ws.brains.find((x) => x.brain_id === run.owner_brain_id && !x.revoked_at), desk.projectId) === "plan") ? T("规划者在拆任务", "The orchestrator splits the work") : T("等规划者拆任务", "Waits to be planned")}</span></div>}
    <div className="foot">{buttons || <>{now ?? last}{now && last}
      <p className="ln quiet"><span>{quiet}</span><Since at={b.since} label={T("这一批", "This batch")} /></p>{delivery}</>}</div></>;
}

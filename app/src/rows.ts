// What a row of the list says of an agent: the state first, then what about. The list stands for the canvas where that is too
// narrow (AgentList.tsx); the words and what comes before what are those of the cards (Cards.tsx).
import type { Desk } from "./Actions";
import { brainOf, detail } from "./Cards";
import { forPlanner, forTask, type Move } from "./codeText";
import { agentNow, isReviewed, planning, type Change, type Mood, type Phase } from "./flow";
import { T } from "./i18n";
import { availability, headline, noQuota, turnTrouble } from "./model";
import { EVENT_LOOK, PLANNING_SAYS, stateWords } from "./stages";
import type { Brain, Entity, InboxItem, Task, Worker } from "./types";

export interface Says {
  mood: Mood; word: string; what?: string;
  since?: { at: string | null | undefined; label: string };
  rail?: { task: Task; phase: Phase };
  /** More tasks of it than the one the row is about. */
  more?: number;
  /** What the operator can settle here: the first thing, and how many there are. */
  item?: InboxItem; items?: number;
  /** Code that did not arrive, and can be fetched again. */
  again?: string;
}
/** Goes to the top: something waits for the operator, or stopped and can be settled here. */
export const isUrgent = (s: Says): boolean => s.mood === "you" || (s.mood === "bad" && Boolean(s.item));

export function agentSays({ entity, worker, brain, desk, items, ended, moves }: {
  entity: Entity; worker?: Worker; brain?: Brain; desk: Desk; items: InboxItem[]; ended?: Change; moves: Move[];
}): Says {
  const { ws, projectId } = desk;
  const runs = ws.snap.snapshot?.runs ?? [];
  const id = entity.agent_id ?? entity.id, item = items[0];
  const { main, others } = agentNow(id, runs, ws.inbox, item?.task_id ?? item?.task_ids?.[0]);
  const more = others.stopped + others.going + others.reviewed + others.waiting;
  const words = main ? stateWords(main.phase, { checked: main.task.progress?.verification, reviewed: isReviewed(main.task, brainOf(desk, runs, main.task), projectId) }) : "";
  if (item) {
    const own = main && (main.task.task_id === item.task_id || item.task_ids?.includes(main.task.task_id));
    const stopped = own && main.phase.mood === "bad";
    const word = stopped ? words : item.kind === "review" ? T("等你批准", "Needs your OK") : item.kind === "permission" ? T("等你允许", "Needs your permission") : T("等你", "Needs you");
    return { mood: stopped ? "bad" : "you", word, what: own ? main.task.title : headline(item), item, items: items.length, more };
  }
  const code = brain && forPlanner(moves, id);
  if (code?.state === "running") return { mood: "run", word: T("正在取代码", "Getting the code") };
  const does = planning(brain, projectId);
  if (does) return { mood: "run", word: PLANNING_SAYS[does](), since: { at: brain!.turn?.started_at, label: T("这一轮", "This turn") } };
  const trouble = availability(entity, worker, ws.nodes, Boolean(brain));
  if (main && !(trouble && main.phase.step < 0)) {
    const coming = forTask(moves, worker?.node_id, main.phase);
    // These say until when, or for what, and that says more than the state.
    const why = !coming && ["quota", "balance", "env", "busy"].includes(main.phase.is) && detail(main.task, main.phase, runs.find((r) => r.run_id === main.task.run_id)?.tasks ?? [], desk);
    return { mood: main.phase.mood, word: coming ? T("正在取代码", "Getting the code") : why || words, what: main.task.title, more, rail: main.phase.step >= 0 ? main : undefined };
  }
  const wrong = trouble ?? turnTrouble(brain) ?? noQuota(worker, brain);
  if (wrong) return { mood: wrong.tone === "wait" ? "bad" : "hold", word: wrong.text, what: main ? T(`${more + 1} 个任务在等它`, `${more + 1} ${more ? "tasks wait" : "task waits"} for it`) : (!trouble && brain?.waits_for_place && brain.driver_detail) || undefined };
  if (code) return { mood: "bad", word: T("代码没取到", "The code did not arrive"), again: code.id };
  if (ended) return { mood: EVENT_LOOK[ended.kind].mood, word: EVENT_LOOK[ended.kind].say(), what: ended.task?.title };
  return { mood: "rest", word: T("空闲", "Ready") };
}

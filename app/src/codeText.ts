// Code on its way: which part of the page it concerns, and what that part says. No React here.
import type { Activity } from "./activity";
import type { LineState, Phase } from "./flow";
import { T } from "./i18n";
import type { CodeWait } from "./types";

/** What is needed to choose what is shown. How far it is changes every second: only the bar itself asks for that. */
export type Move = Pick<Activity, "id" | "kind" | "state" | "agent_id" | "node_id">;
const CODE: Activity["kind"][] = ["import", "sync", "planner_code", "task_code"];
export const movesOf = (all: Activity[], projectId: string | null): Move[] => all.filter((a) => a.project_id === projectId && CODE.includes(a.kind))
  .map(({ id, kind, state, agent_id, node_id }) => ({ id, kind, state, agent_id, node_id }));

/** On the page of the computers: agents being installed there have a place of their own. */
export const atNode = (all: Activity[]): Activity[] => all.filter((a) => CODE.includes(a.kind));

/** On the project's card: what comes into it now, or its first code that did not come. */
export const forProject = (moves: Move[], hasCode: boolean): Move | undefined => moves.find((m) => (m.kind === "import" || m.kind === "sync") && m.state === "running")
  ?? (hasCode ? undefined : moves.find((m) => m.kind === "import" && m.state !== "done"));
/** On a planner's card. One that the user stopped is no trouble: the next message fetches it. */
export const forPlanner = (moves: Move[], agent: string): Move | undefined => moves.find((m) => m.kind === "planner_code" && m.agent_id === agent && (m.state === "running" || m.state === "failed"));
/** What a task that was just taken waits for. All tasks of a project on one computer wait for the same download, which is listed once. */
export const forTask = (moves: Move[], node: string | null | undefined, now: Phase | undefined): Move | undefined => (now?.is === "taken" ? moves.find((m) => m.kind === "task_code" && m.node_id === node && m.state === "running") : undefined);

/** The line between an agent and the project while its code comes along it. What waits for the user, or went wrong, stays in sight. */
export const codeLine = (line: LineState, move: Move | undefined): LineState => (move?.state === "running" && line.is !== "you" && line.is !== "bad" ? { is: "code", n: 1, back: true } : line);

/** Whether a message sent now waits for code. A planner's failed download starts again with it; a project's stopped import does not, and is answered without the code. */
export const willWait = (moves: Move[], agent: string | undefined, code: CodeWait | null | undefined, hasCode: boolean): boolean => (hasCode
  ? Boolean(code) || (agent !== undefined && forPlanner(moves, agent)?.state === "running") : forProject(moves, false)?.state === "running");

/** What the conversation says in the place of an answer. */
export function waitTitle({ state, error }: CodeWait): string {
  if (state === "failed") return error ? T("代码没取到", "The code did not arrive") : T("取代码停下了", "Getting the code was stopped");
  return T("在等代码，到了就接着回答你", "Waiting for the code, then you get your answer");
}
/** In the box to write in, where what is sent now waits. */
export const waitHint = (begun: boolean): string => (begun ? T("可以接着说，代码到了就回答", "Go on writing; it is answered once the code is here") : T("说一个目标，代码到了就开始", "Describe a goal; it starts once the code is here"));

// What the operator has chosen for the planner's questions so far (F91). The rules, without React; `Questions.tsx` draws them.
import { T } from "./i18n";
import type { Outcome, Question } from "./types";

/** Of one question: the options by their place, whether the operator writes an answer, and what. */
export interface Picked { choices: number[]; own: boolean; text: string }
const nothing: Picked = { choices: [], own: false, text: "" };

/** Half an answer is kept like any other text that was typed and not sent (`drafts.ts`). What does not fit is no answer. */
export function unpackPicks(questions: Question[], kept: string): Picked[] {
  let found: unknown;
  try { found = JSON.parse(kept || "[]"); } catch { found = []; }
  return questions.map((question, i) => {
    const pick = (Array.isArray(found) ? found[i] : null) as Partial<Picked> | null;
    const { choices, own, text } = pick ?? {};
    return Array.isArray(choices) && choices.every((n) => Number.isInteger(n) && n >= 0 && n < question.options.length) && typeof own === "boolean" && typeof text === "string"
      ? { choices, own, text } : nothing;
  });
}

/** One more option, or one less; where only one may be chosen, that one instead. What was written stays, also while it does not count. */
export function choose(question: Question, pick: Picked, what: number): Picked {
  if (!question.multiple) return { ...pick, choices: [what], own: false };
  return { ...pick, choices: pick.choices.includes(what) ? pick.choices.filter((n) => n !== what) : [...pick.choices, what].sort((a, b) => a - b) };
}

/** Own words count from the first letter on, and no longer once they are gone. */
export const write = (question: Question, pick: Picked, text: string): Picked => ({ choices: question.multiple || !text.trim() ? pick.choices : [], own: text.trim() !== "", text });

export const isAnswered = (pick: Picked): boolean => (pick.own ? pick.text.trim() !== "" : pick.choices.length > 0);
export const toSend = (picks: Picked[]) => picks.map((pick) => ({ choices: pick.choices, text: pick.own ? pick.text.trim() : "" }));

/** What became of questions that nobody answered with the buttons. */
export const outcomeText = (state: Outcome): string => ({
  open: "", answered: "",
  message: T("你直接回了话", "you wrote back instead"),
  replaced: T("规划者换了问题", "the orchestrator asked something else instead"),
  withdrawn: T("规划者收回了，不用答", "taken back, no answer needed"),
  stopped: T("这一批停了，不用答", "the batch was stopped, no answer needed"),
})[state];

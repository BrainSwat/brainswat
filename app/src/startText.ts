// Where a task goes on when it is done again: what the next attempt gets of the earlier ones, and what it does not.
import { T } from "./i18n";

/** As the server planned it (`retry_start` in `scheduling/recovery.py`). */
export interface Start { session?: "continue" | "new"; code?: "branch" | "worktree" | "merge" | "base" | "integration"; files?: number }

export function startText(start?: Start | null): string {
  if (!start?.code) return "";
  const files = start.files ? T(`（改了 ${start.files} 个文件）`, ` (${start.files} ${start.files === 1 ? "file" : "files"} changed)`) : "";
  const code = {
    branch: T(`接着上次的代码${files}`, `on the last attempt's code${files}`), worktree: T("接着它电脑上还没保存的代码", "on the unsaved code on its computer"),
    merge: T("把上次的改动放到最新的代码上", "with the last attempt's changes on the latest code"), base: T("从头做，不带之前的代码", "from scratch, without earlier code"),
    integration: T("从现在的代码重新做", "again from the present code"),
  }[start.code];
  return code + (start.session === "continue" ? T("，记得之前的对话", ", remembering its conversation") : start.code === "base" || start.code === "integration" ? "" : T("，之前的对话看不到", ", without the earlier conversation"));
}

/** Before a task goes to another agent: agents cannot read each other's conversations, so what goes along is said first.
    `saved`: whether any attempt's code was pushed; undefined when several tasks are meant. */
export function handover(from: string, to: string, saved?: boolean): string {
  if (saved === false) return T(`${from} 的代码没有保存下来，${to} 会从头做，只带上任务要求和你写的话。`, `None of ${from}'s code was saved. ${to} starts from scratch, with the request and what you write here.`);
  return T(`${to} 会带上：保存过的代码、上次的总结和没通过的检查。不会带上：${from} 的对话，和没保存的改动。`, `${to} gets the saved code, the last summary and the checks that failed. It does not get ${from}'s conversation or changes that were not saved.`)
    + (saved === undefined ? T("没有保存过代码的任务会从头做。", " A task without saved code starts from scratch.") : "");
}

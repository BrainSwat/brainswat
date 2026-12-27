// What the page says about long work (activity.ts). No React here.
import type { Activity } from "./activity";
import { T } from "./i18n";
import { PRODUCT } from "./signIn";

type Say = (what: string) => string;
/** Under way, done, not done. */
const WORDS: Record<Activity["kind"], [Say, Say, Say]> = {
  import: [() => T("正在取代码", "Getting the code"), () => T("代码到了", "The code is here"), () => T("代码没取到", "The code did not arrive")],
  sync: [() => T("正在取新的代码", "Getting the newest code"), () => T("代码是最新的了", "The code is up to date"), () => T("没取到新的代码", "The newest code did not arrive")],
  planner_code: [() => T("规划者在取代码", "The orchestrator is getting the code"), () => T("规划者取到代码了", "The orchestrator has the code"), () => T("规划者没取到代码", "The orchestrator did not get the code")],
  task_code: [() => T("正在取任务要用的代码", "Getting the code for a task"), () => T("任务的代码到了", "The code for the task is here"), () => T("任务的代码没取到", "The code for the task did not arrive")],
  branch: [(x) => T(`正在取分支 ${x}`, `Getting the branch ${x}`), (x) => T(`分支 ${x} 到了`, `The branch ${x} is here`), (x) => T(`分支 ${x} 没取到`, `The branch ${x} did not arrive`)],
  install: [(x) => T(`正在安装 ${x}`, `Installing ${x}`), (x) => T(`${x} 装好了`, `${x} is installed`), (x) => T(`${x} 没装好`, `${x} was not installed`)],
  update: [(x) => T(`正在更新 ${x}`, `Updating ${x}`), (x) => T(`${x} 更新好了`, `${x} is up to date`), (x) => T(`${x} 没更新好`, `${x} was not updated`)],
  download: [(x) => T(`正在下载 ${x}`, `Downloading ${x}`), (x) => T(`${x} 可以用了`, `${x} is ready`), (x) => T(`${x} 没下载好`, `${x} was not downloaded`)],
};
const NAMES: Record<string, string> = { ...PRODUCT, libreoffice: "LibreOffice", tailscale: "Tailscale" };

/** What it does, or how it ended. */
export function activityTitle({ kind, state, subject }: Pick<Activity, "kind" | "state" | "subject">): string {
  if (state === "cancelled") return T("已停止", "Stopped");
  return WORDS[kind][state === "running" ? 0 : state === "done" ? 1 : 2](NAMES[subject] ?? subject);
}

const STEPS: Record<string, [zh: string, en: string]> = {
  connect: ["正在连接", "Connecting"], prepare: ["正在准备", "Getting ready"], retry: ["断了，马上再试", "Cut off, trying again"], finish: ["马上就好", "Almost there"], receive: ["正在接收", "Receiving"], check: ["正在核对", "Checking it"], node: ["正在下载 Node.js", "Downloading Node.js"],
  waiting: ["等另一个装完", "Waiting for another one"], unpack: ["正在解压", "Unpacking"], install: ["正在安装", "Installing"], verify: ["正在试运行", "Trying it out"], download: ["正在下载", "Downloading"], libraries: ["正在准备系统库", "Getting system libraries"],
};
/** The step under way, where the page has words for it. */
export const stepText = (step: string | null): string => (step && STEPS[step] ? T(...STEPS[step]) : "");

/** One end of a transfer. `here`: this computer's name in the list of computers. */
export function endText(end: string, here: string | undefined, phone: boolean): string {
  if (end === "github") return "GitHub";
  if (end === "git") return T("Git 网站", "Git host");
  if (end === "folder") return T("文件夹", "Folder");
  return end === "server" || end === here ? (phone ? T("运行 BrainSwat 的电脑", "The computer that runs BrainSwat") : T("这台电脑", "This computer")) : end;
}

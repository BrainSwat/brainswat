// The coding agents a computer has: installing and updating them, and one of them as a line in a list. How far an installation is
// comes from the server (activity.ts), so every window shows the same and a page that was closed finds it again.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { activitiesQuery, useActivities, type Activity } from "./activity";
import { stepText } from "./activityText";
import { api, q } from "./api";
import { AgentSignIn } from "./AgentSignIn";
import { Progress } from "./controls";
import { T } from "./i18n";
import { installFailure, type InstallFailure } from "./installText";
import { Since } from "./Marks";
import { nodeComesAlong, type Trouble } from "./nodeText";
import { get, nodesQuery, readNow } from "./query";
import { cliOf, signedOutText } from "./signIn";
import type { MachineNode, Tool } from "./types";
import { Icon, useAct } from "./ui";
import { trouble as troubleOf } from "./workbuddy";

/** Those BrainSwat can install and update itself. */
export const MANAGED = ["claude_code", "codex", "agy", "dsh", "codebuddy"];

/** Those that can plan; any other agent only works on tasks. */
export const PLANNERS = ["claude_code", "codex", "agy", "dsh"];

/** What comes from npm, where the name does not say it, and how much room it takes. */
const CONTENTS: Record<string, { mb: number; what: [string, string] }> = {
  dsh: { mb: 840, what: ["DeepSeek 官方的命令行，从 npm 安装。", "DeepSeek's own command line, from npm."] },
  codebuddy: { mb: 420, what: ["腾讯的 CodeBuddy Code，也就是 WorkBuddy 的命令行，从 npm 安装。", "CodeBuddy Code by Tencent, the command line of WorkBuddy, from npm."] },
};
export const sizeText = (cli: string): string => (CONTENTS[cli] ? `${CONTENTS[cli]!.mb} MB` : "");

export interface Install {
  /** The button works; `waits`: it would, once this computer is done with another one. */ can: boolean; waits: boolean;
  /** What the button does: what is run, and what comes with it. */ about: string;
  going: Activity | null; /** What is being done now, in words. */ word: string;
  /** It has ended well and the computer has not said yet that the program is there. */ checking: boolean;
  /** Just now, for a minute. */ updated: boolean;
  failed: InstallFailure | null; busy: boolean; start: () => void;
  /** What keeps this computer from running it. */ trouble: Trouble | null;
}

/** One agent of a computer, installed or updated: what is there, the button and what became of it. */
export function useInstall(node: MachineNode, tool: Tool, refresh: () => Promise<void>): Install {
  const { busy, act } = useAct();
  const cli = cliOf(tool.executor_type, tool.binary), key = `install:${node.node_id}:${cli}`;
  const [last] = useActivities({ key });
  const others = useActivities({ node_id: node.node_id, state: "running" }).some((a) => a.key !== key && (a.kind === "install" || a.kind === "update"));
  const update = tool.available;
  const command = (update ? tool.update_command : tool.install_command) ?? "";
  const trouble = tool.available ? null : troubleOf(tool.detail, node.is_embedded);
  const going = last?.state === "running" ? last : null;
  const checking = last?.state === "done" && !tool.available;
  // The list of programs knows better than an installation that failed: it may have been installed by hand since.
  const lost = last?.state === "failed" && (last.kind === "update" || !tool.available) ? last : null;

  const was = useRef(false);
  useEffect(() => { if (was.current && !going) void refresh(); was.current = going !== null; }, [going !== null]);
  useQuery({ ...nodesQuery, enabled: checking, refetchInterval: 1000, notifyOnChangeProps: [] });

  const { data } = useQuery({
    queryKey: ["installer", lost?.id], enabled: lost !== null, staleTime: Infinity,
    queryFn: get<{ result: { summary?: string; output_log?: string } | null }>(`/api/live/diagnostics/${q(lost?.id.replace("diag:", "") ?? "")}`),
  });
  const failed = (): InstallFailure | null => {
    if (!lost) return null;
    const summary = data?.result?.summary ?? lost.error?.message ?? "", why = troubleOf(summary, node.is_embedded);
    const told = why ? { text: why.text, said: "" } : installFailure(summary, data?.result?.output_log ?? "", command, lost.kind === "update");
    return { ...told, said: told.said || (/^[a-z_]+: exit \d+$/.test(summary) ? "" : summary) };
  };

  const supported = (update ? tool.update_supported : tool.install_supported) !== false;
  const waits = others && !going && !node.worker_capabilities?.includes("worker.parallel_install");
  return {
    can: MANAGED.includes(cli) && !node.tailnet && node.node_status === "ONLINE" && supported && command !== "" && !(trouble && !trouble.install),
    waits, busy, trouble, going, checking, failed: failed(), updated: last?.state === "done" && last.kind === "update",
    about: [
      !update && CONTENTS[cli] && T(...CONTENTS[cli]!.what), !update && nodeComesAlong(tool.detail, node.is_embedded),
      T(`在${node.is_embedded ? "这台电脑" : ` ${node.node_id} `}上执行：${command}`, `Runs on ${node.is_embedded ? "this computer" : node.node_id}: ${command}`),
    ].filter(Boolean).join("\n"),
    word: going ? stepText(going.step) || (going.kind === "update" ? T("正在更新", "Updating") : T("正在安装", "Installing")) : "",
    start: () => void act(async () => {
      await api(`/api/live/nodes/${q(node.node_id)}/cli/${q(cli)}/${update ? "update" : "install"}`, "POST");
      await readNow(activitiesQuery.queryKey);
    }),
  };
}

/** What it is doing: the step, how far it is or how long it has taken. The bar belongs below. */
export const Going = ({ of, name }: { of: Activity; name: string }) => (of.percent === null ? <Since at={of.started_at} label={name} /> : <span>{Math.floor(of.percent)}%</span>);

/** Why it did not work, trying it again, and what the installer printed. */
export function WhyNot({ install }: { install: Install }) {
  const failed = install.failed;
  if (!failed || install.going) return null;
  return <div className="whynot"><p role="alert">{failed.text}{failed.link && <> <a href={failed.link} target="_blank" rel="noreferrer">{T("下载 Node.js", "Get Node.js")}</a></>}</p>
    {install.can && <button type="button" className="s" disabled={install.busy || install.waits} onClick={install.start}>{T("再试一次", "Try again")}</button>}
    {failed.said && <details><summary>{T("安装程序说了什么", "What the installer said")}</summary><pre>{failed.said}</pre></details>}</div>;
}

/** One coding agent of a computer: its version, what it needs, and installing or updating it. */
export function ToolLine({ node, tool, refresh, update: offered = true }: { node: MachineNode; tool: Tool; refresh: () => Promise<void>; update?: boolean }) {
  const install = useInstall(node, tool, refresh);
  const { going, trouble } = install;
  const cli = cliOf(tool.executor_type, tool.binary);
  const out = tool.available && tool.login_state === "logged_out";
  const state = going ? <>{install.word} · <Going of={going} name={tool.name} /></> : install.checking ? T("装好了，正在检查", "Installed; checking") : trouble?.text
    || (tool.available ? [tool.version?.match(/\d+(\.\d+)+/)?.[0], out && signedOutText()].filter(Boolean).join(" · ") : [T("没有安装", "Not installed"), sizeText(cli)].filter(Boolean).join(" · "));
  const label = <>{tool.name.replace(/ (CLI( \/ SDK)?|\(ACP\))$/, "")}<small>{state}</small></>;
  const what = tool.available ? T("更新", "Update") : T("安装", "Install");
  const button = install.can && (offered || !tool.available) && !going && !install.checking && !install.failed && <button type="button" className="sym" disabled={install.busy || install.waits} onClick={install.start}
    title={install.waits ? T("等另一个装完", "Waits for another installation") : `${what}\n${install.about}`} aria-label={`${what} ${tool.name}`}><Icon name={tool.available ? "renew" : "get"} /></button>;
  const below = <>{going && <Progress bare label={tool.name} percent={going.percent} />}<WhyNot install={install} /></>;
  if (out) return <><AgentSignIn cli={cli} node={node} refresh={refresh} inList={{ label, more: button }} />{below}</>;
  return <><div className="t tool"><div>{label}</div>{button}
    {trouble?.link && <a href={trouble.link} target="_blank" rel="noreferrer">{T("下载 Node.js", "Get Node.js")}</a>}
    {!install.can && !trouble && !tool.available && MANAGED.includes(cli) && tool.docs_url && <a href={tool.docs_url} target="_blank" rel="noreferrer">{T("怎么安装", "How to install")}</a>}</div>{below}</>;
}

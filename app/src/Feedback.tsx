import { useState } from "react";
import { recentErrors } from "./api";
import { T } from "./i18n";
import { issueUrl } from "./issue";
import { useQuery } from "@tanstack/react-query";
import type { Workspace } from "./workspace";
import { Dialog, Icon, useCopy } from "./ui";
import { aboutQuery } from "./query";

/** A second way to reach us beside GitHub, such as a chat group, stands here: a name and an address. None yet. */
const ALSO = null as { name: string; href: string } | null;

/** Say what went wrong in one box. Nothing is sent from here: the person submits the form on GitHub, or copies the text. */
export function Feedback({ ws, onClose }: { ws: Workspace | null; onClose: () => void }) {
  const { data } = useQuery(aboutQuery);
  const copy = useCopy();
  const [note, setNote] = useState("");
  const [facts, setFacts] = useState<string | null>(null); // edited by hand, or as found
  const version = data ? (data.build ? `${data.version} (${data.build.slice(0, 8)})` : data.version) : "";
  const found = [ // what matters most comes first: the end is cut when it gets too long
    `BrainSwat ${version} · ${data?.system ?? ""}`,
    ...(recentErrors.length ? [T("最近的错误：", "Recent errors:"), ...recentErrors.map((e) => `- ${e}`)] : []),
    ...(ws?.nodes ?? []).flatMap((n) => [
      T(`${n.is_embedded ? "这台电脑" : "另一台电脑"}：${n.node_status === "ONLINE" ? "在线" : "离线"}`, `${n.is_embedded ? "This computer" : "Another computer"}: ${n.node_status.toLowerCase()}`),
      ...n.discovered_tools.filter((t) => t.executor_type !== "mock").map((t) => `- ${t.name} ${t.available ? t.version ?? "" : T("没有找到", "not found")}${t.login_state === "logged_out" ? T("，未登录", ", signed out") : ""}`),
    ]),
    navigator.userAgent.replace(/^Mozilla\/5\.0 /, ""),
  ].join("\n");
  const shown = facts ?? found, words = note.trim(), all = `${words}\n\n${shown}`;
  const open = async () => {
    const { url, whole } = issueUrl(data!.new_issue_url, { words, facts: shown, version, system: data!.system });
    if (!whole) await copy(all, T("放不进链接的部分已经复制：在 GitHub 的页面里粘贴", "Not all of it fits into the link. The whole text is copied: paste it on GitHub's page"));
    window.open(url, "_blank", "noreferrer");
  };
  return <Dialog title={T("反馈问题", "Report a problem")} onClose={onClose}>
    <form onSubmit={(e) => { e.preventDefault(); void open(); }}>
      <textarea rows={4} autoFocus value={note} onChange={(e) => setNote(e.target.value)} aria-label={T("哪里不对", "What went wrong")} placeholder={T("哪里不对，或者哪里难用？一句话也行。", "What went wrong, or what was hard? One line is fine.")} />
      <details><summary>{T("会附上的信息，可以改", "What is added, which you can edit")}</summary><textarea className="mono" rows={9} value={shown} onChange={(e) => setFacts(e.target.value)} aria-label={T("会附上的信息", "What is added")} /></details>
      <div className="acts"><button className="pri" disabled={!words || !data}>{T("去 GitHub 提交", "Open on GitHub")}</button>
        <button type="button" disabled={!words} onClick={() => void copy(all)}><Icon name="copy" />{T("复制", "Copy")}</button>
        {ALSO && <a className="btn" href={ALSO.href} target="_blank" rel="noreferrer">{ALSO.name}</a>}</div>
      <p className="h">{T("GitHub 会打开一张填好的表，在那里点提交才会发出去。提交的内容是公开的，谁都能看到。要有 GitHub 账号。", "GitHub opens with the form filled in. Nothing is sent until you submit it there, and what you submit is public: anyone can read it. You need a GitHub account.")}</p>
      <p className="h">{T("说不清时，再附上一个文件会很有帮助：", "When it is hard to describe, a file helps a lot: ")}<a href="/api/live/diagnostics" download>{T("下载诊断文件", "Download diagnostics")}</a>{T("，拖到 GitHub 的表里。里面没有代码和口令。", " and drop it into the form on GitHub. It holds no code and no tokens.")}</p>
    </form></Dialog>;
}

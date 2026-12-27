// The accounts and services BrainSwat is connected to, a card for each. The page they stand on is Connections.tsx.
import { queryOptions, useQuery } from "@tanstack/react-query";
import { Bell, Copy, GitBranch, Globe, KeyRound, Lock, Plus, Send, Trash2 } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, q } from "./api";
import { T, clock } from "./i18n";
import { get, readNow, useRead } from "./query";
import { Dialog, useAct, useCopy, useSay } from "./ui";
import { Tip, sure } from "./controls";
import { Icon } from "./icons";
import { LinkCard, OnOff, Offers } from "./LinkCard";
import { QrCode } from "./QrCode";

/* ---------------- GitHub ---------------- */

export interface GitHubStatus {
  state: "not_connected" | "pending" | "connected" | "reconnect_needed" | "expired" | "denied" | "error"; enabled: boolean;
  login: string | null; user_code: string | null; verification_uri: string | null; retrying: boolean;
  install_url: string | null; revoke_url: string | null; reason: string | null; message: string | null;
}
interface Repo { full_name: string; private: boolean; can_push: boolean; clone_url: string; default_branch: string }
/** The repositories the login reaches. */
export interface Repos { installations: { account: string; repositories: Repo[]; truncated: boolean; total_count: number }[]; truncated: boolean }

const WHY: Record<string, [string, string]> = {
  expired: ["验证码过期了，请重新开始。", "The code expired. Start again."], denied: ["你在 GitHub 上取消了授权。", "The request was cancelled on GitHub."],
  network: ["连不上 GitHub。", "GitHub could not be reached."], refresh_expired: ["保存的 GitHub 登录已经过期。", "The saved GitHub login has expired."],
  refresh_rejected: ["GitHub 不再接受保存的登录。", "GitHub no longer accepts the saved login."],
  user_lookup_failed: ["授权成功，但读不到账号名，没有保存。请重新开始。", "Approved, but the account name could not be read, so nothing was saved. Start again."],
};
const web = (url: string | null) => (url && /^https?:\/\//.test(url) ? url : undefined);

export function useGitHub() {
  const { data, error, read } = useRead<GitHubStatus>("/api/live/github/status", (now) => now?.state === "pending" && 2000);
  return { status: data, error, read };
}

const reposQuery = queryOptions({ queryKey: ["github-repos"], queryFn: get<Repos>("/api/live/github/repositories"), staleTime: 60_000 });
/** A few of the repositories it reaches, and the way to GitHub's page where they are chosen. */
function Reaches({ url }: { url: string | undefined }) {
  const all = useQuery(reposQuery).data?.installations.flatMap((i) => i.repositories) ?? [];
  if (!url && !all.length) return null;
  const inside = <>{all.slice(0, 3).map((repo) => <span key={repo.full_name} title={repo.full_name}>{repo.private && <Lock size={12} role="img" aria-label={T("私有", "Private")} />}{repo.full_name.replace(/^.*\//, "")}</span>)}
    {all.length > 3 && <span>+{all.length - 3}</span>}{url && <em><Plus size={12} />{T("选仓库", "Choose repositories")}</em>}</>;
  return url ? <a className="repos" href={url} target="_blank" rel="noreferrer">{inside}</a> : <div className="repos">{inside}</div>;
}

/** What is said and done about the login, also halfway through something else that needs it. */
export function GitHub({ status, error, read }: ReturnType<typeof useGitHub>) {
  const { busy, act } = useAct();
  const copy = useCopy();
  const go = (path: string, body?: unknown) => void act(async () => { await api(path, "POST", body).finally(read); });
  if (error) return <p className="err">{error}</p>;
  if (!status) return <p className="h">{T("正在读取…", "Loading…")}</p>;
  if (!status.enabled) return <><p className="h">{T("GitHub 连接已停用。", "The GitHub connection is switched off.")}</p>
    <button type="button" className="wide" disabled={busy} onClick={() => go("/api/live/integrations/github/enabled", { enabled: true })}>{T("启用", "Switch on")}</button></>;
  if (status.state === "pending") {
    const code = status.user_code ?? "", url = web(status.verification_uri);
    return <><p>{T("在 GitHub 的页面输入这个验证码，然后同意授权：", "Enter this code on GitHub's page, then approve:")}</p>
      <button type="button" className="digits" aria-label={T(`复制验证码 ${code}`, `Copy the code ${code}`)} title={T("点一下复制", "Click to copy")} onClick={() => void copy(code)}>{code.split("").map((ch, i) => (ch === "-" ? <i key={i} /> : <b key={i}>{ch}</b>))}<Copy size={14} /></button>
      {url && <div className="addr"><Globe size={14} aria-hidden="true" /><code>{url.replace(/^https?:\/\//, "")}</code><Tip text={T("复制网址", "Copy the address")}><button type="button" className="ghost only" aria-label={T("复制网址", "Copy the address")} onClick={() => void copy(url)}><Copy size={14} /></button></Tip></div>}
      <p className="h" role="status">{status.retrying ? T("刚才没连上 GitHub，正在重试", "GitHub did not answer, trying again") : T("等你在 GitHub 上同意", "Waiting for you to approve on GitHub")}</p>
      <div className="acts">{url && <a className="btn pri" href={url} target="_blank" rel="noreferrer" onClick={() => void copy(code)}>{T("复制并打开", "Copy and open")}</a>}
        <button type="button" className="ghost" disabled={busy} onClick={() => go("/api/live/github/login/cancel")}>{T("取消", "Cancel")}</button></div></>;
  }
  if (status.state === "connected") return <><div className="person"><span className="face" aria-hidden="true">{(status.login ?? "?").slice(0, 1).toUpperCase()}</span><b>{status.login}</b></div><Reaches url={web(status.install_url)} /></>;
  const why = status.reason && status.reason !== "not_connected" ? T(...(WHY[status.reason] ?? [status.message ?? status.reason, status.message ?? status.reason])) : "";
  return <>
    {why ? <p className="err">{why}</p> : <Offers><><Lock size={14} />{T("私有仓库", "Private repositories")}</><><Icon name="merge" size={14} />{T("直接开 PR", "Pull requests")}</>{T("只看得到你选的仓库", "Only the ones you choose")}</Offers>}
    <button type="button" className="pri wide" disabled={busy} onClick={() => go("/api/live/github/login")}>{status.state === "not_connected" ? T("连接 GitHub", "Connect GitHub") : T("重新连接", "Connect again")}</button></>;
}

export function GitHubCard(github: ReturnType<typeof useGitHub>) {
  const { status, read } = github, { act } = useAct();
  const on = Boolean(status?.enabled && status.state === "connected"), revoke = web(status?.revoke_url ?? null);
  const cut = async () => {
    if (await sure({ title: T("断开 GitHub？", "Disconnect GitHub?"), text: T("这台电脑上保存的登录会被删除。", "The login saved on this computer is deleted."), act: T("断开", "Disconnect"), danger: true }))
      void act(async () => { await api("/api/live/github/disconnect", "POST").finally(read); });
  };
  return <LinkCard mark={<Cat />} name="GitHub" on={on} busy={status?.enabled && status.state === "pending" && T("等你在 GitHub 上同意", "Waiting for you to approve on GitHub")}
    more={[on && revoke !== undefined && { id: "revoke", label: T("到 GitHub 撤销授权", "Revoke the authorisation on GitHub"), icon: <Icon name="window" />, href: revoke }, on && { id: "off", label: T("断开", "Disconnect"), icon: <Icon name="close" />, danger: true, onPick: () => void cut() }]}>
    <GitHub {...github} /></LinkCard>;
}
const Cat = () => <svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" stroke="none" d="M8 0c4.42 0 8 3.58 8 8a8.013 8.013 0 0 1-5.45 7.59c-.4.08-.55-.17-.55-.38 0-.27.01-1.13.01-2.2 0-.75-.25-1.23-.54-1.48 1.78-.2 3.65-.88 3.65-3.95 0-.88-.31-1.59-.82-2.15.08-.2.36-1.02-.08-2.12 0 0-.67-.22-2.2.82-.64-.18-1.32-.27-2-.27-.68 0-1.36.09-2 .27-1.53-1.03-2.2-.82-2.2-.82-.44 1.1-.16 1.92-.08 2.12-.51.56-.82 1.28-.82 2.15 0 3.06 1.86 3.75 3.64 3.95-.23.2-.44.55-.51 1.07-.46.21-1.61.55-2.33-.66-.15-.24-.6-.83-1.23-.82-.67.01-.27.38.01.53.34.19.73.9.82 1.13.16.45.68 1.31 2.69.94 0 .67.01 1.3.01 1.49 0 .21-.15.45-.55.38A7.995 7.995 0 0 1 0 8c0-4.42 3.58-8 8-8Z" /></svg>;

/* ---------------- access tokens ---------------- */

/** Asks for the token of one git host. It is sent once and never shown again. */
export function TokenForm({ url, onSaved, children }: { url?: string; onSaved: () => void; /** Beside its button. */ children?: ReactNode }) {
  const [host, setHost] = useState("");
  const [user, setUser] = useState("");
  const [token, setToken] = useState("");
  const { busy, act } = useAct();
  return <div className="inline"><div className="fields">
    {!url && <input type="text" value={host} onChange={(e) => setHost(e.target.value)} placeholder="gitlab.example.com" aria-label={T("网站", "Host")} />}
    <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} placeholder={T("访问令牌", "Access token")} aria-label={T("访问令牌", "Access token")} />
    <input type="text" autoComplete="off" value={user} onChange={(e) => setUser(e.target.value)} placeholder={T("用户名（多数网站不用填）", "User name (most hosts need none)")} aria-label={T("用户名", "User name")} /></div>
    <p className="h">{T("只保存在运行 BrainSwat 的电脑上，之后不再显示。", "Kept only on the computer that runs BrainSwat and never shown again.")}</p>
    <div className="acts"><button type="button" disabled={busy || !token.trim() || (!url && !host.trim())} onClick={() => void act(async () => {
      await api("/api/live/git-credentials", "PUT", { ...(url ? { url } : { host: host.trim() }), token: token.trim(), ...(user.trim() ? { username: user.trim() } : {}) });
      setToken(""); setHost(""); setUser("");
      onSaved();
    })}>{T("保存令牌", "Save the token")}</button>{children}</div></div>;
}

export function TokensCard() {
  const { data, error, read } = useRead<{ hosts: { host: string; updated_at?: string }[] }>("/api/live/git-credentials");
  const [adding, setAdding] = useState(false);
  const { busy, act } = useAct();
  const drop = async (host: string) => {
    if (await sure({ title: T(`删除 ${host} 的令牌？`, `Delete the token for ${host}?`), act: T("删除", "Delete"), danger: true })) void act(async () => { await api(`/api/live/git-credentials/${q(host)}`, "DELETE"); await read(); });
  };
  const hosts = data?.hosts ?? [];
  return <LinkCard mark={<GitBranch size={20} />} name={T("其他 Git 网站", "Other Git hosts")} on={hosts.length > 0}>
    {error && <p className="err">{error}</p>}
    {hosts.map(({ host }) => <div className="host" key={host}><KeyRound size={14} aria-hidden="true" /><span>{host}</span><button type="button" className="ghost only" disabled={busy} aria-label={T(`删除 ${host} 的令牌`, `Delete the token for ${host}`)} onClick={() => void drop(host)}><Trash2 size={14} /></button></div>)}
    {!hosts.length && !adding && <Offers><>GitLab</><>Gitea</>{T("私有仓库", "Private repositories")}</Offers>}
    {adding ? <TokenForm onSaved={() => { setAdding(false); void read(); }}><button type="button" className="ghost" onClick={() => setAdding(false)}>{T("取消", "Cancel")}</button></TokenForm>
      : <button type="button" className="wide" onClick={() => setAdding(true)}><Plus size={14} />{T("添加令牌", "Add a token")}</button>}
  </LinkCard>;
}

/* ---------------- phone ---------------- */

/** The older way, for a server that has an address of its own: a sign-in like that on the computer. */
export function PhoneLogin() {
  const [code, setCode] = useState<{ code_id: string; url: string; expires_at: number; base_is_loopback: boolean } | null>(null);
  const [state, setState] = useState<"idle" | "waiting" | "used" | "expired">("idle");
  const { busy, act } = useAct();
  const status = useRead<{ status: string }>(state === "waiting" && code ? `/api/live/mobile-login/${q(code.code_id)}` : null, () => 2000).data?.status;
  useEffect(() => { if (status && status !== "pending") setState(status === "used" ? "used" : "expired"); }, [status]);
  const make = () => void act(async () => {
    const made = await api<{ code_id: string; url: string; expires_at: number; base_is_loopback: boolean }>("/api/live/mobile-login", "POST");
    setCode({ ...made, url: made.url.replace("/?login_code=", "/app/?login_code=") });
    setState("waiting");
  });
  if (state === "waiting" && code?.base_is_loopback) return <p className="h">{T("这个页面是用只在这台电脑上有效的地址打开的。换成手机能连到的地址打开它，再显示二维码。", "This page was opened at an address that works on this computer only. Open it at one your phone can reach, then show the QR code.")}</p>;
  if (state === "waiting") return <>
    <QrCode text={code!.url} label={T("登录二维码", "Sign-in QR code")} />
    <p className="h">{T(`用手机相机扫。只能用一次，${clock(new Date(code!.expires_at * 1000).toISOString())} 前有效。`, `Scan it with your phone's camera. It works once, until ${clock(new Date(code!.expires_at * 1000).toISOString())}.`)}</p></>;
  return <>
    {state === "used" && <div className="st ok"><i /><span>{T("手机已登录。", "The phone is signed in.")}</span></div>}
    {state === "expired" && <p className="h">{T("二维码过期了。", "The code has expired.")}</p>}
    {state === "idle" && <p className="h">{T("手机打开这个页面现在的地址，和在电脑上一样什么都能做。", "The phone opens this page at its present address and can do everything the computer can.")}</p>}
    <div className="acts"><button disabled={busy} onClick={make}>{state === "idle" ? T("显示二维码", "Show the QR code") : T("再生成一个", "Make another")}</button></div></>;
}

export interface Integration {
  id: string; enabled: boolean;
  status: { state: string; provider?: string; message?: string | null; reason?: string | null;
    install?: { step?: string; percent?: number | null; bytes?: number | null; own_copy?: boolean; version?: string; chinese_font?: boolean; download_bytes?: number | null; takes_mb?: number | null } };
}
const integrationsQuery = queryOptions({
  queryKey: ["integrations"], queryFn: get<{ integrations: Integration[] }>("/api/live/integrations"),
  refetchInterval: ({ state: { data } }) => (data?.integrations.some((i) => i.id === "libreoffice" && i.status.state === "connecting") ? 1000 : false),
});
export function useIntegrations() {
  const { data, error } = useQuery(integrationsQuery);
  return { data, error: error?.message, read: () => readNow(integrationsQuery.queryKey) };
}

/** `sign`: what stands for it where there is no room for its name. */
const APPS: Record<string, { name: [string, string]; sign: [string, string]; hint: [string, string]; secret?: boolean }> = {
  feishu: { sign: ["飞", "F"], name: ["飞书", "Feishu / Lark"], secret: true, hint: ["群设置 → 群机器人 → 自定义机器人，复制 Webhook 地址。要填关键词时填 BrainSwat。", "Group settings → Bots → Custom bot, then copy the webhook address. If it asks for a keyword, use BrainSwat."] },
  dingtalk: { sign: ["钉", "D"], name: ["钉钉", "DingTalk"], secret: true, hint: ["群设置 → 机器人 → 自定义，复制 Webhook 地址。要填关键词时填 BrainSwat。", "Group settings → Bots → Custom, then copy the webhook address. If it asks for a keyword, use BrainSwat."] },
  wecom: { sign: ["企", "W"], name: ["企业微信", "WeCom"], hint: ["群聊 → 添加群机器人，复制 Webhook 地址。", "Group chat → Add group bot, then copy the webhook address."] },
  telegram: { sign: ["T", "T"], name: ["Telegram", "Telegram"], hint: ["填 https://api.telegram.org/bot<令牌>/sendMessage?chat_id=<聊天 ID>", "Enter https://api.telegram.org/bot<token>/sendMessage?chat_id=<chat ID>"] },
  generic_json: { sign: ["{ }", "{ }"], name: ["自己的服务", "Your own service"], hint: ["会收到 POST 请求，内容是 title、text、lines、url。", "It receives a POST with title, text, lines and url."] },
};

export function PhoneNotifyCard() {
  const { data, error, read } = useIntegrations();
  const [app, setApp] = useState<string | null>(null);
  const { busy, act } = useAct();
  const say = useSay();
  const item = data?.integrations.find((i) => i.id === "phone_notify"), there = item && ["connected", "error"].includes(item.status.state);
  const send = (action: string, body: unknown = {}) => act(async () => { await api(`/api/live/integrations/phone_notify/${action}`, "POST", body).finally(read); if (action !== "remove") say(T("测试消息已发出，去手机上看一眼", "Test message sent. Check your phone")); return true as const; });
  const enable = (enabled: boolean) => void act(async () => { await api("/api/live/integrations/phone_notify/enabled", "POST", { enabled }); await read(); });
  const remove = async () => { if (await sure({ title: T("移除这个地址？", "Remove this address?"), text: T("之后不再发通知。", "No more messages will be sent."), act: T("移除", "Remove"), danger: true })) void send("remove"); };
  const to = APPS[item?.status.provider ?? ""], kind = app === null ? undefined : APPS[app];
  return <LinkCard mark={<Bell size={20} />} name={T("手机通知", "Phone messages")} on={Boolean(there && item.enabled)} state={there && <OnOff label={T("发到手机", "Send to the phone")} on={item.enabled} busy={busy} onPick={enable} />}
    more={[there && { id: "off", label: T("移除", "Remove"), icon: <Icon name="close" />, danger: true, onPick: () => void remove() }]}>
    {error ? <p className="err">{error}</p> : !item ? <p className="h">{T("正在读取…", "Loading…")}</p> : there ? <>
      <div className="tells"><div className={`bubble ${item.enabled ? "" : "mute"}`}><span className="app" aria-hidden="true">{to ? T(...to.sign) : "·"}</span><div><b>{to ? T(...to.name) : T("手机", "The phone")}</b><p>{T("有事等你、一批任务做完、规划者停下时发一条", "When something waits for you, a batch ends or the orchestrator stops")}</p></div></div>
        <button type="button" className="wide" disabled={busy} onClick={() => void send("test")}><Send size={14} />{T("发一条测试", "Send a test")}</button></div>
      {item.status.state === "error" && <p className="err">{T("上一条没有发出去：", "The last message was not delivered: ")}{item.status.message ?? item.status.reason}</p>}</> : <>
      <p className="h">{T("有事等你、一批任务做完、规划者停下时发一条。只写项目名和任务标题，不含代码。", "When something waits for you, a batch ends or the orchestrator stops. It names projects and tasks and holds no code.")}</p>
      <div className="apps" role="group" aria-label={T("发到哪里", "Send to")}>{Object.entries(APPS).map(([id, a]) => <button type="button" key={id} aria-pressed={app === id} onClick={() => setApp(app === id ? null : id)}><span className="app" aria-hidden="true">{T(...a.sign)}</span><small>{T(...a.name)}</small></button>)}</div>
      {kind && <form key={app} className="under" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget);
        if (!/^https?:\/\/\S+$/.test(String(f.get("url")).trim())) { say(T("地址不对，要填对方给你的完整地址", "That is not an address. Enter the full one the service gave you")); return; }
        void send("save", { provider: app, url: f.get("url"), secret: f.get("secret") ?? "" }).then((done) => { if (done) setApp(null); }); }}>
        <p className="h">{T(...kind.hint)}</p>
        <input name="url" type="password" autoComplete="off" autoFocus required placeholder={T("机器人地址", "Bot address")} aria-label={T("机器人地址", "Bot address")} />
        {kind.secret && <input name="secret" type="password" autoComplete="off" placeholder={T("签名密钥（开了签名校验才填）", "Signing secret (only if the bot checks signatures)")} aria-label={T("签名密钥", "Signing secret")} />}
        <button className="pri wide" disabled={busy}>{T("发一条测试并保存", "Send a test and save")}</button></form>}</>}
  </LinkCard>;
}

/* ---------------- Office files ---------------- */

const STEPS: Record<string, [string, string]> = {
  download: ["正在下载", "Downloading"], unpack: ["正在解包", "Unpacking"], libraries: ["正在准备系统库", "Getting system libraries"], check: ["正在试转换", "Converting a test document"],
};

export function Office({ onReady }: { onReady?: () => void }) {
  const { data, error, read } = useIntegrations();
  const { busy, act } = useAct();
  const item = data?.integrations.find((i) => i.id === "libreoffice");
  const state = item?.status.state;
  const install = item?.status.install ?? {};
  const was = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (state === "connected" && was.current && was.current !== "connected") onReady?.();
    was.current = state;
  }, [state]);
  const run = (action: string) => void act(async () => {
    if (action === "install" && item?.enabled === false) await api("/api/live/integrations/libreoffice/enabled", "POST", { enabled: true });
    await api(`/api/live/integrations/libreoffice/${action}`, "POST").finally(read);
  });
  if (error) return <p className="err">{error}</p>;
  if (!item) return <p className="h">{T("正在读取…", "Loading…")}</p>;
  const mb = install.download_bytes ? Math.round(install.download_bytes / 1048576) : 0;
  if (state === "connecting") return <><div className="st run"><i /><span>{T(...(STEPS[install.step ?? ""] ?? STEPS.check!))}{install.step === "download" && install.percent != null ? ` ${install.percent}%${T("，", ", ")}${Math.round((install.bytes ?? 0) / 1048576)} / ${mb} MB` : ""}</span></div>
    <div className="acts"><button disabled={busy} onClick={() => run("cancel")}>{T("取消", "Cancel")}</button></div></>;
  if (state === "connected" && item.enabled) return <><div className="st ok"><i /><span>{install.own_copy ? T(`LibreOffice ${install.version ?? ""} 已装好`, `LibreOffice ${install.version ?? ""} is installed`) : T("正在用这台电脑上的 LibreOffice", "Using the LibreOffice on this computer")}</span></div>
    {install.chinese_font === false && <p className="h">{T("这台电脑没有中文字体，文档里的中文会显示成方块。", "This computer has no Chinese font, so Chinese text shows as boxes.")}</p>}
    <div className="acts"><button disabled={busy} onClick={async () => { if (await sure({ title: T("不再预览 Office 文件？", "Stop previewing Office files?"), text: install.own_copy ? T("BrainSwat 装的 LibreOffice 会被删除。", "The LibreOffice that BrainSwat installed is deleted.") : T("你自己装的 LibreOffice 不会动。", "The LibreOffice you installed yourself stays as it is."), act: T("移除", "Remove"), danger: install.own_copy })) run("remove"); }}>{T("移除", "Remove")}</button></div></>;
  return <>{item.status.reason && <p className="err">{(item.status.message ?? item.status.reason).split(/(https:\S+)/).map((part, i) => (i % 2 ? <a key={part} href={part} target="_blank" rel="noreferrer">{part}</a> : part))}</p>}
    <p className="h">{T("在 BrainSwat 里直接看 Word、Excel、PowerPoint 文件。文件只在运行 BrainSwat 的电脑上转换，不会上传。", "Look at Word, Excel and PowerPoint files in BrainSwat. They are converted on the computer that runs BrainSwat and never uploaded.")}{mb > 0 && T(`需要下载 ${mb} MB，装好约占 ${install.takes_mb} MB。`, ` Downloads ${mb} MB; takes about ${install.takes_mb} MB once installed.`)}</p>
    <div className="acts"><button disabled={busy} onClick={() => run("install")}>{mb ? T("下载并安装 LibreOffice", "Download and install LibreOffice") : T("使用已装好的 LibreOffice", "Use the installed LibreOffice")}</button></div></>;
}

/** Halfway through something else that needs an account: what was begun goes on where it was once this is closed. */
export function GitAccounts({ onClose }: { onClose: () => void }) {
  return <Dialog title={T("连接账号", "Connect an account")} onClose={onClose}><div className="lks"><GitHubCard {...useGitHub()} /><TokensCard /></div></Dialog>;
}

// The workbench on a phone over Tailscale (F88): adding and removing phones, under Connections on the computer; and what a
// removed phone shows.
import { Check, Smartphone } from "lucide-react";
import { useEffect, useState } from "react";
import { api, q } from "./api";
import { PhoneLogin } from "./Connect";
import { sure } from "./controls";
import { LinkCard, OnOff } from "./LinkCard";
import { Logo } from "./Side";
import { T, clock } from "./i18n";
import { phonesText, removeQuestion } from "./phoneText";
import { Dots, type useTailnet } from "./Tailnet";
import { useRead } from "./query";
import { useAct } from "./ui";
import { QrCode } from "./QrCode";

interface Code { code_id: string; url: string; expires_at: number }

/** What can be done on it. */
const Can = ({ on }: { on: boolean }) => <ul className="can">{[T("看进展", "Follow the work"), T("发消息", "Send messages"), T("批准和交付", "Approve and deliver")].map((what) => <li key={what}>{on && <Check size={14} aria-hidden="true" />}{what}</li>)}</ul>;

/** The code to scan, until a phone has used it or five minutes are over. */
function AddPhone({ onDone, account, first }: { onDone: () => void; account: string; first: boolean }) {
  const [code, setCode] = useState<Code | null>(null);
  const [state, setState] = useState<"idle" | "waiting" | "used" | "over">("idle");
  const { busy, act } = useAct();
  const status = useRead<{ status: string }>(state === "waiting" && code ? `/api/live/tailnet/phones/code/${q(code.code_id)}` : null, () => 2000).data?.status;
  useEffect(() => { if (status && status !== "pending") { setState(status === "used" ? "used" : "over"); onDone(); } }, [status]);
  const make = () => void act(async () => { setCode(await api<Code>("/api/live/tailnet/phones/code", "POST")); setState("waiting"); });
  const waits = state === "waiting" && code;
  return <><div className="qrside">{waits ? <QrCode text={code.url} label={T("添加手机的二维码", "Code to add a phone")} /> : <span className="noqr"><Smartphone size={28} strokeWidth={1.4} aria-hidden="true" /></span>}<Can on /></div>
    {waits && <p className="h">{T(`用手机相机扫。只能用一次，${clock(new Date(code.expires_at * 1000).toISOString())} 前有效。别让别人扫。`, `Scan it with your phone's camera. It works once, until ${clock(new Date(code.expires_at * 1000).toISOString())}. Let nobody else scan it.`)}</p>}
    <p className="h">{T("手机上要先装 Tailscale（App Store 或 Google Play），", "Tailscale has to be on the phone first (App Store or Google Play), ")}{account ? T(`登录 ${account}。`, `signed in as ${account}.`) : T("登录和这台电脑一样的账号。", "signed in with the account of this computer.")}</p>
    {state === "used" && <div className="st ok" role="status"><i /><span>{T("手机已添加", "The phone was added")}</span></div>}
    {state === "over" && <p className="h" role="status">{T("二维码过期了。", "The code has expired.")}</p>}
    {!waits && <button type="button" className={first ? "pri wide" : "wide"} disabled={busy} onClick={make}>{state === "over" ? T("再生成一个", "Make another") : T("添加手机", "Add a phone")}</button>}</>;
}

export function PhonesCard({ net: { doc, error, send, read } }: { net: ReturnType<typeof useTailnet> }) {
  const { busy, act } = useAct();
  const card = { mark: <Smartphone size={20} />, name: T("用手机打开", "Open on your phone") };
  if (!doc) return <LinkCard {...card} on={false}>{error ? <p className="err">{error}</p> : <p className="h">{T("正在读取…", "Loading…")}</p>}</LinkCard>;
  const { phones } = doc;
  const say = phonesText(doc);
  const go = (path: string, body?: unknown) => void act(() => send(path, body));
  const there = ["online", "offline"].includes(doc.tailscale.state);
  const remove = async (phone: { id: string; name: string }) => { if (await sure(removeQuestion(phone.name))) void act(async () => { await api(`/api/live/tailnet/phones/${q(phone.id)}`, "DELETE").finally(read); }); };
  return <LinkCard {...card} on={phones.enabled && !say} state={there || phones.enabled ? <OnOff label={T("用手机打开", "Open on your phone")} on={phones.enabled} busy={busy} onPick={(enabled) => go("phones/enable", { enabled })} />
    : <span className="wants"><Dots />{T("先连 Tailscale", "Tailscale first")}</span>}>
    {phones.enabled && phones.entrance.state === "on" ? <AddPhone onDone={() => void read()} account={doc.tailscale.account} first={!phones.list.length} />
      : <div className="qrside shut"><span className="noqr"><Smartphone size={28} strokeWidth={1.4} aria-hidden="true" /></span><Can on={false} /></div>}
    {say && (there || phones.enabled) && <><div className={`st ${say.tone}`} role="status"><i /><span>{say.text}</span></div>{say.todo && <p className="h">{say.todo}</p>}
      {say.allow && <button type="button" className="wide" disabled={busy} onClick={() => go("allow")}>{T("允许手机连上", "Let phones connect")}</button>}</>}
    {phones.list.length > 0 && <div>{phones.list.map((phone) => <div className="t tool pc" key={phone.id}><div><b>{phone.name}</b><small>{phone.last_seen_at ? T(`上次使用 ${clock(phone.last_seen_at)}`, `Last used ${clock(phone.last_seen_at)}`) : T("还没有用过", "Not used yet")}</small></div>
      <button type="button" className="s" disabled={busy} aria-label={T(`移除 ${phone.name}`, `Remove ${phone.name}`)} onClick={() => void remove(phone)}>{T("移除", "Remove")}</button></div>)}</div>}
    <p className="h">{phones.enabled ? T("谁拿着这部没锁屏的手机，就能让你的 Agent 干活。手机丢了，在这里移除它。", "Somebody who holds this unlocked phone can have your agents work. If you lose it, remove it here.")
      : T("只走你自己的 Tailscale，不经过别的服务器。", "It goes over your own Tailscale and through no other server.")}</p>
    {phones.by_address && <details><summary>{T("不用 Tailscale 应用登录", "Sign in without the Tailscale app")}</summary><PhoneLogin /></details>}
  </LinkCard>;
}

/** In the place of the page, so that nothing of the work stays on the phone's screen. */
export const Removed = () => <main className="bare"><div className="welcome"><Logo /><h1>{T("这部手机已经不能用了", "This phone can no longer be used")}</h1>
  <p>{T("它在电脑上被移除了，或者超过 90 天要重新添加。", "It was removed on the computer, or 90 days are over and it has to be added again.")}</p>
  <p>{T("要再用：在电脑上打开「连接 → 用手机打开」，点「添加手机」，再扫一次码。", "To use it again, open Connections → Open on your phone on the computer, press “Add a phone” and scan the new code.")}</p></div></main>;

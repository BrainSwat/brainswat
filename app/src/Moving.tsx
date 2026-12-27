// Long work in words, the same wherever it is shown: from where to where, how far it is, stopping it, trying it again.
import { ArrowRight, Check, Cloud, FolderOpen, Laptop, Monitor } from "lucide-react";
import { Since } from "./Marks";
import { cancelActivity, retryActivity, type Activity } from "./activity";
import { activityTitle, endText, stepText } from "./activityText";
import { Progress } from "./controls";
import { PHONE } from "./frame";
import { T } from "./i18n";
import { useNodes } from "./query";
import { amount, size } from "./sizes";
import { useAct } from "./ui";

function End({ end }: { end: string }) {
  const name = endText(end, useNodes().find((n) => n.is_embedded)?.node_id, PHONE);
  const Drawn = end === "github" || end === "git" ? Cloud : end === "folder" ? FolderOpen : end === "server" ? Laptop : Monitor;
  return <span title={name}><Drawn size={18} strokeWidth={1.6} aria-hidden /><small>{name}</small></span>;
}

export const Route = ({ from, to }: { from: string; to: string }) => <div className="route"><End end={from} /><i /><ArrowRight size={14} aria-hidden /><End end={to} /></div>;
/** Beside its name: the part that is there, or for how long it has been going on. */
export const Far = ({ activity: a, label }: { activity: Activity; label: string }) => (a.percent === null ? <Since at={a.started_at} label={label} /> : <span>{Math.floor(a.percent)}%</span>);
/** How much has come says that it is being received. */
export const Numbers = ({ activity: a }: { activity: Activity }) => <>{stepText(a.step) && !(a.step === "receive" && a.bytes) && <span>{stepText(a.step)}</span>}{a.bytes !== null && <span>{amount(a.bytes, a.total)}</span>}{a.rate !== null && <span>{size(a.rate)}/s</span>}</>;

export function ActivityLine({ activity: a }: { activity: Activity }) {
  const { busy, act } = useAct();
  const title = activityTitle(a), going = a.state === "running";
  return <div className={`moving ${a.state}`} role="group" aria-label={title}>
    <header><b role="status">{title}</b>{going ? <Far activity={a} label={title} /> : a.state === "done" && <Check size={16} aria-hidden />}</header>
    {a.from && a.to && a.state !== "done" && <Route from={a.from} to={a.to} />}
    {going && <><Progress bare label={title} percent={a.percent} />
      <footer><Numbers activity={a} />
        {a.can_cancel && <button type="button" className="link" disabled={busy} onClick={() => void act(() => cancelActivity(a.id))}>{T("停止", "Stop")}</button>}</footer></>}
    {a.state === "failed" && a.error && <p>{a.error.message}</p>}
    {!going && a.can_retry && <button type="button" disabled={busy} onClick={() => void act(() => retryActivity(a.id))}>{a.from && a.from !== "folder" ? T("重新下载", "Download again") : T("再试一次", "Try again")}</button>}
  </div>;
}

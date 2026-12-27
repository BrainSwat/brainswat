// One thing BrainSwat is connected to, or could be: its mark, its name, whether it is on, and what can be done with it.
import { Check } from "lucide-react";
import type { ReactNode, Ref } from "react";
import { Menu, Switch, type Entry } from "./controls";
import { T } from "./i18n";
import { Icon } from "./icons";
import { State } from "./State";

/** The green tick of what is connected. */
export const Fine = ({ word = T("已连接", "Connected") }: { word?: string }) => <span className="fine" role="img" aria-label={word}><Check size={12} strokeWidth={3} /></span>;

/** `busy`: what it waits for, in words. `state`: in the place of the tick. `head`: the name can be sent the focus. */
export function LinkCard({ mark, name, on, busy, state, more = [], head, children }: {
  mark: ReactNode; name: string; on: boolean; busy?: string | false; state?: ReactNode; more?: (Entry | false | null | undefined)[]; head?: Ref<HTMLHeadingElement>; children: ReactNode;
}) {
  const entries = more.filter((e): e is Entry => Boolean(e));
  return <article className={`lk ${on ? "on" : ""} ${busy ? "busy" : ""}`} aria-label={name}><header><span className="mark big">{mark}</span><h3 ref={head} tabIndex={head ? -1 : undefined}>{name}</h3><span className="grow" />
    {state ?? (busy ? <State is="run" at={3} word={busy} /> : on && <Fine />)}
    {entries.length > 0 && <Menu align="end" trigger={<button type="button" className="ghost only" aria-label={T(`${name} 的更多操作`, `More for ${name}`)}><Icon name="more" /></button>} entries={entries} />}</header>{children}</article>;
}
/** What it is good for, before it is connected. */
export const Offers = ({ children }: { children: ReactNode[] }) => <div className="offers">{children.map((one, i) => <span key={i}>{one}</span>)}</div>;
/** The switch in the head of a card; the name of the card says what it is for. */
export const OnOff = ({ label, ...rest }: { label: string; on: boolean; busy?: boolean; disabled?: boolean; onPick: (on: boolean) => void }) => <span className="onoff"><Switch label={label} {...rest} /></span>;

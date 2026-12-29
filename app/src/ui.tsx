import { createPortal } from "react-dom";
import { ApiError, report } from "./api";
import { Menu, topDialog } from "./controls";
import { PHONE } from "./frame";
import { Icon } from "./icons";
import { State } from "./State";
import { Fragment, createContext, useContext, useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { T } from "./i18n";
import { blocks, follow, inline, type Block, type Inline } from "./markdown";

export { Dialog } from "./controls";
export { Icon } from "./icons";

/** Only an `https://` web address becomes a link to open. */
export function safeHttps(url: string | null | undefined): string | null {
  if (!url || !url.startsWith("https://")) return null;
  try { return new URL(url).protocol === "https:" ? url : null; } catch { return null; }
}

export interface ToastLink { label: string; url: string }

/** `failed`: stays until it is closed or the next action begins. `"keep"`: no failure, but it stays until it is closed. `"broken"`: a
    failure of BrainSwat itself, which can only be reported. `{ copy }`: stays like a failure, with a button that copies that address.
    `{ open }`: stays like `"keep"` without covering popups, with a link (or menu of links) to open. A function: takes back what was done. */
type SayHow = boolean | "keep" | "broken" | { copy: string } | { open: ToastLink[] } | (() => void);
export type Say = (text: string, failed?: SayHow) => void;
const Toast = createContext<Say>(() => undefined);
export const useSay = () => useContext(Toast);

export interface ToastNotice {
  text: string;
  stays?: boolean;
  keep?: boolean;
  broken?: boolean;
  copy?: string;
  links?: ToastLink[];
  undo?: () => void;
}

export function toastFor(text: string, how?: SayHow): ToastNotice {
  const undo = typeof how === "function" ? how : undefined;
  const copy = typeof how === "object" && how !== null && "copy" in how ? how.copy : undefined;
  const opened = typeof how === "object" && how !== null && "open" in how ? how.open.filter((item) => safeHttps(item.url) !== null) : undefined;
  const links = opened?.length ? opened : undefined;
  if (links) return { text, stays: true, keep: true, broken: false, copy: undefined, links, undo: undefined };
  const bad = undo || (typeof how === "object" && how !== null && "open" in how) ? false : how;
  return { text, stays: Boolean(bad), keep: bad === "keep", broken: bad === "broken", copy, links: undefined, undo };
}

export function ToastBox({ shown, box, copied = null, onCopy, onOpen, onUndo, onReport, onClose }: {
  shown: ToastNotice;
  box?: RefObject<HTMLDivElement | null>;
  copied?: "ok" | "no" | null;
  onCopy?: () => void;
  onOpen?: () => void;
  onUndo?: () => void;
  onReport?: () => void;
  onClose?: () => void;
}) {
  const { text, stays, links } = shown;
  return <div id="toast" ref={box} popover={links ? undefined : "manual"} role={stays && !shown.keep ? "alert" : "status"} className={`${text ? "on" : ""} ${links ? "links" : stays ? "bad" : shown.undo ? "undo" : ""}`}>
    {text && <State is={stays && !shown.keep ? "bad" : "ok"} />}
    <span>{text}{copied === "no" && <><br />{T("复制不了，请选中文字自己复制", "Cannot copy; select the text and copy it yourself")}</>}</span>
    {shown.copy && <button type="button" className="ghost s" onClick={onCopy}><Icon name={copied === "ok" ? "check" : "copy"} size={14} />{copied === "ok" ? T("已复制", "Copied") : T("复制网址", "Copy the address")}</button>}
    {links?.length === 1 && <a className="btn ghost s" href={links[0]!.url} target="_blank" rel="noopener noreferrer" onClick={() => onOpen?.()}>{T("打开", "Open")}<Icon name="window" size={14} /></a>}
    {links && links.length > 1 && <Menu align="end" trigger={<button type="button" className="ghost s">{T("打开", "Open")}<Icon name="down" size={14} /></button>}
      entries={links.map((item, i) => ({ id: `${i}-${item.url}`, label: item.label, icon: <Icon name="pr" size={14} />, href: item.url, onPick: () => onOpen?.() }))} />}
    {shown.undo && <button type="button" className="ghost s" onClick={onUndo}><Icon name="back" size={14} />{T("撤销", "Undo")}</button>}
    {shown.broken && !PHONE && <button type="button" className="ghost s" onClick={onReport}>{T("反馈问题", "Report it")}</button>}
    {stays && <button type="button" className="ghost only" onClick={(e) => { e.stopPropagation(); onClose?.(); }} aria-label={T("关闭", "Close")}><Icon name="close" /></button>}
  </div>;
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState<ToastNotice & { within?: Element; copied?: "ok" | "no" }>({ text: "" });
  const { text, within } = shown;
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const box = useRef<HTMLDivElement>(null);
  const kept = useRef(false);
  const close = () => { kept.current = false; setShown({ text: "" }); };
  // Dialogs lie above the page; what is shown last lies above them. Link toasts stay out of the top layer so menus open over them.
  useEffect(() => { if (text && !shown.links) { try { box.current?.hidePopover(); box.current?.showPopover(); } catch { /* an old browser shows it in the page */ } } }, [shown]);
  const say: Say = (next, how) => {
    const notice = toastFor(next, how);
    if (!next && kept.current) return;
    kept.current = Boolean(notice.keep);
    clearTimeout(timer.current);
    // A failure stays until it is read: inside the open dialog, as nothing outside of one can be clicked.
    setShown({ ...notice, within: notice.stays && !notice.links ? topDialog() ?? document.body : undefined });
    if (!notice.stays) timer.current = setTimeout(() => setShown({ text: "" }), notice.undo ? 8000 : 3500);
  };
  const copyAddress = () => {
    const url = shown.copy;
    if (!url) return;
    // The toast may have changed while the copy was under way: show the outcome only if this is still the one.
    void toClipboard(url).then((ok) => setShown((now) => (now.copy === url ? { ...now, copied: ok ? "ok" : "no" } : now)));
  };
  const toast = <ToastBox shown={shown} box={box} copied={shown.copied} onCopy={copyAddress} onOpen={() => setTimeout(close, 0)}
    onUndo={() => { clearTimeout(timer.current); const undo = shown.undo; close(); undo?.(); }}
    onReport={() => { close(); report(); }} onClose={close} />;
  return <Toast.Provider value={say}>{children}{within ? createPortal(toast, within) : toast}</Toast.Provider>;
}

/** A page opened over plain http from another computer has no `navigator.clipboard`; there the older way still works. */
async function toClipboard(text: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* the older way */ }
  const back = document.activeElement as HTMLElement | null;
  const area = Object.assign(document.createElement("textarea"), { value: text });
  (topDialog() ?? document.body).append(area); // a dialog keeps the focus inside itself
  area.select();
  try { return document.execCommand("copy"); } catch { return false; } finally { area.remove(); back?.focus(); }
}
/** Copies and says so, or says that it could not; `done` in place of "Copied". Returns whether it did. */
export function useCopy() {
  const say = useSay();
  return async (text: string, done = T("已复制", "Copied")): Promise<boolean> => {
    const ok = await toClipboard(text);
    say(ok ? done : T("复制不了，请选中文字自己复制", "Cannot copy; select the text and copy it yourself"), !ok);
    return ok;
  };
}

/** A command to run by hand, with a button that copies it. */
export function Command({ text }: { text: string }) {
  const copy = useCopy();
  return <div className="cmdline"><code>{text}</code><button type="button" className="ghost" aria-label={T("复制命令", "Copy the command")} title={T("复制", "Copy")} onClick={() => void copy(text)}><Icon name="copy" /></button></div>;
}

/** A page of its own in the middle of the window. `end`: what stands beside its name. */
export const Page = ({ title, hint, end, children }: { title: string; hint?: ReactNode; end?: ReactNode; children: ReactNode }) => <section className="kept" aria-label={title}><div className="inner">
  <header className="lead with"><div><h2>{title}</h2>{hint && <p>{hint}</p>}</div>{end}</header>{children}</div></section>;

/** Runs one request at a time and says why it failed; `busy` disables what started it. */
export function useAct() {
  const say = useSay();
  const [busy, setBusy] = useState(false);
  const act = async <R,>(work: () => Promise<R>): Promise<R | undefined> => {
    if (busy) return undefined;
    setBusy(true);
    say("");
    try {
      return await work();
    } catch (err) {
      const broken = err instanceof ApiError && err.status === 500 && err.detail === undefined; // no answer of ours: the server stumbled
      say(broken ? T("BrainSwat 出错了，这一步没有做成。", "Something broke in BrainSwat, and this was not done.") : (err as Error).message, broken ? "broken" : true);
      return undefined;
    } finally {
      setBusy(false);
    }
  };
  return { busy, act };
}

function CodeBlock({ text, lang }: { text: string; lang: string }) {
  const [copied, setCopied] = useState(false);
  const copy = useCopy();
  return <div className="codeblock"><div><span>{lang}</span><button type="button" onClick={() => void copy(text).then((ok) => { if (ok) { setCopied(true); setTimeout(() => setCopied(false), 1500); } })}>
    <Icon name={copied ? "check" : "copy"} />{copied ? T("已复制", "Copied") : T("复制", "Copy")}</button></div><pre>{text}</pre></div>;
}

/** Where the pictures in a Markdown text come from and what a link to a file opens; `path` is the text's own file, or "". */
export interface FileLinks { path: string; picture: (path: string) => string; open: (path: string) => void }

function Picture({ src, alt, open }: { src: string; alt: string; open?: () => void }) {
  const [broken, setBroken] = useState(false);
  if (broken) return <em>[{T("图片打不开", "Picture not found")}{alt && T(`：${alt}`, `: ${alt}`)}]</em>;
  const picture = <img src={src} alt={alt} loading="lazy" onError={() => setBroken(true)} />;
  return open ? <button type="button" className="shot" title={T("放大看", "Look closer")} onClick={open}>{picture}</button> : picture;
}

/** One line an agent wrote for a button or a heading: names in backquotes look like code, everything else stays as written. */
export const Line = ({ text }: { text: string }) => <>{text.split(/(`[^`]+`)/).map((part, i) => (i % 2 ? <code key={i}>{part.slice(1, -1)}</code> : part))}</>;

/** Markdown as elements: nothing an agent writes becomes HTML, a link opens only web pages or files of the project, and a
    picture on the web is a link, so that reading it never calls another site. `doc`: a file, whose writer wrapped its lines. */
export function Prose({ text, file, doc = false }: { text: string; file?: FileLinks; doc?: boolean }) {
  const line = (source: string): ReactNode[] => parts(inline(source), false);
  const parts = (list: Inline[], linked: boolean): ReactNode[] => list.map((p, i) => {
    switch (p.is) {
      case "text": return p.text;
      case "break": return <br key={i} />;
      case "code": return <code key={i}>{p.text}</code>;
      case "bold": return <b key={i}>{parts(p.parts, linked)}</b>;
      case "italic": return <i key={i}>{parts(p.parts, linked)}</i>;
      case "struck": return <s key={i}>{parts(p.parts, linked)}</s>;
      case "image": case "link": {
        const image = p.is === "image";
        const to = follow(file?.path ?? "", image ? p.src : p.href);
        const label = image ? p.alt || T("图片", "picture") : parts(p.parts, true);
        if (image && file && to && "path" in to) return <Picture key={to.path} src={file.picture(to.path)} alt={p.alt} open={linked ? undefined : () => file.open(to.path)} />;
        if (linked || !to) return <Fragment key={i}>{label}</Fragment>;
        if ("web" in to) return <a key={i} href={to.web} target="_blank" rel="noopener noreferrer">{label}</a>;
        return file ? <button key={i} type="button" className="link" onClick={() => file.open(to.path)}>{label}</button> : <Fragment key={i}>{label}</Fragment>;
      }
    }
  });
  const show = (list: Block[], tight = false): ReactNode[] => list.map((b, i) => {
    switch (b.is) {
      case "code": return <CodeBlock key={i} lang={b.lang} text={b.text} />;
      case "heading": return <h5 key={i} className={`h${b.level}`} aria-level={doc ? Math.min(6, b.level + 2) : undefined}>{line(b.text)}</h5>;
      case "text": return tight && !i ? <Fragment key={i}>{line(b.text)}</Fragment> : <p key={i}>{line(b.text)}</p>;
      case "quote": return <blockquote key={i}>{show(b.blocks)}</blockquote>;
      case "rule": return <hr key={i} />;
      case "table": return <div className="tbl" key={i}><table><thead><tr>{b.head.map((c, n) => <th key={n} style={{ textAlign: b.align[n] }}>{line(c)}</th>)}</tr></thead>
        <tbody>{b.rows.map((row, r) => <tr key={r}>{row.map((c, n) => <td key={n} style={{ textAlign: b.align[n] }}>{line(c)}</td>)}</tr>)}</tbody></table></div>;
      case "list": {
        const items = b.items.map((item, n) => <li key={n} className={item.done === undefined ? undefined : "task"}>
          {item.done !== undefined && <input type="checkbox" checked={item.done} disabled readOnly aria-label={item.done ? T("已完成", "Done") : T("未完成", "Not done")} />}{show(item.blocks, true)}</li>);
        return b.ordered ? <ol key={i} start={b.start}>{items}</ol> : <ul key={i}>{items}</ul>;
      }
    }
  });
  return <div className={doc ? "prose doc" : "prose"}>{show(blocks(text, doc))}</div>;
}

// LibreOffice on the computer that runs BrainSwat, which turns Word, Excel and PowerPoint files into something to look at. One that
// is found there is used without asking; else it is one click away.
import { FileText } from "lucide-react";
import { useActivities } from "./activity";
import { stepText } from "./activityText";
import { api } from "./api";
import { useIntegrations } from "./Connect";
import { Menu, Progress, Tip, sure } from "./controls";
import { T } from "./i18n";
import { amount } from "./sizes";
import { Going } from "./Tools";
import { Icon, useAct } from "./ui";

export function OfficeTile() {
  const { data, read } = useIntegrations();
  const { busy, act } = useAct();
  const [last] = useActivities({ key: "office" });
  const item = data?.integrations.find((i) => i.id === "libreoffice");
  if (!item) return null;
  const { state, reason, message, install = {} } = item.status;
  const run = (action: string) => void act(async () => {
    if (action === "install" && !item.enabled) await api("/api/live/integrations/libreoffice/enabled", "POST", { enabled: true });
    await api(`/api/live/integrations/libreoffice/${action}`, "POST").finally(read);
  });
  const going = state === "connecting", there = state === "connected" && item.enabled;
  const running = last?.state === "running" ? last : null;
  const mb = install.download_bytes ? Math.round(install.download_bytes / 1048576) : 0;
  const remove = async () => { if (await sure({ title: T("不再预览 Office 文件？", "Stop previewing Office files?"), act: T("移除", "Remove"), danger: install.own_copy,
    text: install.own_copy ? T("BrainSwat 装的 LibreOffice 会被删除。", "The LibreOffice that BrainSwat installed is deleted.") : T("你自己装的 LibreOffice 不会动。", "The LibreOffice you installed yourself stays as it is.") })) run("remove"); };
  const what = mb ? T("下载并安装 LibreOffice", "Download and install LibreOffice") : T("使用已装好的 LibreOffice", "Use the installed LibreOffice");
  const failed = !going && !there && reason;
  return <div className={`spare office ${going ? "going" : ""} ${there ? "there" : ""} ${failed ? "failed" : ""}`} role="group" aria-label="LibreOffice"><span className="mark"><FileText size={18} strokeWidth={1.7} aria-hidden /></span>
    <div><b>LibreOffice{there && install.version ? <span className="ver">{install.version}</span> : null}</b>
      <small>{going ? <>{stepText(running?.step ?? install.step ?? "") || T("正在准备", "Getting ready")}{running && <> · <Going of={running} name="LibreOffice" /></>}{running?.bytes != null && running.percent !== null && ` · ${amount(running.bytes, running.total)}`}</>
        : there ? install.chinese_font === false ? T("缺中文字体，中文会显示成方块", "No Chinese font: Chinese text shows as boxes") : T("预览 Office 文件", "Previews Office files")
        : T("预览 Office 文件", "Previews Office files") + (mb ? ` · ${mb} MB` : "")}</small></div>
    {going ? <button type="button" className="ghost only" disabled={busy} aria-label={T("取消", "Cancel")} title={T("取消", "Cancel")} onClick={() => run("cancel")}><Icon name="close" /></button>
      : there ? <Menu align="end" trigger={<button type="button" className="ghost only" aria-label={T("LibreOffice 的更多操作", "More for LibreOffice")}><Icon name="more" /></button>} entries={[{ id: "off", label: T("移除", "Remove"), icon: <Icon name="close" />, danger: true, onPick: () => void remove() }]} />
      : <Tip text={`${what}\n${T("文件只在这台电脑上转换，不会上传", "Files are converted on this computer and never uploaded")}${install.takes_mb && mb ? T(`；装好约占 ${install.takes_mb} MB`, `; takes about ${install.takes_mb} MB once installed`) : ""}`}><button type="button" className="only" disabled={busy} aria-label={what} onClick={() => run("install")}><Icon name={failed ? "renew" : "get"} /></button></Tip>}
    {going && <Progress bare label="LibreOffice" percent={running?.percent ?? null} />}
    {failed && <div className="whynot"><p role="alert">{(message ?? reason).split(/(https:\S+)/).map((part, i) => (i % 2 ? <a key={part} href={part} target="_blank" rel="noreferrer">{part}</a> : part))}</p></div>}</div>;
}

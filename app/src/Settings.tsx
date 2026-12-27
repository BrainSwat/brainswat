// The page "Settings": what belongs to this browser or this computer, not to a project.
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { NoticeSwitch } from "./Notices";
import { TakeOver } from "./TakeOver";
import { ThemeChoice } from "./Theme";
import { Segments } from "./controls";
import { T, lang, setLang } from "./i18n";
import { aboutQuery } from "./query";
import { Icon, Page } from "./ui";
import { LookNow, UpdateSwitch } from "./Update";
import { useWays } from "./ways";

export function Settings() {
  const { notices, report, update } = useWays();
  const about = useQuery(aboutQuery).data;
  useEffect(() => notices?.look(), []); // Windows itself may have been told otherwise meanwhile
  return <Page title={T("设置", "Settings")}><div className="dlgbody">
    <div className="setrow"><span>{T("外观", "Appearance")}</span><ThemeChoice /></div>
    <div className="setrow"><span>{T("语言", "Language")}</span><Segments label={T("语言", "Language")} value={lang} onPick={setLang} options={[{ value: "zh", name: "中文" }, { value: "en", name: "English" }]} /></div>
    {notices && <NoticeSwitch {...notices} />}
    <UpdateSwitch />
    <TakeOver />
    <div className="acts foot"><button type="button" onClick={report}><Icon name="report" />{T("反馈问题", "Report a problem")}</button>
      {about && <a className="btn" href={`${about.docs_url}${T("zh/README.md", "README.md")}`} target="_blank" rel="noreferrer"><Icon name="book" />{T("使用文档", "Documentation")}</a>}
      <a className="btn" href="/index.html" title={T("自动化和其余设置", "Automation and other settings")}><Icon name="classic" />{T("旧版界面", "Classic view")}</a></div>
    {about && <p className="h">BrainSwat {about.version}<LookNow update={update} /> · <a href="/app/assets/licenses.txt" target="_blank" rel="noreferrer">{T("用到的开源软件", "Open-source software used")}</a></p>}
  </div></Page>;
}

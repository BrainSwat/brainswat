import { Component, type ReactNode } from "react";
import { noteError } from "./api";
import { Feedback } from "./Feedback";
import { PHONE } from "./frame";
import { T } from "./i18n";

/** Around the whole page. Where a part of it cannot be drawn, React takes everything away: without this, an empty window is left. */
export class Broken extends Component<{ children: ReactNode }, { failed: boolean; tells: boolean }> {
  override state = { failed: false, tells: false };
  static getDerivedStateFromError() { return { failed: true }; }
  override componentDidCatch(error: Error, at: { componentStack?: string | null }) { noteError(`${error.message} ${at.componentStack?.trim().split("\n").slice(0, 3).join(" ") ?? ""}`); }
  override render() {
    if (!this.state.failed) return this.props.children;
    return <div id="app" className="bareapp"><main className="bare"><div className="start"><b>{T("这个页面出错了", "This page broke")}</b>
      <p className="h">{T("在跑的任务不受影响。重新加载通常就好了；再出现的话，请告诉我们。", "Work that is running goes on. Loading the page again usually helps; if it comes back, please tell us.")}</p>
      <div className="acts"><button type="button" className="pri" onClick={() => location.reload()}>{T("重新加载", "Load it again")}</button>
        {!PHONE && <button type="button" onClick={() => this.setState({ tells: true })}>{T("反馈问题", "Report a problem")}</button>}</div></div></main>
      {this.state.tells && <Feedback ws={null} onClose={() => this.setState({ tells: false })} />}</div>;
  }
}

// Why an agent could not reach its own service, in words for the operator. No React.
import { T } from "./i18n";

/** Codex's words, with the number Windows, Linux or macOS gives a refused connection: nothing listens where it was sent. */
export const unreachable = (said: string | null | undefined): string => (/stream disconnected before completion.*os error (10061|111|61)\b/s.test(said ?? "")
  ? T("它连不上自己的服务：连接被拒绝。多半是它那台电脑上的代理软件没开，或者换了端口。弄好后点「叫醒规划者」。", "It cannot reach its service: the connection was refused. Most often the proxy on its computer is not running or has another port. Once that is right, press Wake the orchestrator.") : "");

// Shared pieces for external GitHub links: a copyable address row, and feedback after opening the repository picker.
import { Copy, Globe } from "lucide-react";
import { Tip } from "./controls";
import { watchRepoChoice } from "./githubRepos";
import { T } from "./i18n";
import { useCopy } from "./ui";

/** A web address shown in full, with a button that copies it. */
export function Address({ url, onCopy }: { url: string; onCopy?: () => void }) {
  const copy = useCopy();
  return <div className="addr">
    <Globe size={14} aria-hidden="true" />
    <code>{url.replace(/^https?:\/\//, "")}</code>
    <Tip text={T("复制网址", "Copy the address")}>
      <button type="button" className="ghost only" aria-label={T("复制网址", "Copy the address")} onClick={() => { onCopy?.(); void copy(url); }}>
        <Copy size={14} aria-hidden="true" />
      </button>
    </Tip>
  </div>;
}

/** Shown in place after following the link to GitHub's repository picker, in case the browser did not open. */
export function OpenedOnGitHub({ url }: { url: string }) {
  return <div className="ghopen">
    <p className="h" role="status">{T("已在浏览器里打开 GitHub，选完回来列表会自动更新。没有打开时，把下面的网址复制到浏览器：", "GitHub is open in the browser; the list updates when you come back. If it did not open, copy this address into your browser:")}</p>
    <Address url={url} onCopy={() => void watchRepoChoice()} />
  </div>;
}

import type { SyntheticEvent } from "react";
import { Menu, type Entry } from "./controls";
import { T, ago, clock } from "./i18n";
import { usePullRequests } from "./query";
import type { ProjectPullRequest } from "./types";
import { Icon, safeHttps, useCopy } from "./ui";

const stop = (e: SyntheticEvent) => e.stopPropagation();

/** Label on the project card's bottom PR drawer button. */
export function prButtonLabel(prs: ProjectPullRequest[]): string {
  if (prs.length === 1) return `PR #${prs[0]!.number}`;
  return T(`已开 ${prs.length} 个 PR`, `${prs.length} open PRs`);
}

/** Menu entries for the project card's PR list; non-https URLs never become links. */
export function prMenuEntries(prs: ProjectPullRequest[], copy: (text: string, done?: string) => unknown): Entry[] {
  return prs.map((pr, i) => {
    const repo = pr.folder || pr.repository;
    const href = safeHttps(pr.url);
    return {
      id: pr.source_id ?? `${pr.number}-${i}`,
      icon: <Icon name="pr" size={14} />,
      label: <span className="pr-row-head">{repo && <span className="pr-repo">{repo}</span>}<span className="pr-num">{repo ? `#${pr.number}` : `PR #${pr.number}`}</span></span>,
      hint: pr.title || undefined,
      href: href ?? undefined,
      off: !href,
      more: href ? {
        label: repo ? T(`复制 ${repo} #${pr.number} 的链接`, `Copy link for ${repo} #${pr.number}`) : T(`复制 PR #${pr.number} 的链接`, `Copy link for PR #${pr.number}`),
        icon: <Icon name="copy" size={14} />,
        onPick: () => void copy(href, T("已复制 PR 链接", "PR link copied")),
      } : undefined,
    };
  });
}

/** Full-width low-key drawer button at the bottom of the project card. Renders nothing without PRs. */
export function CardPullRequests({ prs }: { prs: ProjectPullRequest[] }) {
  const copy = useCopy();
  if (!prs.length) return null;
  return <Menu popClass="pr-pop"
    trigger={<button type="button" className="pr-btn" onPointerDown={stop} onClick={stop}><Icon name="pr" size={14} /><span>{prButtonLabel(prs)}</span><Icon name="down" size={14} /></button>}
    entries={prMenuEntries(prs, copy)} />;
}

/** Collapsible list of each repository's latest PR, expanded by default. Renders nothing without PRs. */
export function PullRequestList({ prs }: { prs: ProjectPullRequest[] }) {
  const copy = useCopy();
  if (!prs.length) return null;
  return <details className="prs" open>
    <summary>{T("最近的 Pull Request", "Recent pull requests")}</summary>
    <ul className="pr-list">{prs.map((pr, i) => {
      const repo = pr.folder || pr.repository;
      const href = safeHttps(pr.url);
      return <li key={pr.source_id ?? `${pr.number}-${i}`}>
        <div className="pr-head">
          <span className="pr-id">{repo && <span className="pr-repo">{repo}</span>}<b>{repo ? `#${pr.number}` : `PR #${pr.number}`}</b></span>
          {pr.at && <time dateTime={pr.at} title={clock(pr.at)}>{ago(pr.at)}</time>}
        </div>
        {pr.title && <p className="pr-title">{pr.title}</p>}
        {(pr.head || pr.base) && <p className="pr-branch">
          {pr.head && <code>{pr.head}</code>}{pr.head && pr.base && <span aria-hidden="true">→</span>}{pr.base && <code>{pr.base}</code>}
        </p>}
        {href && <div className="acts">
          <a className="btn s" href={href} target="_blank" rel="noopener noreferrer"
            aria-label={T(`打开 PR #${pr.number}${repo ? `（${repo}）` : ""}`, `Open PR #${pr.number}${repo ? ` (${repo})` : ""}`)}>
            <Icon name="window" size={14} />{T("打开 PR", "Open PR")}
          </a>
          <button type="button" className="ghost s"
            aria-label={T(`复制链接：${repo ? `${repo} ` : ""}#${pr.number}`, `Copy link: ${repo ? `${repo} ` : ""}#${pr.number}`)}
            onClick={() => void copy(href, T("已复制 PR 链接", "PR link copied"))}>
            <Icon name="copy" size={14} />{T("复制链接", "Copy link")}
          </button>
        </div>}
      </li>;
    })}</ul>
  </details>;
}

/** Project detail status-tab section backed by the project's pull-requests query. */
export function RecentPullRequests({ projectId }: { projectId: string }) {
  return <PullRequestList prs={usePullRequests(projectId)} />;
}

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import type { ProjectPullRequest } from "./types";
import type { ToastNotice } from "./ui";

vi.hoisted(() => {
  const kept = new Map<string, string>([["bswat-lang", "en"]]);
  Object.assign(globalThis, {
    localStorage: { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) },
    navigator: { language: "en", userAgent: "", platform: "" },
    document: { documentElement: { lang: "en" } },
    location: { search: "", pathname: "/", hash: "" },
  });
});

const [ui, app, prs, i18n] = await Promise.all([import("./ui"), import("./App"), import("./PullRequests"), import("./i18n")]);

const draw = (shown: ToastNotice, copied?: "ok" | "no" | null) => renderToStaticMarkup(createElement(ui.ToastBox, { shown, copied }));
const copyButton = /<button[^>]*class="ghost s"[^>]*>.*?Copy the address<\/button>/;
const makePr = (over: Partial<ProjectPullRequest> = {}): ProjectPullRequest => ({
  source_id: null,
  folder: null,
  repository: "acme/shop",
  number: 128,
  url: "https://github.com/acme/shop/pull/128",
  title: "Add search",
  head: "bswat/search",
  base: "main",
  at: "2026-12-27T10:00:00Z",
  ...over,
});

it("shows the full address and a Copy the address button when no browser opened, keeping the address after copy feedback", () => {
  const url = "https://github.com/login/device?user_code=ABCD-1234";
  const shown = ui.toastFor(...app.noBrowser(url));
  expect(shown).toMatchObject({ stays: true, copy: url });

  const initial = draw(shown);
  expect(initial).toContain('role="alert"');
  expect(initial).toContain('class="on bad"');
  expect(initial).toContain(`${url}</span>`);
  expect(initial).toMatch(copyButton);
  expect(initial).toContain('aria-label="Close"');

  const ok = draw(shown, "ok");
  expect(ok).toContain(`${url}</span>`);
  expect(ok).toMatch(/<button[^>]*class="ghost s"[^>]*>.*?Copied<\/button>/);

  const failed = draw(shown, "no");
  expect(failed).toContain(url);
  expect(failed).toContain("Cannot copy; select the text and copy it yourself");
});

it("does not show a Copy the address button on a plain failure toast", () => {
  const html = draw(ui.toastFor("No browser opened. Copy the address into one: https://example.com", true));
  expect(html).toContain('role="alert"');
  expect(html).toContain('aria-label="Close"');
  expect(html).not.toMatch(copyButton);
});

it("shows a persistent Open link or menu for opened pull requests without blocking menus", () => {
  const one = ui.toastFor("Pull request #128 is open", { open: [{ label: "PR #128", url: "https://github.com/acme/shop/pull/128" }] });
  expect(one).toMatchObject({ stays: true, keep: true });
  const oneHtml = draw(one);
  expect(oneHtml).toContain('role="status"');
  expect(oneHtml).toContain('class="on links"');
  expect(oneHtml).not.toContain('popover="manual"');
  expect(oneHtml).toContain('href="https://github.com/acme/shop/pull/128"');
  expect(oneHtml).toContain('target="_blank"');
  expect(oneHtml).toContain('rel="noopener noreferrer"');
  expect(oneHtml).toContain("Open");
  expect(oneHtml).toContain('aria-label="Close"');

  const many = ui.toastFor("Delivered; 2 pull requests are open", {
    open: [
      { label: "api #4", url: "https://github.com/acme/api/pull/4" },
      { label: "web #9", url: "https://github.com/acme/web/pull/9" },
    ],
  });
  const manyHtml = draw(many);
  expect(manyHtml).toContain('class="on links"');
  expect(manyHtml).toContain('aria-haspopup="menu"');
  expect(manyHtml).toContain("Open");
  expect(manyHtml).toContain('aria-label="Close"');
});

it("shows the PR number for one repository and the count for several repositories", () => {
  const one = [makePr()];
  const three = [
    makePr({ source_id: "s1", folder: "api", number: 4, url: "https://github.com/acme/api/pull/4" }),
    makePr({ source_id: "s2", folder: "web", number: 9, url: "https://github.com/acme/web/pull/9" }),
    makePr({ source_id: "s3", folder: "docs", number: 12, url: "https://github.com/acme/docs/pull/12" }),
  ];

  i18n.setLang("en");
  expect(renderToStaticMarkup(createElement(prs.CardPullRequests, { prs: one }))).toContain("PR #128");
  expect(renderToStaticMarkup(createElement(prs.CardPullRequests, { prs: three }))).toContain("3 open PRs");

  i18n.setLang("zh");
  expect(renderToStaticMarkup(createElement(prs.CardPullRequests, { prs: one }))).toContain("PR #128");
  expect(renderToStaticMarkup(createElement(prs.CardPullRequests, { prs: three }))).toContain("已开 3 个 PR");
  i18n.setLang("en");
});

it("renders nothing on the card or in the status list when there are no pull requests", () => {
  expect(renderToStaticMarkup(createElement(prs.CardPullRequests, { prs: [] }))).toBe("");
  expect(renderToStaticMarkup(createElement(prs.PullRequestList, { prs: [] }))).toBe("");
});

it("never turns non-https addresses into links", () => {
  const bad = [
    makePr({ number: 1, url: "http://github.com/acme/shop/pull/1" }),
    makePr({ number: 2, url: "javascript:alert(1)" }),
  ];
  const entries = prs.prMenuEntries(bad, () => undefined);
  expect(entries.every((e) => e.href === undefined && e.off === true && e.more === undefined)).toBe(true);

  const listHtml = renderToStaticMarkup(createElement(prs.PullRequestList, { prs: bad }));
  expect(listHtml).not.toContain("<a ");
  expect(listHtml).not.toContain("href=");

  const toastHtml = draw(ui.toastFor("Pull request #1 is open", { open: bad.map((item) => ({ label: `PR #${item.number}`, url: item.url })) }));
  expect(toastHtml).not.toContain("<a ");
  expect(toastHtml).not.toContain("href=");

  const safeHtml = renderToStaticMarkup(createElement(prs.PullRequestList, { prs: [makePr()] }));
  expect(safeHtml).toContain('href="https://github.com/acme/shop/pull/128"');
  expect(safeHtml).toContain('target="_blank"');
  expect(safeHtml).toContain('rel="noopener noreferrer"');
});

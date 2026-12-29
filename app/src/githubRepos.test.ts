// The shared GitHub repositories query: returning after choosing repositories refetches at once, while ordinary window switches stay quiet.
import { QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Repos } from "./githubRepos";

vi.hoisted(() => {
  Object.assign(globalThis, {
    localStorage: { getItem: () => "en", setItem: () => undefined },
    navigator: { language: "en", userAgent: "", platform: "" },
    location: { search: "", pathname: "/", hash: "" },
  });
});

import * as repos from "./githubRepos";
import * as githubUi from "./github";
import * as places from "./Places";
import * as query from "./query";

const empty: Repos = { installations: [], truncated: false };
const withOne = (name: string): Repos => ({
  installations: [{ account: "alice", repositories: [{ full_name: name, private: true, can_push: true, clone_url: `https://github.com/${name}.git`, default_branch: "main" }], truncated: false, total_count: 1 }],
  truncated: false,
});

let now = Date.parse("2026-12-28T00:00:00Z");

beforeEach(() => {
  vi.useFakeTimers({ now: (now += 120_000) });
});

afterEach(() => {
  repos.stopRepoChoiceWatch();
  query.client.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("refetches repositories on focus or visibility return until the list changes or 10 minutes pass, ignoring the 60 s staleTime", async () => {
  const win = new EventTarget();
  const doc = Object.assign(new EventTarget(), { visibilityState: "visible" as DocumentVisibilityState });
  vi.stubGlobal("window", win);
  vi.stubGlobal("document", doc);

  const replies: Array<Repos | { status: number }> = [empty, empty, { status: 400 }, withOne("alice/shop")];
  const requested: string[] = [];
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    requested.push(url);
    const reply = replies[Math.min(requested.length - 1, replies.length - 1)]!;
    if ("status" in reply) return Promise.resolve(new Response(JSON.stringify({ detail: "fail" }), { status: reply.status }));
    return Promise.resolve(new Response(JSON.stringify(reply), { status: 200 }));
  }));

  const stop = new QueryObserver(query.client, repos.githubReposQuery).subscribe(() => undefined);
  await vi.advanceTimersByTimeAsync(0);
  expect(requested).toEqual(["/api/live/github/repositories"]);
  expect(query.client.getQueryData<Repos>(repos.githubReposQuery.queryKey)).toEqual(empty);

  // Without clicking the link, switching windows within 60 s makes no extra request.
  await vi.advanceTimersByTimeAsync(5_000);
  win.dispatchEvent(new Event("focus"));
  doc.dispatchEvent(new Event("visibilitychange"));
  await vi.advanceTimersByTimeAsync(0);
  expect(requested).toHaveLength(1);

  // First return after clicking the link: list is unchanged, so it refetches immediately and keeps watching.
  repos.watchRepoChoice();
  win.dispatchEvent(new Event("focus"));
  await vi.advanceTimersByTimeAsync(0);
  expect(requested).toHaveLength(2);
  expect(query.client.getQueryData<Repos>(repos.githubReposQuery.queryKey)).toEqual(empty);

  // Hiding the tab does nothing; returning with both visibilitychange and focus sends only one request.
  // A failed read also keeps watching.
  doc.visibilityState = "hidden";
  doc.dispatchEvent(new Event("visibilitychange"));
  await vi.advanceTimersByTimeAsync(0);
  expect(requested).toHaveLength(2);

  doc.visibilityState = "visible";
  doc.dispatchEvent(new Event("visibilitychange"));
  win.dispatchEvent(new Event("focus"));
  await vi.advanceTimersByTimeAsync(0);
  expect(requested).toHaveLength(3);

  // Next return receives the updated list (still one request for visibilitychange + focus), then disarms.
  doc.dispatchEvent(new Event("visibilitychange"));
  win.dispatchEvent(new Event("focus"));
  await vi.advanceTimersByTimeAsync(0);
  expect(requested).toHaveLength(4);
  expect(query.client.getQueryData<Repos>(repos.githubReposQuery.queryKey)?.installations[0]?.repositories[0]?.full_name).toBe("alice/shop");

  // Once the list changed, later returns make no extra request.
  win.dispatchEvent(new Event("focus"));
  doc.dispatchEvent(new Event("visibilitychange"));
  await vi.advanceTimersByTimeAsync(0);
  expect(requested).toHaveLength(4);

  // Watching also stops after 10 minutes without a change.
  repos.watchRepoChoice();
  await vi.advanceTimersByTimeAsync(10 * 60_000);
  win.dispatchEvent(new Event("focus"));
  doc.dispatchEvent(new Event("visibilitychange"));
  await vi.advanceTimersByTimeAsync(0);
  expect(requested).toHaveLength(4);

  stop();
});

it("explains an empty repository list with a primary Choose repositories button, omits it without install_url, and shows copyable feedback", () => {
  const installUrl = "https://github.com/apps/brainswat/installations/new";
  const draw = (data: Repos, url: string | null) => {
    query.client.setQueryData(repos.githubReposQuery.queryKey, data);
    return renderToStaticMarkup(createElement(QueryClientProvider, { client: query.client },
      createElement(places.Mine, { installUrl: url, has: () => false, onAdd: () => undefined, onRemove: () => undefined }),
    )).replace(/&#x27;/g, "'");
  };

  const noRepos = draw(empty, installUrl);
  expect(noRepos).toContain("have not chosen on GitHub");
  expect(noRepos).toMatch(new RegExp(`<a class="btn pri" href="${installUrl}" target="_blank" rel="noreferrer">Choose repositories</a>`));

  for (const missing of [null, ""]) {
    const html = draw(empty, missing);
    expect(html).toContain("have not chosen on GitHub");
    expect(html).not.toContain("<a ");
  }

  const listed = draw(withOne("alice/shop"), installUrl);
  expect(listed).toContain("alice/shop");
  expect(listed).toContain(`href="${installUrl}"`);

  const feedback = renderToStaticMarkup(createElement(githubUi.OpenedOnGitHub, { url: installUrl })).replace(/&#x27;/g, "'");
  expect(feedback).toContain("GitHub is open in the browser");
  expect(feedback).toContain("github.com/apps/brainswat/installations/new");
  expect(feedback).toContain('aria-label="Copy the address"');
});

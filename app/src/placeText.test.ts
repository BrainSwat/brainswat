import { beforeAll, describe, expect, it, vi } from "vitest";
import type { Row } from "./placeText";
import type { CheckedPlace, ImportJob, JointDelivery, PullRequestSettings } from "./types";

vi.hoisted(() => {
  const kept = new Map<string, string>([["bswat-lang", "en"]]);
  Object.assign(globalThis, { localStorage: { getItem: (k: string) => kept.get(k) ?? null }, navigator: { language: "en", userAgent: "", platform: "" } });
});
let say: typeof import("./placeText");
let sources: typeof import("./Sources");
beforeAll(async () => { say = await import("./placeText"); sources = await import("./Sources"); });

const found = (path: string, more: Partial<CheckedPlace> = {}): CheckedPlace => ({ place: path, kind: "git_dir", path, folder: path.split("/").pop()!, branch: "main", warnings: [], error: null, ...more });
const row = (key: number, place: string, more: Partial<Row> = {}): Row => ({ key, place, bring: true, ...more });

describe("folder names", () => {
  it("refuses what the server refuses", () => {
    for (const fine of ["api", "前端", "a b", "v1.2", "com", "console", "x".repeat(24)]) expect(say.nameProblem(fine, [])).toBeNull();
    for (const bad of ["", " ", "x".repeat(25), "a/b", "a\\b", "a:b", "a[1]", "a\tb", "a\u00a0b", "-a", " a", "a ", "a.", ".git", ".gitignore", "GIT~1", "con", "Aux.txt", "com1", "LPT¹", "nul .x"]) expect(say.nameProblem(bad, []), bad).not.toBeNull();
    expect(say.nameProblem("API", ["api"])).toContain("already");
    expect(say.nameProblem("e\u0301", ["\u00e9"])).toContain("already");
  });
  it("proposes the next free name, no longer than allowed", () => {
    expect(say.freeName("api", ["web"])).toBe("api");
    expect(say.freeName("api", ["API", "api-2"])).toBe("api-3");
    expect(say.freeName("x".repeat(24), ["x".repeat(24)])).toBe(`${"x".repeat(22)}-2`);
  });
});

describe("places that were chosen", () => {
  it("gives every place a name of its own and keeps the one the user typed", () => {
    const rows = [row(1, "/a/api", { folder: "mine" }), row(2, "/b/api"), row(3, "/c/api"), row(4, "/d")];
    expect(say.foldersOf(rows, [found("/a/api"), found("/b/api"), found("/c/api"), undefined])).toEqual(["mine", "api", "api-2", ""]);
    expect(say.foldersOf([row(1, "/a/api"), row(2, "/b", { folder: "api" })], [found("/a/api"), found("/b")])).toEqual(["api-2", "api"]); // what was typed is not taken away
  });
  it("opens one or several, once every place was looked at and is fine", () => {
    const rows = [row(1, "/a"), row(2, "/b")], names = ["a", "b"];
    expect(say.canOpen([], [], [])).toBe(false);
    expect(say.canOpen([rows[0]!], [found("/a")], ["a"])).toBe(true);
    expect(say.canOpen(rows, [found("/a"), found("/b")], names)).toBe(true);
    expect(say.canOpen(rows, [found("/a"), undefined], names)).toBe(false);
    expect(say.canOpen(rows, [found("/a"), found("/b", { error: "It has no commits yet" })], names)).toBe(false);
  });
  it("says at which place something is wrong", () => {
    const rows = [row(1, "/a"), row(2, "/b"), row(3, "/a/")], at = [found("/a"), found("/b"), found("/a")], names = ["a", "b", "a-2"];
    expect(rows.map((_, i) => say.rowProblem(i, rows, at, names))).toEqual([null, null, expect.stringContaining("listed above")]); // the later one is the one to change
    expect(say.rowProblem(1, rows.slice(0, 2), at.slice(0, 2), ["a", "A"])).toContain("already");
    expect(say.rowProblem(0, [rows[0]!], at.slice(0, 1), ["a/b"])).toBeNull(); // alone it gets no folder
    const away = [row(1, "/a", { node: "desk" }), rows[1]!];
    expect(say.rowProblem(0, away, at.slice(0, 2), names)).toContain("another computer");
    expect(say.rowProblem(0, away.slice(0, 1), at.slice(0, 1), names)).toBeNull();
  });
  it("gives a place that is added to a project a folder beside those it has", () => {
    const rows = [row(1, "/x/web"), row(2, "/y", { folder: "API" })], at = [found("/x/web"), found("/y")], names = say.foldersOf(rows, at, ["web", "api"]);
    expect(names).toEqual(["web-2", "API"]);
    expect(rows.map((_, i) => say.rowProblem(i, rows, at, names, ["web", "api"]))).toEqual([null, expect.stringContaining("already")]);
    expect(say.rowProblem(0, rows.slice(0, 1), at, ["a/b"], ["web"])).not.toBeNull(); // also when it is the only one that is added
  });
  it("asks for the branch on screen, and for uncommitted changes only where they can come along", () => {
    const changes = (available: boolean) => ({ count: 2, changed: 2, new: 0, deleted: 0, bytes: 9, names: ["a.py", "b.py"], available, reason: null, left_out: { keys: [], key_count: 0, filtered: [], filtered_count: 0 } });
    const asked = (bring: boolean, available: boolean) => say.sourceOf({ place: "/a", bring }, found("/a", { branch: "dev", uncommitted: changes(available) }), "a");
    expect(asked(true, true)).toEqual({ place: "/a", folder: "a", branch: "dev", uncommitted: true });
    expect([asked(false, true), asked(true, false)]).toEqual(Array(2).fill({ place: "/a", folder: "a", branch: "dev" }));
    expect(say.sourceOf({ place: "/n", bring: true }, found("/n", { kind: "folder", branch: null }), "n")).toEqual({ place: "/n", folder: "n" });
  });
  it("offers the repositories inside until they are on the list", () => {
    const inner = (path: string) => ({ name: path.slice(3), path, branch: "main", commit: "c", recorded: null });
    const outer = found("/a", { repositories: [inner("/a/x"), inner("/a/y")] });
    expect(say.innerLeft(outer, [outer]).map((one) => one.name)).toEqual(["x", "y"]);
    expect(say.innerLeft(outer, [outer, found("/a/x")]).map((one) => one.name)).toEqual(["y"]);
    expect(say.innerLeft(found("/b"), [])).toEqual([]);
  });
  it("calls a repository on GitHub by its name", () => {
    expect(["https://github.com/o/api.git", "https://github.com/o/api/", "https://gitlab.com/o/api", "/home/me/github.com/o"].map(say.repoName)).toEqual(["o/api", "o/api", null, null]);
  });
  it("says what does not come over from another computer", () => {
    const seen = { commit: "c".repeat(40), head_branch: "main", file_count: 3, total_bytes: 9, source: "git" };
    expect(say.previewed("D:\\code\\shop\\", "desk", seen)).toMatchObject({ kind: "git_dir", folder: "shop", branch: "main", warnings: [], error: null, seen });
    expect(say.previewed("/c/shop", "desk", { ...seen, uncommitted: 2, nested_repos: ["lib/"], key_files: [".env"] }).warnings).toEqual([expect.stringContaining("Commit them on desk"), expect.stringContaining("lib/"), expect.stringContaining(".env")]);
    expect(["feature/x", "a..b", "x.lock", "名字", null].map(say.branchFor)).toEqual(["feature/x", "main", "main", "main", "main"]);
  });
  it("says how far each place is, and only where it failed once the opening ended", () => {
    const job = (status: ImportJob["status"], state: ImportJob["sources"][number]["state"], message: string | null = null, more: ImportJob["sources"] = []): ImportJob =>
      ({ job_id: "j", status, message: null, sources: [{ folder: "Api", state, message }, ...more] });
    const web = { folder: "web", state: "WAITING", message: null } as const;
    expect(["WAITING", "FETCHING", "READY"].map((s) => say.openingLine(job("RUNNING", s as "WAITING", null, [web]), "api")?.is)).toEqual(["wait", "run", "ok"]);
    expect(say.openingLine(job("FAILED", "FAILED", "The login expired"), "whatever it is called")).toEqual({ is: "bad", text: "The login expired" });
    expect(say.openingLine(job("FAILED", "READY"), "Api")).toBeNull();
    expect(say.openingLine(job("RUNNING", "READY", null, [web]), "docs")).toBeNull();
  });
});

describe("what delivery does at a place", () => {
  it("names the target, and adds a reason only where it tells something", () => {
    const pr = { kind: "pull_request", available: true, repository: "o/api", base: "main", reason_code: "pull_request", reason: "Opens a pull request in o/api" } as const;
    expect([say.goesTo(pr), say.whyThere(pr)]).toEqual(["Pull request into main of o/api", ""]);
    const branch = { kind: "branch", available: true, branch: "bswat/shop", reason_code: "not_connected", reason: "GitHub is not connected, so it gets a new branch" } as const;
    expect([say.goesTo(branch), say.whyThere(branch), say.blockedThere(branch)]).toEqual(["New branch bswat/shop", branch.reason, false]);
    const gone = { kind: "write_back", available: false, reason_code: "missing", reason: "The folder is not there: /x" } as const;
    expect([say.whyThere(gone), say.blockedThere(gone)]).toEqual([gone.reason, true]);
    const early = { ...pr, available: false, reason_code: "no_run", reason: "No finished run has merged work yet." }; // how far the work is, not the place
    expect([say.whyThere(early), say.blockedThere(early)]).toEqual(["", false]);
  });
  it("leaves unchanged places out of the count and says how much goes where", () => {
    const item = (folder: string, kind: "branch" | "write_back" | "unchanged", more = {}) => ({ source_id: folder, folder, kind, ...more });
    expect(say.changedPlaces([item("a", "branch"), item("b", "unchanged"), item("c", "write_back")]).map((i) => i.folder)).toEqual(["a", "c"]);
    expect(say.amount(item("a", "branch", { commits: 1, files: 4 }))).toBe("1 commit, 4 files");
    expect(say.amount(item("c", "write_back", { commits: 3, files: 1 }))).toBe("1 file");
  });
  it("tells delivered, half-way and failed places apart", () => {
    const item = (state: string, more = {}) => ({ source_id: "s", folder: "api", state, kind: "pull_request", head_branch: "bswat/shop", pr_number: null, pr_url: null, error: null, ...more }) as JointDelivery["items"][number];
    const tone = (state: string, status: string, more = {}) => say.deliveredLine(item(state, more), status as JointDelivery["status"]).tone;
    expect(tone("PENDING", "CHECKING")).toBe("idle");
    expect(tone("PENDING", "PUBLISHING")).toBe("run");
    expect(say.deliveredLine(item("PENDING"), "PARTIAL").text).toBe("Not delivered");
    expect([tone("PUSHED", "PUBLISHING"), tone("PUSHED", "PARTIAL")]).toEqual(["run", "wait"]);
    expect(say.deliveredLine(item("FAILED", { error: "The login expired" }), "PARTIAL")).toEqual({ tone: "bad", text: "The login expired" });
    expect(say.deliveredLine(item("DONE", { pr_number: 12 }), "DELIVERED").text).toBe("Pull request opened");
    expect(say.deliveredLine(item("DONE", { kind: "branch" }), "DELIVERED").text).toBe("On branch bswat/shop");
    const half = { delivery_id: "d", status: "PARTIAL", message: null, can_retry: true, can_cancel: true, items: [item("DONE"), { ...item("PUSHED"), folder: "web" }, { ...item("FAILED"), folder: "docs" }] } as JointDelivery;
    expect([say.outAlready(half), say.moving(half), say.moving({ ...half, status: "PREPARING" })]).toEqual([["api", "web"], false, true]);
  });
});

it("says what the newest code would bring from each place", () => {
  const place = (more: object) => ({ source_id: "s", folder: "api", ...more });
  expect([{ new_commits: 1 }, { new_commits: 0 }, { changed: true }, { changed: false }, {}, { state: "FAILED", new_commits: null, changed: null, message: "The login expired" }, { new_commits: 2, message: "Earlier commits were rewritten" }].map((p) => say.syncLine(place(p))))
    .toEqual(["1 new commit", "Up to date", "Files changed", "Up to date", "Known once it is fetched", "The login expired", "2 new commits · Earlier commits were rewritten"]);
  expect(say.syncLine(place({ new_commits: 1, changed: true }), true)).toBe("Files changed");
  expect(say.broughtIn([place({ new_commits: 2 }), { ...place({ new_commits: 0 }), folder: "b" }, { ...place({ changed: true }), folder: "docs" }])).toEqual(["api", "docs"]);
});

it("sends pull-request settings without a token, and a repository only where it is a choice", () => {
  const pr = (from_upstream: boolean): PullRequestSettings => ({
    github_pr: { enabled: true, auto: false, repository: "", token_ref_configured: true }, credential: null,
    target: { available: true, reason: null, from_upstream, host: "github.com", repository: "o/r", base: "main" } });
  expect(sources.settingsBody(pr(true), true, true, "x/y")).toEqual({ enabled: true, auto: true });
  expect(sources.settingsBody(pr(false), false, false, " x/y ")).toEqual({ enabled: false, auto: false, repository: "x/y" });
});

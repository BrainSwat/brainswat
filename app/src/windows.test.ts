import { afterEach, expect, test, vi } from "vitest";
import { address, firstProject, openProjects } from "./windows";

vi.hoisted(() => { Object.assign(globalThis, { localStorage: { getItem: (key: string) => (key === "bswat-lang" ? "en" : null) } }); });

afterEach(() => vi.unstubAllGlobals());
const all = ["shop", "docs", "api"];

test("a window shows the project it was opened for, also when another window has it: that is told then", () => {
  expect(firstProject(all, "docs", new Set(["docs"]), false, "shop")).toBe("docs");
});
test("a window opened for none takes the last one used, or the only one, unless another window has it; else it shows the list", () => {
  expect(firstProject(all, null, new Set(), false, "docs")).toBe("docs");
  expect(firstProject(all, null, new Set(["docs"]), false, "docs")).toBeNull();
  expect(firstProject(all, "gone", new Set(), false, null)).toBeNull();
  expect(firstProject(["shop"], null, new Set(), false, null)).toBe("shop");
  expect(firstProject(["shop"], null, new Set(["shop"]), false, "shop")).toBeNull();
  expect(firstProject([], null, new Set(), false, null)).toBeNull();
});
test("a phone has no list: it takes a free one, or any, and none without projects", () => {
  expect(firstProject(all, null, new Set(["docs"]), true, "docs")).toBe("shop");
  expect(firstProject(all, "gone", new Set(["shop"]), true, null)).toBe("docs");
  expect(firstProject(all, null, new Set(all), true, "api")).toBe("api");
  expect(firstProject([], null, new Set(), true, null)).toBeNull();
});
test("what is open is read from the locks; other locks and a browser without them are no project", async () => {
  vi.stubGlobal("navigator", { locks: { query: async () => ({ held: [{ name: "bswat-project:shop" }, { name: "else" }, {}] }) } });
  expect([...(await openProjects())]).toEqual(["shop"]);
  vi.stubGlobal("navigator", {});
  expect((await openProjects()).size).toBe(0);
});
test("any name can stand in an address", () => {
  expect(new URL(address("a&b 項/目"), "http://x").searchParams.get("project")).toBe("a&b 項/目");
});

import { beforeAll, expect, test, vi } from "vitest";

let folder: typeof import("./arrived");
beforeAll(async () => {
  Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" } });
  vi.resetModules();
  folder = await import("./arrived");
});

test("what arrived is taken once, and the last one counts", () => {
  const page = { bswatArrived: [["/code/old"], ["/code/shop & co", "/code/商店"]] };
  expect(folder.takeArrived(page)).toEqual(["/code/shop & co", "/code/商店"]);
  expect(folder.takeArrived(page)).toBeNull();
  expect(folder.takeArrived({})).toBeNull();
  expect(folder.takeArrived({ bswatArrived: [[]] })).toBeNull();
});

import { beforeAll, expect, it, vi } from "vitest";

vi.hoisted(() => Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" } }));
let words: typeof import("./startText");
beforeAll(async () => { words = await import("./startText"); });

it("says where the next attempt begins and whether it knows the conversation", () => {
  const { startText } = words;
  expect(startText({ session: "continue", code: "branch", files: 3 })).toBe("on the last attempt's code (3 files changed), remembering its conversation");
  expect(startText({ session: "new", code: "branch" })).toBe("on the last attempt's code, without the earlier conversation");
  expect(startText({ session: "new", code: "base" })).toBe("from scratch, without earlier code");
  expect([startText(undefined), startText({}), startText({ session: "new" })]).toEqual(["", "", ""]);
});
it("never promises code that was not saved", () => {
  const { handover } = words;
  expect(handover("Codex", "Claude", true)).toMatch(/gets the saved code.*does not get Codex's conversation/);
  expect(handover("Codex", "Claude", false)).toMatch(/None of Codex's code was saved.*from scratch/);
  expect(handover("Codex", "Claude")).toMatch(/does not get.*A task without saved code starts from scratch/);
});

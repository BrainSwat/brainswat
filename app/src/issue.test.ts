import { expect, it, vi } from "vitest";

vi.hoisted(() => Object.assign(globalThis, {
  localStorage: { getItem: () => "zh", setItem: () => undefined }, navigator: { language: "zh", userAgent: "", platform: "" },
}));
const { issueUrl, LONGEST } = await import("./issue");
const FORM = "https://example.invalid/issues/new", FACTS = ["BrainSwat 0.6.0b3 · WSL", "最近的错误：", ...Array.from({ length: 40 }, (_, n) => `- 第 ${n} 条`)].join("\n");
const made = (words: string, facts = FACTS, longest = LONGEST) => {
  const { url, whole } = issueUrl(FORM, { words, facts, version: "0.6.0b3 (abc)", system: "WSL (Ubuntu) & more" }, longest);
  expect(url.length).toBeLessThanOrEqual(longest);
  return { whole, ...Object.fromEntries(new URL(url).searchParams) } as Record<string, unknown>;
};

it("fills in the form of the repository", () => {
  expect(made("点了没反应 & 100%", "one\ntwo")).toEqual({ whole: true, template: "bug.yml", what: "点了没反应 & 100%", version: "0.6.0b3 (abc)", system: "WSL (Ubuntu) & more", files: "one\ntwo" });
  expect(made("x", "")).not.toHaveProperty("files");
});

it("cuts the facts from their end, never the person's words", () => {
  const words = "坏".repeat(600), { whole, what, files } = made(words);
  expect([whole, what]).toEqual([false, words]);
  expect(String(files)).toMatch(/^BrainSwat 0\.6\.0b3 · WSL\n最近的错误：\n- 第 0 条\n[^]*\n…$/);
});

it("says where the words go when they are too long by themselves", () => {
  const { whole, what, files, version } = made("坏".repeat(700));
  expect([whole, files, version]).toEqual([false, undefined, "0.6.0b3 (abc)"]);
  expect(what).toContain("粘贴到这里");
  expect(made("坏".repeat(230), FACTS, 2000).what).toContain("粘贴到这里"); // the window program on Windows
});

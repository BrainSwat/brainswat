import { beforeAll, expect, it, vi } from "vitest";
import type { FoundSkill, SkillAgent } from "./types";

vi.hoisted(() => Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" } }));
let text: typeof import("./skillText");
beforeAll(async () => { text = await import("./skillText"); });

const agent = (more: Partial<SkillAgent> = {}): SkillAgent => ({ agent_id: "a", name: "Codex", cli: "codex", planner: false, why: null, here: true, ...more });
const found = (reads: boolean | null, kind: FoundSkill["kind"] = "home"): FoundSkill => ({ kind, place: ".agents/skills/x", name: "x", description: "", scripts: false, agents: { a: reads } });

it("gives a reason for every box that cannot be ticked, and none for the others", () => {
  expect(text.whyNot(agent())).toBeNull();
  const said = (["cli", "old", "window", "folder"] as const).map((why) => text.whyNot(agent({ why })));
  expect(new Set(said).size).toBe(4);
  expect(said.every((s) => s?.includes("Codex"))).toBe(true);
});
it("says a reason once for all agents that have it", () => {
  const said = text.reasons([agent({ name: "A", why: "cli" }), agent({ name: "B" }), agent({ name: "C", why: "cli" }), agent({ name: "D", why: "old" })]);
  expect(said).toHaveLength(2);
  expect(said[0]).toContain("A, C");
});
it("tells what is not read from what nobody has checked", () => {
  expect(text.fixedWord(found(true), agent())).toMatch(/finds it by itself/);
  expect(text.fixedWord(found(false), agent())).toMatch(/does not find it/);
  expect(text.fixedWord(found(null), agent())).toMatch(/not been checked/);
  expect(text.fixedWord(found(false), agent({ here: false }))).toMatch(/another computer/);
  expect(text.fixedWord(found(false, "project"), agent({ here: false }))).toMatch(/does not find it/);
});
it("says before a skill is uninstalled which folder goes and who found it", () => {
  const link = text.goesAway({ ...found(true), removal: { id: "1", path: ".agents/skills/x", link: "/work/x", with: [".claude/skills/x"] } }, [agent()]).join("\n");
  for (const part of ["~/.agents/skills/x", "/work/x", "~/.claude/skills/x", "Codex"]) expect(link).toContain(part);
  const alone = { ...found(false), removal: { id: "1", path: ".agents/skills/x", link: null, with: [] } };
  expect(text.goesAway(alone, [agent()]).join()).not.toContain("Codex");
});

it("says where a skill came from", () => {
  expect(text.cameFrom({ kind: "git", url: "https://x/y", folder: "skills/z", commit: "0123456789" })).toBe("https://x/y · skills/z · 0123456");
  expect(text.cameFrom({ kind: "folder", path: "/a", folder: "" })).toBe("/a");
});

it("shows what is hidden in a file, and leaves emoji and other scripts alone", () => {
  const order = [..."ignore"].map((c) => String.fromCodePoint(0xe0000 + c.charCodeAt(0))).join("");
  expect(text.reveal(`Be kind${order}.`)).toEqual({ text: "Be kind⟦ignore⟧.", hidden: 6 });
  expect(text.reveal("a\u202Eb\u200B\u200Bc")).toEqual({ text: "a⟦U+202E⟧b⟦U+200BU+200B⟧c", hidden: 3 });
  for (const plain of ["👩‍💻 ❤️ 🏴\u{E0067}\u{E0062}\u{E0065}\u{E006E}\u{E0067}\u{E007F}", "می‌خواهم", "普通的文字"]) expect(text.reveal(plain)).toEqual({ text: plain, hidden: 0 });
  expect(text.reveal("\uFEFF# Title").hidden).toBe(0);
});

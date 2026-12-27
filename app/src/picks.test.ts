import { beforeAll, expect, it, vi } from "vitest";
import type { Picked } from "./picks";
import type { Question } from "./types";

vi.hoisted(() => Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" } }));
let rules: typeof import("./picks");
beforeAll(async () => { rules = await import("./picks"); });

const option = (label: string) => ({ label, description: "x" });
const store: Question = { question: "Where?", options: [option("SQLite"), option("PostgreSQL")] };
const parts: Question = { question: "What?", multiple: true, options: [option("Search"), option("Tags"), option("Sharing")] };
const empty: Picked = { choices: [], own: false, text: "" };

it("of one question that takes one answer the last choice counts, and what was written is kept", () => {
  const { choose, isAnswered, toSend, write } = rules;
  let pick = choose(store, choose(store, empty, 0), 1);
  expect(pick.choices).toEqual([1]);
  pick = write(store, pick, " plain files ");
  expect([pick.choices, isAnswered(pick), toSend([pick])]).toEqual([[], true, [{ choices: [], text: "plain files" }]]);
  pick = choose(store, pick, 0);
  expect([pick.own, pick.text, toSend([pick])]).toEqual([false, " plain files ", [{ choices: [0], text: "" }]]);
  expect(isAnswered(write(store, empty, "  "))).toBe(false);
});
it("where several may be chosen each one goes on and off, and own words come on top", () => {
  const { choose, isAnswered, toSend, write } = rules;
  let pick = write(parts, choose(parts, choose(parts, empty, 2), 0), "pictures");
  expect(pick.choices).toEqual([0, 2]);
  expect(toSend([choose(parts, pick, 2)])).toEqual([{ choices: [0], text: "pictures" }]);
  pick = write(parts, pick, "");
  expect([pick.choices, pick.own]).toEqual([[0, 2], false]);
  expect(isAnswered(choose(parts, choose(parts, empty, 1), 1))).toBe(false);
});
it("half an answer is found again, and what does not fit these questions is none", () => {
  const { choose, unpackPicks } = rules;
  const picks = [choose(store, empty, 1), { ...empty, own: true, text: "a" }];
  expect(unpackPicks([store, parts], JSON.stringify(picks))).toEqual(picks);
  for (const strange of ["", "{", "3", "[[]]", JSON.stringify([{ ...empty, choices: [2] }]), JSON.stringify([{ ...empty, choices: ["0"] }]), JSON.stringify([{ choices: [0] }])])
    expect(unpackPicks([store], strange), strange).toEqual([empty]);
});

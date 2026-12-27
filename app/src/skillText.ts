// What the skills page says about an agent and a box.
import { T } from "./i18n";
import type { FoundSkill, SkillAgent, SkillRemoval, SkillSource } from "./types";

/** Why an agent cannot be given a skill, or null. `name`: the agent, or all of them that have the same reason. */
export function whyNot(agent: SkillAgent, name = agent.name): string | null {
  switch (agent.why) {
    case "cli": return T(`还没查证过怎么把技能交给「${name}」，所以不能勾`, `How to hand skills to ${name} has not been checked yet, so there is no box to tick`);
    case "old": return T(`「${name}」那边的 BrainSwat 太旧，升级以后才能勾`, `BrainSwat on the computer of ${name} is too old; upgrade it first`);
    case "window": return T(`「${name}」在你自己打开的窗口里工作，BrainSwat 没法把技能交过去`, `You opened the window of ${name} yourself; BrainSwat cannot hand skills to it`);
    case "folder": return T(`「${name}」在你自己选的文件夹里当规划者，只从那里读技能，BrainSwat 不往里面放东西`, `${name}: plans in a folder of yours and reads skills only from there; BrainSwat puts nothing into it`);
    default: return null;
  }
}

/** The reasons as sentences, each once, with the agents it is true of. */
export function reasons(agents: SkillAgent[]): string[] {
  const alike = new Map<string, SkillAgent[]>();
  for (const a of agents) if (a.why) alike.set(a.why, [...(alike.get(a.why) ?? []), a]);
  return [...alike.values()].map((all) => `${whyNot(all[0]!, all.map((a) => a.name).join(T("」「", ", ")))!}${T("。", ".")}`);
}

/** Characters nobody sees and an agent reads: what somebody else wrote could hide an order in them. Left alone: what emoji and
    Persian are written with, and the flags of England, Scotland and Wales. */
const HIDDEN = /(?<!\u{1F3F4}[\u{E0000}-\u{E007F}]*)[\u{E0000}-\u{E007F}\u{E0100}-\u{E01EF}\u00AD\u180E\u200B\u200E\u200F\u202A-\u202E\u2060-\u2064\u2066-\u2069\uFEFF\uFFF9-\uFFFB]+/gu;

/** The text with those characters made visible, and how many there are. */
export function reveal(text: string): { text: string; hidden: number } {
  let hidden = 0;
  const shown = text.replace(/^\uFEFF/, "").replace(HIDDEN, (run) => {
    const all = [...run].map((c) => c.codePointAt(0)!);
    hidden += all.length;
    return `⟦${all.map((c) => (c >= 0xe0020 && c < 0xe007f ? String.fromCodePoint(c - 0xe0000) : `U+${c.toString(16).toUpperCase().padStart(4, "0")}`)).join("")}⟧`;
  });
  return { text: shown, hidden };
}
export const hiddenWord = (n: number): string => T(`里面有 ${n} 个看不见的字符，标成了 ⟦…⟧。Agent 读得到它们。`, `${n} invisible ${n === 1 ? "character" : "characters"} in here, shown as ⟦…⟧. An agent does read them.`);

/** A box of a skill the agents find by themselves: it says how things are and cannot be changed here. */
export function fixedWord(skill: FoundSkill, agent: SkillAgent): string {
  const reads = skill.agents[agent.agent_id];
  if (reads === true) return T(`${agent.name} 自己会读到，这里改不了`, `${agent.name} finds it by itself; that cannot be changed here`);
  if (reads === false && skill.kind === "home" && !agent.here) return T(`${agent.name} 在另一台电脑上，读不到这里的`, `${agent.name} is on another computer and cannot read what is here`);
  if (reads === false) return T(`${agent.name} 不会读到`, `${agent.name} does not find it`);
  return T(`不清楚 ${agent.name} 读不读得到，没查证过`, `Whether ${agent.name} finds it has not been checked`);
}

/** Before a skill is uninstalled: which folder goes, who used it, and what else that changes. */
export function goesAway(skill: FoundSkill, agents: SkillAgent[]): string[] {
  const { path, link, with: others } = skill.removal as Extract<SkillRemoval, { path: string }>;
  const users = agents.filter((a) => skill.agents[a.agent_id]).map((a) => a.name), names = (all: string[]) => all.join(T("、", ", "));
  return [
    link ? T(`只去掉 ~/${path} 这个链接，它指向的 ${link} 不动。`, `Only the link ~/${path} goes. What it points to, ${link}, stays.`)
      : T(`~/${path} 会移到 BrainSwat 的数据目录里，随时可以放回来。`, `~/${path} moves into BrainSwat's data folder. You can put it back at any time.`),
    ...(others.length ? [T(`一起没有的还有：${names(others.map((o) => `~/${o}`))}。`, `These go with it: ${names(others.map((o) => `~/${o}`))}.`)] : []),
    users.length ? T(`会读到它的有：${names(users)}。`, `It is found by: ${names(users)}.`) : T("这个项目里没有 Agent 会读到它。", "No agent of this project finds it."),
    T("以后哪个项目都没有它了，你在 BrainSwat 之外用这些工具时也没有。", "It is gone for every project, and also when you use these tools outside BrainSwat."),
  ];
}

export function cameFrom(source: SkillSource): string {
  const at = source.folder ? ` · ${source.folder}` : "";
  if (source.kind === "git") return `${source.url}${at} · ${(source.commit ?? "").slice(0, 7)}`;
  if (source.kind === "project") return T(`这个项目的代码${at}`, `This project's code${at}`);
  return `${source.path}${at}`;
}
